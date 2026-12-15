"""Process analyzed Adobe Connect sessions into user-selected outputs using FFmpeg."""

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .analyzer import extract_chat_messages
from .config import OUTPUT_DIR, get_ffmpeg_path, load_settings
from .storage import cleanup_session_cache
from .url_parser import sanitize_filename

_NO_WINDOW_KWARGS: Dict[str, Any] = (
    {"creationflags": subprocess.CREATE_NO_WINDOW}
    if sys.platform == "win32" and hasattr(subprocess, "CREATE_NO_WINDOW")
    else {}
)

VIDEO_QUALITY_PRESETS = {
    "compact": {"crf": "28", "preset": "veryfast", "max_h": 720, "audio_br": "96k"},
    "balanced": {"crf": "23", "preset": "veryfast", "max_h": 1080, "audio_br": "128k"},
    "high": {"crf": "19", "preset": "fast", "max_h": 0, "audio_br": "192k"},
}

AUDIO_BITRATE_CHOICES = {"64k", "96k", "128k", "192k"}


def _format_timestamp(ms: int) -> str:
    total_sec = max(0, int(ms // 1000))
    hours = total_sec // 3600
    minutes = (total_sec % 3600) // 60
    seconds = total_sec % 60
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def _run_ffmpeg(cmd: List[str], step_label: str) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, **_NO_WINDOW_KWARGS)
    if proc.returncode != 0:
        err_tail = (proc.stderr or proc.stdout or "").strip()[-600:]
        raise RuntimeError(f"خطای FFmpeg در مرحله «{step_label}»:\n{err_tail}")


def _build_merged_audio(
    audio_streams: List[Dict[str, Any]],
    out_path: Path,
    ffmpeg: str,
    codec: str = "mp3",
    bitrate: str = "128k",
) -> Path:
    """
    Merge one or more Adobe Connect audio FLVs with exact timeline offsets into MP3 or M4A.
    Offsets are normalized relative to the earliest audio stream so there is no dead
    silence at 00:00 in the standalone voice file.
    """
    if not audio_streams:
        raise ValueError("هیچ فایل صوتی در این جلسه پیدا نشد.")

    # Defensive filter: skip any stream that has no actual audio track
    valid_streams = [
        s for s in audio_streams
        if s.get("has_audio", True) and Path(s["path"]).is_file() and Path(s["path"]).stat().st_size > 100
    ]
    if not valid_streams:
        raise ValueError("هیچ جریان صوتی قابل پخشی در این جلسه پیدا نشد.")
    audio_streams = valid_streams

    safe_br = bitrate if bitrate in AUDIO_BITRATE_CHOICES else "128k"

    if len(audio_streams) == 1:
        src = audio_streams[0]["path"]
        cmd = [ffmpeg, "-y", "-i", src, "-vn"]
        if codec == "mp3":
            cmd.extend(["-c:a", "libmp3lame", "-b:a", safe_br, str(out_path)])
        else:
            cmd.extend(["-c:a", "aac", "-b:a", safe_br, str(out_path)])
        _run_ffmpeg(cmd, "تبدیل صدا")
        return out_path

    # Normalize delays relative to the first audio stream
    min_audio_offset = min(int(s.get("offset_ms", 0)) for s in audio_streams)

    # Multiple audio streams: align with exact adelay and mix without volume attenuation
    cmd = [ffmpeg, "-y"]
    filter_parts = []
    labels = []
    for idx, stream in enumerate(audio_streams):
        cmd.extend(["-i", stream["path"]])
        delay_ms = max(0, int(stream.get("offset_ms", 0)) - min_audio_offset)
        label = f"a{idx}"
        if delay_ms > 0:
            filter_parts.append(f"[{idx}:a]adelay={delay_ms}:all=1[{label}]")
        else:
            filter_parts.append(f"[{idx}:a]anull[{label}]")
        labels.append(f"[{label}]")

    mix_expr = (
        "".join(labels)
        + f"amix=inputs={len(audio_streams)}:duration=longest:dropout_transition=0:normalize=0[aout]"
    )
    filter_parts.append(mix_expr)

    cmd.extend(["-filter_complex", ";".join(filter_parts), "-map", "[aout]"])
    if codec == "mp3":
        cmd.extend(["-c:a", "libmp3lame", "-b:a", safe_br, str(out_path)])
    else:
        cmd.extend(["-c:a", "aac", "-b:a", safe_br, str(out_path)])

    _run_ffmpeg(cmd, "ترکیب فایل‌های صوتی")
    return out_path


def _build_video_track(
    video_streams: List[Dict[str, Any]],
    temp_video_path: Path,
    ffmpeg: str,
    step_label: str = "پردازش ویدیو",
    quality: str = "balanced",
) -> Path:
    """Convert one or more FLV video segments into a normalized H.264 MP4 (video-only)."""
    if not video_streams:
        raise ValueError("هیچ جریان ویدیویی برای پردازش وجود ندارد.")

    q = VIDEO_QUALITY_PRESETS.get(quality, VIDEO_QUALITY_PRESETS["balanced"])
    crf = q["crf"]
    preset = q["preset"]
    max_h = int(q["max_h"])

    if len(video_streams) == 1:
        src = video_streams[0]["path"]
        if max_h > 0:
            vf = f"scale='if(gt(ih,{max_h}),-2,trunc(iw/2)*2)':'if(gt(ih,{max_h}),{max_h},trunc(ih/2)*2)'"
        else:
            vf = "scale=trunc(iw/2)*2:trunc(ih/2)*2"
        cmd = [
            ffmpeg, "-y",
            "-i", src,
            "-an",
            "-vf", vf,
            "-c:v", "libx264",
            "-preset", preset,
            "-crf", crf,
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            str(temp_video_path),
        ]
        _run_ffmpeg(cmd, step_label)
        return temp_video_path

    # Multiple video segments: normalize to common target dimensions and concat
    target_w = max((int(s.get("width") or 0) for s in video_streams), default=1280) or 1280
    target_h = max((int(s.get("height") or 0) for s in video_streams), default=720) or 720
    if max_h > 0 and target_h > max_h:
        ratio = max_h / float(target_h)
        target_h = max_h
        target_w = int(target_w * ratio)
    target_w += target_w % 2
    target_h += target_h % 2

    cmd = [ffmpeg, "-y"]
    filter_parts = []
    concat_inputs = []
    for idx, stream in enumerate(video_streams):
        cmd.extend(["-i", stream["path"]])
        filter_parts.append(
            f"[{idx}:v]scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,"
            f"pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=15[v{idx}]"
        )
        concat_inputs.append(f"[v{idx}]")

    filter_parts.append(f"{''.join(concat_inputs)}concat=n={len(video_streams)}:v=1:a=0[vout]")
    cmd.extend([
        "-filter_complex", ";".join(filter_parts),
        "-map", "[vout]",
        "-c:v", "libx264",
        "-preset", preset,
        "-crf", crf,
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(temp_video_path),
    ])
    _run_ffmpeg(cmd, step_label)
    return temp_video_path


def _mux_video_and_audio(
    video_path: Path,
    audio_path: Path,
    out_path: Path,
    video_offset_ms: int,
    audio_offset_ms: int,
    ffmpeg: str,
) -> Path:
    """Mux normalized video and audio into final MP4, honoring exact relative start offsets."""
    cmd = [ffmpeg, "-y"]
    rel_video_delay = video_offset_ms - audio_offset_ms
    rel_audio_delay = audio_offset_ms - video_offset_ms

    if rel_video_delay > 100:
        cmd.extend(["-itsoffset", f"{rel_video_delay / 1000.0:.3f}"])
    cmd.extend(["-i", str(video_path)])

    if rel_audio_delay > 100:
        cmd.extend(["-itsoffset", f"{rel_audio_delay / 1000.0:.3f}"])
    cmd.extend(["-i", str(audio_path)])

    cmd.extend([
        "-map", "0:v:0",
        "-map", "1:a:0",
        "-c:v", "copy",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        str(out_path),
    ])
    _run_ffmpeg(cmd, "ترکیب صدا و تصویر")
    return out_path


def process_session_outputs(
    analysis: Dict[str, Any],
    options: Dict[str, Any],
    progress_cb: Optional[Callable[[float, str], None]] = None,
) -> Dict[str, Any]:
    """
    Build all user-requested outputs from an analyzed session.

    options schema:
        output_name: str (optional custom base name)
        voice_mp3: bool
        class_video_mp4: bool
        screenshare_only_mp4: bool
        webcam_mp4: bool
        document_ids: List[str]
        chat_txt: bool
        include_raw_zip: bool
    """
    ffmpeg = get_ffmpeg_path()
    session_name = sanitize_filename(
        options.get("output_name") or analysis.get("session_name") or "class_session",
        fallback="class_session",
    )
    session_key = analysis["session_key"]
    out_dir = OUTPUT_DIR / f"{session_name}_{session_key[:6]}"
    out_dir.mkdir(parents=True, exist_ok=True)

    want_voice = bool(options.get("voice_mp3"))
    want_class_video = bool(options.get("class_video_mp4"))
    want_screenshare_only = bool(options.get("screenshare_only_mp4"))
    want_webcam = bool(options.get("webcam_mp4"))
    selected_doc_ids = set(options.get("document_ids") or [])
    want_chat = bool(options.get("chat_txt"))
    want_raw_zip = bool(options.get("include_raw_zip"))

    settings = load_settings()
    video_quality = str(options.get("video_quality") or settings.get("default_video_quality") or "balanced")
    audio_bitrate = str(options.get("audio_bitrate") or settings.get("default_audio_bitrate") or "128k")
    auto_clean_cache = bool(
        options["auto_clean_cache"]
        if "auto_clean_cache" in options
        else settings.get("auto_clean_cache", False)
    )

    audio_streams = analysis["streams"]["audio"]
    screenshare_streams = analysis["streams"]["screenshare"]
    webcam_streams = analysis["streams"]["webcam"]
    documents = analysis["documents"]

    needs_ffmpeg = (
        (want_voice and audio_streams)
        or (want_class_video and (screenshare_streams or webcam_streams))
        or (want_screenshare_only and screenshare_streams)
        or (want_webcam and webcam_streams)
    )
    if needs_ffmpeg and not ffmpeg:
        raise RuntimeError(
            "برای تبدیل صدا به MP3 یا ساخت ویدیوی MP4 نیاز به FFmpeg است اما روی سیستم پیدا نشد. "
            "لطفاً FFmpeg را نصب کنید یا فقط فایل‌های PDF/سند و فایل خام را انتخاب نمایید."
        )

    outputs: List[Dict[str, Any]] = []
    temp_dir = Path(analysis["extract_dir"]) / "_processing_tmp"
    temp_dir.mkdir(parents=True, exist_ok=True)

    # Calculate rough step count for progress bar
    total_steps = sum([
        1 if (want_voice and audio_streams) else 0,
        1 if (want_class_video and (screenshare_streams or webcam_streams)) else 0,
        1 if (want_screenshare_only and screenshare_streams) else 0,
        1 if (want_webcam and webcam_streams) else 0,
        1 if selected_doc_ids else 0,
        1 if want_chat else 0,
        1 if want_raw_zip else 0,
    ])
    total_steps = max(1, total_steps)
    done_steps = 0

    def report(msg: str) -> None:
        if progress_cb:
            pct = min(95.0, (done_steps / total_steps) * 95.0)
            progress_cb(pct, msg)

    # Pre-build merged audio if needed by voice_mp3 or class_video_mp4
    merged_audio_m4a: Optional[Path] = None
    if (want_voice or want_class_video) and audio_streams and ffmpeg:
        if want_voice:
            report("در حال ساخت فایل ویس کلاس (MP3)...")
            mp3_path = out_dir / f"{session_name}_voice.mp3"
            _build_merged_audio(audio_streams, mp3_path, ffmpeg, codec="mp3", bitrate=audio_bitrate)
            outputs.append({
                "kind": "voice_mp3",
                "label": "ویس کامل کلاس (MP3)",
                "name": mp3_path.name,
                "path": str(mp3_path),
                "size": mp3_path.stat().st_size,
            })
            done_steps += 1
            if want_class_video:
                merged_audio_m4a = mp3_path
        elif want_class_video:
            merged_audio_m4a = temp_dir / "merged_audio.m4a"
            _build_merged_audio(audio_streams, merged_audio_m4a, ffmpeg, codec="aac", bitrate=audio_bitrate)

    # Build screenshare video track once if needed by both class_video and screenshare_only
    primary_video_streams = screenshare_streams or webcam_streams
    built_screenshare_video: Optional[Path] = None

    if (want_class_video or want_screenshare_only) and primary_video_streams and ffmpeg:
        if want_screenshare_only and screenshare_streams:
            report("در حال ساخت ویدیوی اسکرین‌شیر (بدون صدا)...")
            ss_out = out_dir / f"{session_name}_screenshare.mp4"
            _build_video_track(
                screenshare_streams, ss_out, ffmpeg, "ساخت ویدیوی اسکرین‌شیر", quality=video_quality
            )
            built_screenshare_video = ss_out
            outputs.append({
                "kind": "screenshare_only_mp4",
                "label": "ویدیوی اسکرین‌شیر (بدون صدا - MP4)",
                "name": ss_out.name,
                "path": str(ss_out),
                "size": ss_out.stat().st_size,
            })
            done_steps += 1

        if want_class_video:
            report("در حال ساخت ویدیوی کامل کلاس (صدا + تصویر)...")
            if built_screenshare_video and primary_video_streams is screenshare_streams:
                video_only = built_screenshare_video
            else:
                video_only = temp_dir / "primary_video.mp4"
                _build_video_track(
                    primary_video_streams, video_only, ffmpeg, "پردازش تصویر کلاس", quality=video_quality
                )

            final_video = out_dir / f"{session_name}_class.mp4"
            if merged_audio_m4a and merged_audio_m4a.is_file():
                first_v_offset = int(primary_video_streams[0].get("offset_ms", 0))
                first_a_offset = min(int(s.get("offset_ms", 0)) for s in audio_streams)
                _mux_video_and_audio(
                    video_only,
                    merged_audio_m4a,
                    final_video,
                    first_v_offset,
                    first_a_offset,
                    ffmpeg,
                )
            else:
                shutil.copy2(video_only, final_video)

            outputs.append({
                "kind": "class_video_mp4",
                "label": "ویدیوی کامل کلاس (MP4)",
                "name": final_video.name,
                "path": str(final_video),
                "size": final_video.stat().st_size,
            })
            done_steps += 1

    # Webcam video if explicitly requested
    if want_webcam and webcam_streams and ffmpeg:
        report("در حال ساخت ویدیوی وبکم...")
        webcam_out = out_dir / f"{session_name}_webcam.mp4"
        webcam_video_tmp = temp_dir / "webcam_only.mp4"
        _build_video_track(webcam_streams, webcam_video_tmp, ffmpeg, "پردازش وبکم")
        if merged_audio_m4a and merged_audio_m4a.is_file():
            first_w_offset = int(webcam_streams[0].get("offset_ms", 0))
            first_a_offset = min(int(s.get("offset_ms", 0)) for s in audio_streams)
            _mux_video_and_audio(
                webcam_video_tmp,
                merged_audio_m4a,
                webcam_out,
                first_w_offset,
                first_a_offset,
                ffmpeg,
            )
        else:
            shutil.copy2(webcam_video_tmp, webcam_out)

        outputs.append({
            "kind": "webcam_mp4",
            "label": "ویدیوی وبکم (MP4)",
            "name": webcam_out.name,
            "path": str(webcam_out),
            "size": webcam_out.stat().st_size,
        })
        done_steps += 1

    # Extract selected documents (PDF, PPTX, images, etc.)
    if selected_doc_ids:
        report("در حال استخراج فایل‌ها و جزوه‌های انتخابی...")
        docs_dir = out_dir / "files"
        docs_dir.mkdir(parents=True, exist_ok=True)
        for doc in documents:
            if doc["id"] not in selected_doc_ids:
                continue
            src_doc = Path(doc["path"])
            if not src_doc.is_file():
                continue
            dest_doc = docs_dir / src_doc.name
            counter = 1
            while dest_doc.exists():
                dest_doc = docs_dir / f"{src_doc.stem}_{counter}{src_doc.suffix}"
                counter += 1
            shutil.copy2(src_doc, dest_doc)
            outputs.append({
                "kind": "document",
                "label": f"{doc['category_label']}: {dest_doc.name}",
                "name": dest_doc.name,
                "path": str(dest_doc),
                "size": dest_doc.stat().st_size,
            })
        done_steps += 1

    # Chat messages export
    if want_chat:
        report("در حال استخراج متن چت‌های کلاس...")
        messages = extract_chat_messages(Path(analysis["extract_dir"]))
        if messages:
            chat_out = out_dir / f"{session_name}_chat.txt"
            lines = [f"متن چت‌های جلسه: {session_name}", "=" * 40, ""]
            for m in messages:
                ts = _format_timestamp(int(m["time_ms"]))
                lines.append(f"[{ts}] {m['sender']}: {m['text']}")
            chat_out.write_text("\n".join(lines), encoding="utf-8")
            outputs.append({
                "kind": "chat_txt",
                "label": "متن چت‌های کلاس (TXT)",
                "name": chat_out.name,
                "path": str(chat_out),
                "size": chat_out.stat().st_size,
            })
        done_steps += 1

    # Optional raw ZIP copy
    if want_raw_zip:
        report("در حال کپی فایل ZIP خام جلسه...")
        raw_src = Path(analysis["zip_path"])
        if raw_src.is_file():
            raw_dst = out_dir / f"{session_name}_raw.zip"
            shutil.copy2(raw_src, raw_dst)
            outputs.append({
                "kind": "raw_zip",
                "label": "فایل ZIP خام کامل جلسه",
                "name": raw_dst.name,
                "path": str(raw_dst),
                "size": raw_dst.stat().st_size,
            })
        done_steps += 1

    if not outputs:
        raise ValueError("هیچ خروجی‌ای انتخاب نشده است. لطفاً حداقل یک مورد را انتخاب کنید.")

    # Create a convenient combined ZIP bundle if there are 2+ output files
    bundle_info = None
    if len(outputs) > 1:
        report("در حال ساخت بسته یکجا برای دانلود...")
        bundle_path = out_dir / f"{session_name}_selected_files.zip"
        with zipfile.ZipFile(bundle_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in outputs:
                p = Path(item["path"])
                if p.is_file():
                    arcname = f"files/{p.name}" if item["kind"] == "document" else p.name
                    zf.write(p, arcname=arcname)
        bundle_info = {
            "name": bundle_path.name,
            "path": str(bundle_path),
            "size": bundle_path.stat().st_size,
        }

    # Cleanup temp processing folder (and optionally full session cache)
    shutil.rmtree(temp_dir, ignore_errors=True)
    cache_cleaned = False
    if auto_clean_cache:
        cleanup_session_cache(session_key)
        cache_cleaned = True

    if progress_cb:
        progress_cb(100.0, "همه فایل‌های درخواستی با موفقیت آماده شدند!")

    return {
        "output_dir": str(out_dir),
        "outputs": outputs,
        "bundle": bundle_info,
        "cache_cleaned": cache_cleaned,
    }
