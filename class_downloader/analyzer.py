"""Analyze Adobe Connect ZIP archives: streams, timeline offsets, documents, and chat."""

import html
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .config import get_ffmpeg_path, get_ffprobe_path

_NO_WINDOW_KWARGS: Dict[str, Any] = (
    {"creationflags": subprocess.CREATE_NO_WINDOW}
    if sys.platform == "win32" and hasattr(subprocess, "CREATE_NO_WINDOW")
    else {}
)

INTERNAL_XML_NAMES = {
    "indexstream.xml",
    "mainstream.xml",
    "telephony.xml",
    "screenshare.xml",
    "cameravoip.xml",
}

DOCUMENT_CATEGORIES = {
    ".pdf": ("pdf", "فایل PDF"),
    ".ppt": ("presentation", "پاورپوینت"),
    ".pptx": ("presentation", "پاورپوینت"),
    ".odp": ("presentation", "اسلاید"),
    ".doc": ("document", "فایل Word"),
    ".docx": ("document", "فایل Word"),
    ".odt": ("document", "سند متنی"),
    ".xls": ("spreadsheet", "فایل Excel"),
    ".xlsx": ("spreadsheet", "فایل Excel"),
    ".csv": ("spreadsheet", "فایل CSV"),
    ".txt": ("document", "فایل متنی"),
    ".rtf": ("document", "فایل متنی"),
    ".epub": ("document", "کتاب الکترونیکی"),
    ".png": ("image", "تصویر"),
    ".jpg": ("image", "تصویر"),
    ".jpeg": ("image", "تصویر"),
    ".gif": ("image", "تصویر"),
    ".webp": ("image", "تصویر"),
    ".svg": ("image", "تصویر برداری"),
    ".bmp": ("image", "تصویر"),
    ".mp3": ("audio_file", "فایل صوتی آپلودشده"),
    ".wav": ("audio_file", "فایل صوتی آپلودشده"),
    ".m4a": ("audio_file", "فایل صوتی آپلودشده"),
    ".mp4": ("video_file", "فایل ویدیویی آپلودشده"),
    ".mov": ("video_file", "فایل ویدیویی آپلودشده"),
    ".mkv": ("video_file", "فایل ویدیویی آپلودشده"),
    ".rar": ("archive", "فایل فشرده"),
    ".7z": ("archive", "فایل فشرده"),
}


def safe_extract_zip(zip_path: Path, extract_dir: Path) -> List[Path]:
    """Safely extract a ZIP file, preventing path traversal (Zip Slip)."""
    extract_dir.mkdir(parents=True, exist_ok=True)
    extracted_files: List[Path] = []
    base_resolved = extract_dir.resolve()

    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            target = (extract_dir / member.filename).resolve()
            if not str(target).startswith(str(base_resolved)):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member, "r") as src, open(target, "wb") as dst:
                while True:
                    chunk = src.read(65536)
                    if not chunk:
                        break
                    dst.write(chunk)
            extracted_files.append(target)

    return extracted_files


def _probe_flv_header_fallback(file_path: Path) -> Dict[str, Any]:
    """Minimal FLV header inspection when ffprobe is unavailable."""
    info: Dict[str, Any] = {
        "duration": 0.0,
        "has_audio": False,
        "has_video": False,
        "width": 0,
        "height": 0,
        "audio_codec": None,
        "video_codec": None,
    }
    try:
        with open(file_path, "rb") as f:
            header = f.read(9)
        if len(header) >= 5 and header[:3] == b"FLV":
            flags = header[4]
            info["has_audio"] = bool(flags & 0x04)
            info["has_video"] = bool(flags & 0x01)
    except OSError:
        pass
    return info


def probe_media_file(file_path: Path, ffprobe_path: Optional[str]) -> Dict[str, Any]:
    """Inspect an audio/video file with ffprobe (or fallback to FLV header)."""
    if not ffprobe_path:
        return _probe_flv_header_fallback(file_path)

    cmd = [
        ffprobe_path,
        "-v", "quiet",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(file_path),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
            **_NO_WINDOW_KWARGS,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return _probe_flv_header_fallback(file_path)
        data = json.loads(proc.stdout)
    except Exception:
        return _probe_flv_header_fallback(file_path)

    fmt = data.get("format", {}) or {}
    streams = data.get("streams", []) or []

    duration = 0.0
    try:
        duration = float(fmt.get("duration") or 0.0)
    except (ValueError, TypeError):
        duration = 0.0

    has_audio = False
    has_video = False
    width = 0
    height = 0
    audio_codec = None
    video_codec = None

    for st in streams:
        codec_type = st.get("codec_type")
        if codec_type == "audio":
            has_audio = True
            audio_codec = st.get("codec_name")
            if duration <= 0.0:
                try:
                    duration = max(duration, float(st.get("duration") or 0.0))
                except (ValueError, TypeError):
                    pass
        elif codec_type == "video":
            has_video = True
            video_codec = st.get("codec_name")
            width = int(st.get("width") or 0)
            height = int(st.get("height") or 0)
            if duration <= 0.0:
                try:
                    duration = max(duration, float(st.get("duration") or 0.0))
                except (ValueError, TypeError):
                    pass

    return {
        "duration": round(duration, 2),
        "has_audio": has_audio,
        "has_video": has_video,
        "width": width,
        "height": height,
        "audio_codec": audio_codec,
        "video_codec": video_codec,
    }


def _parse_stream_offsets(extract_dir: Path) -> Dict[str, int]:
    """
    Parse indexstream.xml / mainstream.xml to find each FLV stream's start time (ms).
    Returns mapping of stream stem (e.g. 'cameraVoip_1_4') -> offset_ms.
    """
    offsets: Dict[str, int] = {}
    for xml_name in ("indexstream.xml", "mainstream.xml"):
        xml_path = extract_dir / xml_name
        if not xml_path.is_file():
            continue
        try:
            tree = ET.parse(xml_path)
            root = tree.getroot()
        except Exception:
            continue

        # 1. Exact Adobe Connect streamAdded objects: <Object><startTime>...</startTime><streamName>/cameraVoip_1_4</streamName></Object>
        for obj in root.iter("Object"):
            sn_el = obj.find("streamName")
            st_el = obj.find("startTime")
            if sn_el is None or not (sn_el.text or "").strip():
                continue
            clean_name = (sn_el.text or "").strip().lstrip("/\\")
            if not clean_name.startswith(("cameraVoip_", "screenshare_")):
                continue
            stem = Path(clean_name).stem
            if st_el is not None and (st_el.text or "").strip():
                try:
                    t_ms = int(float((st_el.text or "").strip()))
                    if stem not in offsets or t_ms < offsets[stem]:
                        offsets[stem] = t_ms
                except ValueError:
                    pass

        # 2. Fallback: <Message time="..."> containing a stream name (with or without leading '/')
        for msg in root.iter("Message"):
            time_attr = msg.attrib.get("time")
            if not time_attr:
                continue
            try:
                t_ms = int(float(time_attr))
            except ValueError:
                continue

            for elem in msg.iter():
                text = (elem.text or "").strip().lstrip("/\\")
                if not text:
                    continue
                if text.startswith(("cameraVoip_", "screenshare_")):
                    stem = Path(text).stem
                    if stem not in offsets:
                        offsets[stem] = t_ms

    return offsets


def _strip_html(raw: str) -> str:
    text = re.sub(r"<[^>]+>", "", raw)
    return html.unescape(text).strip()


def extract_chat_messages(extract_dir: Path) -> List[Dict[str, Any]]:
    """Extract chat messages from ftchat*.xml and mainstream.xml if present."""
    xml_candidates: List[Path] = sorted(extract_dir.glob("ftchat*.xml"))
    mainstream = extract_dir / "mainstream.xml"
    if mainstream.is_file():
        xml_candidates.append(mainstream)

    messages: List[Dict[str, Any]] = []
    seen = set()

    for xml_path in xml_candidates:
        try:
            tree = ET.parse(xml_path)
            root = tree.getroot()
        except Exception:
            continue

        for msg in root.iter("Message"):
            time_ms = 0
            try:
                time_ms = int(float(msg.attrib.get("time", "0")))
            except ValueError:
                time_ms = 0

            method_text = " ".join(
                (el.text or "").strip().lower()
                for el in list(msg.findall(".//Method")) + list(msg.findall("./String"))
            )
            is_chat = any(k in method_text for k in ("receivemessage", "sendmessage", "addmessage", "chat"))
            sender = ""
            body = ""

            for obj in msg.iter("Object"):
                for child in obj:
                    tag = child.tag.lower()
                    val = _strip_html(child.text or "")
                    if not val:
                        continue
                    if tag in ("from", "fromname", "username", "sender", "author") and not sender:
                        sender = val
                    elif tag in ("text", "message", "body", "chatmessage") and not body:
                        body = val

            if body and (is_chat or sender):
                key = (time_ms, sender, body)
                if key not in seen:
                    seen.add(key)
                    messages.append({
                        "time_ms": time_ms,
                        "sender": sender or "کاربر",
                        "text": body,
                    })

    messages.sort(key=lambda item: int(item["time_ms"]))
    return messages


def _inspect_nested_zip(nested_zip: Path, nested_out_dir: Path) -> List[Dict[str, Any]]:
    """Inspect a nested ZIP inside an Adobe Connect archive for real uploaded documents."""
    discovered: List[Dict[str, Any]] = []
    try:
        with zipfile.ZipFile(nested_zip, "r") as zf:
            members = [m for m in zf.infolist() if not m.is_dir()]
            useful_members = []
            for m in members:
                ext = Path(m.filename).suffix.lower()
                if ext in DOCUMENT_CATEGORIES:
                    useful_members.append(m)

            if not useful_members:
                return []

            target_dir = nested_out_dir / nested_zip.stem
            target_dir.mkdir(parents=True, exist_ok=True)
            base_resolved = target_dir.resolve()

            for m in useful_members:
                dest = (target_dir / Path(m.filename).name).resolve()
                if not str(dest).startswith(str(base_resolved)):
                    continue
                # Avoid overwriting identically named files inside nested zip
                counter = 1
                while dest.exists():
                    dest = target_dir / f"{dest.stem}_{counter}{dest.suffix}"
                    counter += 1
                with zf.open(m, "r") as src, open(dest, "wb") as dst:
                    dst.write(src.read())
                ext = dest.suffix.lower()
                cat_id, cat_label = DOCUMENT_CATEGORIES[ext]
                discovered.append({
                    "id": f"doc_{len(discovered)}_{dest.name}",
                    "name": dest.name,
                    "category": cat_id,
                    "category_label": cat_label,
                    "extension": ext.lstrip(".").upper(),
                    "size": dest.stat().st_size,
                    "path": str(dest),
                    "source": nested_zip.name,
                })
    except Exception:
        return []
    return discovered


def analyze_session_zip(
    zip_path: Path,
    session_key: str,
    extract_dir: Path,
    session_name: str = "",
) -> Dict[str, Any]:
    """
    Extract and inspect an Adobe Connect ZIP archive.
    Returns a rich analysis dictionary driving the dynamic UI options.
    """
    extract_dir = extract_dir.resolve()
    extracted_files = safe_extract_zip(zip_path, extract_dir)
    ffprobe_path = get_ffprobe_path()
    ffmpeg_path = get_ffmpeg_path()

    stream_offsets = _parse_stream_offsets(extract_dir)

    audio_streams: List[Dict[str, Any]] = []
    screenshare_streams: List[Dict[str, Any]] = []
    webcam_streams: List[Dict[str, Any]] = []
    documents: List[Dict[str, Any]] = []

    nested_docs_dir = extract_dir / "_nested_documents"

    for file_path in sorted(extracted_files):
        rel_name = file_path.relative_to(extract_dir).as_posix()
        name_lower = file_path.name.lower()
        ext = file_path.suffix.lower()

        # Skip macOS metadata clutter
        if "__macosx" in rel_name.lower() or name_lower.startswith("._"):
            continue

        # 1. FLV Streams (Adobe Connect audio / webcam / screenshare)
        if ext == ".flv":
            probe = probe_media_file(file_path, ffprobe_path)
            stem = file_path.stem
            offset_ms = stream_offsets.get(stem, 0)
            item = {
                "name": file_path.name,
                "stem": stem,
                "path": str(file_path),
                "size": file_path.stat().st_size,
                "offset_ms": offset_ms,
                **probe,
            }

            if name_lower.startswith("screenshare"):
                item["stream_kind"] = "screenshare"
                if probe["has_video"] and (probe["duration"] > 0.05 or not ffprobe_path):
                    screenshare_streams.append(item)
            elif name_lower.startswith("cameravoip"):
                item["stream_kind"] = "camera_voip"
                if probe["has_audio"] and (probe["duration"] > 0.05 or not ffprobe_path):
                    audio_streams.append(item)
                if probe["has_video"] and (probe["duration"] > 0.05 or not ffprobe_path):
                    webcam_streams.append(item)
                # Only fallback when ffprobe is unavailable and file has real data
                if not ffprobe_path and not probe["has_audio"] and not probe["has_video"] and item["size"] > 512:
                    audio_streams.append(item)
            else:
                # Generic FLV
                item["stream_kind"] = "other_flv"
                if probe["has_video"] and (probe["duration"] > 0.05 or not ffprobe_path):
                    screenshare_streams.append(item)
                if probe["has_audio"] and (probe["duration"] > 0.05 or not ffprobe_path):
                    audio_streams.append(item)
            continue

        # 2. Nested ZIPs (often ftcontent*.zip containing PDF/PPTX/slides)
        if ext == ".zip":
            nested_found = _inspect_nested_zip(file_path, nested_docs_dir)
            if nested_found:
                documents.extend(nested_found)
            elif not name_lower.startswith("ftcontent"):
                documents.append({
                    "id": f"zip_{file_path.name}",
                    "name": file_path.name,
                    "category": "archive",
                    "category_label": "فایل فشرده آپلودشده",
                    "extension": "ZIP",
                    "size": file_path.stat().st_size,
                    "path": str(file_path),
                    "source": "اصلی",
                })
            continue

        # 3. Skip Adobe Connect internal XML / SWF files
        if ext == ".xml" or ext == ".swf" or name_lower in INTERNAL_XML_NAMES:
            continue

        # 4. Direct uploaded documents, PDFs, images, etc.
        if ext in DOCUMENT_CATEGORIES:
            cat_id, cat_label = DOCUMENT_CATEGORIES[ext]
            documents.append({
                "id": f"doc_{len(documents)}_{file_path.name}",
                "name": file_path.name,
                "category": cat_id,
                "category_label": cat_label,
                "extension": ext.lstrip(".").upper(),
                "size": file_path.stat().st_size,
                "path": str(file_path),
                "source": "اصلی",
            })

    # Normalize offsets relative to earliest stream so timeline starts at 0
    all_streams = audio_streams + screenshare_streams + webcam_streams
    if all_streams:
        min_offset = min(int(s["offset_ms"]) for s in all_streams)
        if min_offset > 0:
            for s in all_streams:
                s["offset_ms"] = max(0, int(s["offset_ms"]) - min_offset)

    # Sort streams by offset then filename
    audio_streams.sort(key=lambda s: (int(s["offset_ms"]), str(s["name"])))
    screenshare_streams.sort(key=lambda s: (int(s["offset_ms"]), str(s["name"])))
    webcam_streams.sort(key=lambda s: (int(s["offset_ms"]), str(s["name"])))

    # Re-assign unique deterministic IDs to documents
    for idx, doc in enumerate(documents):
        doc["id"] = f"doc_{idx}"

    # Extract chat messages
    chat_messages = extract_chat_messages(extract_dir)

    # Compute total estimated duration
    total_duration = 0.0
    for s in all_streams:
        end_sec = (int(s["offset_ms"]) / 1000.0) + float(s["duration"] or 0.0)
        if end_sec > total_duration:
            total_duration = end_sec

    has_voice = len(audio_streams) > 0
    has_screenshare = len(screenshare_streams) > 0
    has_webcam = len(webcam_streams) > 0
    has_video = has_screenshare or has_webcam
    has_documents = len(documents) > 0
    has_chat = len(chat_messages) > 0

    return {
        "session_key": session_key,
        "session_name": session_name or zip_path.stem,
        "zip_path": str(zip_path),
        "zip_size": zip_path.stat().st_size,
        "extract_dir": str(extract_dir),
        "total_duration": round(total_duration, 1),
        "ffmpeg_available": bool(ffmpeg_path),
        "ffprobe_available": bool(ffprobe_path),
        "capabilities": {
            "has_voice": has_voice,
            "has_screenshare": has_screenshare,
            "has_webcam": has_webcam,
            "has_video": has_video,
            "has_documents": has_documents,
            "has_chat": has_chat,
        },
        "streams": {
            "audio": audio_streams,
            "screenshare": screenshare_streams,
            "webcam": webcam_streams,
        },
        "documents": documents,
        "chat_count": len(chat_messages),
        "chat_preview": chat_messages[:5],
    }
