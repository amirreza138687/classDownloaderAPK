"""Local HTTP server for the Class Downloader web interface (100% Python stdlib)."""

import json
import mimetypes
import os
import platform
import shutil
import subprocess
import sys
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, quote, unquote, urlparse

from ..analyzer import analyze_session_zip
from ..config import (
    APP_AUTHOR,
    APP_NAME,
    APP_VERSION,
    OUTPUT_DIR,
    WORK_DIR,
    get_ffmpeg_path,
    get_ffprobe_path,
    get_user_downloads_dir,
    load_settings,
    save_settings,
)
from ..downloader import AuthRequiredError, download_zip, list_recent_download_zips
from ..jobs import JobManager
from ..processor import process_session_outputs
from ..storage import clear_storage_bucket, delete_storage_item, get_storage_summary
from ..url_parser import parse_adobe_connect_url, sanitize_filename

if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    STATIC_DIR = Path(getattr(sys, "_MEIPASS")) / "class_downloader" / "web" / "static"
else:
    STATIC_DIR = Path(__file__).resolve().parent / "static"


class AppState:
    def __init__(self) -> None:
        self.jobs = JobManager()
        self.sessions: Dict[str, Dict[str, Any]] = {}


def _open_folder_in_os(folder: Path) -> None:
    system = platform.system().lower()
    if system == "darwin":
        subprocess.Popen(["open", str(folder)])
    elif system == "windows":
        os.startfile(str(folder))  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", str(folder)])


def create_handler(state: AppState):
    class RequestHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            # Keep terminal output clean
            return

        def end_headers(self) -> None:
            self.send_header("Connection", "close")
            self.close_connection = True
            super().end_headers()

        def handle_expect_100(self) -> bool:
            self.send_response_only(HTTPStatus.CONTINUE)
            super().end_headers()
            return True

        def _send_json(self, payload: Dict[str, Any], status: int = 200) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> Dict[str, Any]:
            length = int(self.headers.get("Content-Length") or "0")
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8"))

        def _serve_static(self, rel_path: str) -> None:
            target = (STATIC_DIR / rel_path.lstrip("/")).resolve()
            if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
                self.send_error(HTTPStatus.NOT_FOUND, "Not Found")
                return
            mime, _ = mimetypes.guess_type(str(target))
            data = target.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)

        def _serve_output_file(self, file_path_str: str) -> None:
            if not file_path_str:
                self.send_error(HTTPStatus.BAD_REQUEST, "Missing file parameter")
                return
            target = Path(file_path_str).resolve()
            if not str(target).startswith(str(OUTPUT_DIR.resolve())) or not target.is_file():
                self.send_error(HTTPStatus.FORBIDDEN, "File not accessible")
                return

            mime, _ = mimetypes.guess_type(str(target))
            size = target.stat().st_size
            ascii_fallback = target.name.encode("ascii", "ignore").decode("ascii") or "download"
            encoded_name = quote(target.name)

            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", mime or "application/octet-stream")
            self.send_header("Content-Length", str(size))
            self.send_header(
                "Content-Disposition",
                f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{encoded_name}',
            )
            self.end_headers()
            with open(target, "rb") as f:
                while True:
                    chunk = f.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)

        def _serve_preview_file(self, file_path_str: str) -> None:
            """Stream audio/video/document inline with HTTP Range support for seeking."""
            if not file_path_str:
                self.send_error(HTTPStatus.BAD_REQUEST, "Missing file parameter")
                return
            target = Path(file_path_str).resolve()
            if not str(target).startswith(str(OUTPUT_DIR.resolve())) or not target.is_file():
                self.send_error(HTTPStatus.FORBIDDEN, "File not accessible")
                return

            mime, _ = mimetypes.guess_type(str(target))
            file_size = target.stat().st_size
            range_header = self.headers.get("Range")

            start = 0
            end = file_size - 1
            status = HTTPStatus.OK

            if range_header and range_header.startswith("bytes="):
                try:
                    spec = range_header.replace("bytes=", "").split(",")[0].strip()
                    s_str, e_str = spec.split("-", 1)
                    if s_str:
                        start = int(s_str)
                    if e_str:
                        end = int(e_str)
                    if start >= file_size or end < start:
                        self.send_error(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                        return
                    end = min(end, file_size - 1)
                    status = HTTPStatus.PARTIAL_CONTENT
                except ValueError:
                    start = 0
                    end = file_size - 1
                    status = HTTPStatus.OK

            content_length = (end - start) + 1
            self.send_response(status)
            self.send_header("Content-Type", mime or "application/octet-stream")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(content_length))
            if status == HTTPStatus.PARTIAL_CONTENT:
                self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
            self.end_headers()

            try:
                with open(target, "rb") as f:
                    f.seek(start)
                    remaining = content_length
                    while remaining > 0:
                        chunk = f.read(min(65536, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path == "/" or path == "/index.html":
                self._serve_static("index.html")
                return
            if path.startswith("/static/"):
                self._serve_static(path[len("/static/"):])
                return

            if path == "/api/status":
                self._send_json({
                    "app_name": APP_NAME,
                    "author": APP_AUTHOR,
                    "version": APP_VERSION,
                    "platform": platform.system().lower(),
                    "ffmpeg_available": bool(get_ffmpeg_path()),
                    "ffprobe_available": bool(get_ffprobe_path()),
                    "output_dir": str(OUTPUT_DIR),
                    "cache_dir": str(WORK_DIR),
                    "downloads_dir": str(get_user_downloads_dir()),
                    "settings": load_settings(),
                })
                return

            if path == "/api/storage":
                self._send_json(get_storage_summary())
                return

            if path == "/api/settings":
                self._send_json(load_settings())
                return

            if path == "/api/recent-zips":
                self._send_json({"zips": list_recent_download_zips(limit=10)})
                return

            if path.startswith("/api/jobs/"):
                job_id = path[len("/api/jobs/"):].strip("/")
                job = state.jobs.get(job_id)
                if not job:
                    self._send_json({"error": "Job not found"}, status=404)
                    return
                self._send_json(job.to_dict())
                return

            if path == "/api/download":
                qs = parse_qs(parsed.query)
                file_param = (qs.get("file") or [""])[0]
                self._serve_output_file(file_param)
                return

            if path == "/api/preview":
                qs = parse_qs(parsed.query)
                file_param = (qs.get("file") or [""])[0]
                self._serve_preview_file(file_param)
                return

            self.send_error(HTTPStatus.NOT_FOUND, "Not Found")

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            try:
                if path == "/api/parse-url":
                    body = self._read_json()
                    info = parse_adobe_connect_url(body.get("url", ""), body.get("name", ""))
                    self._send_json({
                        "zip_url": info.zip_url,
                        "session_id": info.session_id,
                        "domain": info.domain,
                        "file_name": info.file_name,
                        "has_session_param": info.has_session_param,
                    })
                    return

                if path == "/api/fetch-url":
                    body = self._read_json()
                    info = parse_adobe_connect_url(body.get("url", ""), body.get("name", ""))
                    cookie = str(body.get("cookie") or "")
                    allow_insecure_ssl = bool(body.get("allow_insecure_ssl"))

                    job = state.jobs.create("fetch", "در حال آماده‌سازی دانلود...")
                    session_key = uuid.uuid4().hex[:10]
                    session_dir = WORK_DIR / session_key
                    zip_dest = session_dir / f"{info.file_name}.zip"
                    extract_dir = session_dir / "extracted"

                    def worker() -> None:
                        try:
                            def on_dl(downloaded: int, total: int, msg: str) -> None:
                                pct = (downloaded / total * 70.0) if total > 0 else 25.0
                                state.jobs.update(
                                    job.job_id,
                                    progress=min(70.0, pct),
                                    downloaded_bytes=downloaded,
                                    total_bytes=total,
                                    message=msg,
                                )

                            download_zip(
                                info.zip_url,
                                zip_dest,
                                cookie=cookie,
                                allow_insecure_ssl=allow_insecure_ssl,
                                progress_cb=on_dl,
                            )
                            state.jobs.update(
                                job.job_id,
                                progress=78.0,
                                message="دانلود تمام شد. در حال تحلیل محتوای کلاس (صدا، ویدیو، PDF و چت)...",
                            )
                            analysis = analyze_session_zip(
                                zip_dest,
                                session_key=session_key,
                                extract_dir=extract_dir,
                                session_name=info.file_name,
                            )
                            state.sessions[session_key] = analysis
                            state.jobs.update(
                                job.job_id,
                                status="done",
                                progress=100.0,
                                message="تحلیل کلاس کامل شد!",
                                result=analysis,
                            )
                        except AuthRequiredError as auth_err:
                            state.jobs.update(
                                job.job_id,
                                status="auth_required",
                                progress=0.0,
                                message=str(auth_err),
                                error=str(auth_err),
                                extra={
                                    "zip_url": auth_err.zip_url,
                                    "file_name": info.file_name,
                                    "domain": info.domain,
                                },
                            )
                        except Exception as exc:
                            state.jobs.update(
                                job.job_id,
                                status="error",
                                message=str(exc),
                                error=str(exc),
                            )

                    state.jobs.run_in_background(job.job_id, worker)
                    self._send_json({
                        "job_id": job.job_id,
                        "zip_url": info.zip_url,
                        "file_name": info.file_name,
                    })
                    return

                if path == "/api/import-local":
                    body = self._read_json()
                    raw_path = str(body.get("path") or "").strip()
                    custom_name = str(body.get("name") or "").strip()
                    src_zip = Path(raw_path).expanduser().resolve()
                    if not src_zip.is_file() or src_zip.suffix.lower() != ".zip":
                        self._send_json({"error": "فایل ZIP معتبر در مسیر داده‌شده پیدا نشد."}, status=400)
                        return

                    job = state.jobs.create("analyze", "در حال بررسی و تحلیل فایل ZIP...")
                    session_key = uuid.uuid4().hex[:10]
                    session_dir = WORK_DIR / session_key
                    session_dir.mkdir(parents=True, exist_ok=True)
                    session_name = sanitize_filename(custom_name or src_zip.stem, fallback="session")
                    zip_copy = session_dir / f"{session_name}.zip"
                    extract_dir = session_dir / "extracted"

                    def worker() -> None:
                        try:
                            state.jobs.update(job.job_id, progress=20.0, message="در حال کپی فایل ZIP...")
                            shutil.copy2(src_zip, zip_copy)
                            state.jobs.update(
                                job.job_id,
                                progress=50.0,
                                message="در حال تحلیل فایل‌های داخل کلاس (صدا، ویدیو، PDF و چت)...",
                            )
                            analysis = analyze_session_zip(
                                zip_copy,
                                session_key=session_key,
                                extract_dir=extract_dir,
                                session_name=session_name,
                            )
                            state.sessions[session_key] = analysis
                            state.jobs.update(
                                job.job_id,
                                status="done",
                                progress=100.0,
                                message="تحلیل کلاس کامل شد!",
                                result=analysis,
                            )
                        except Exception as exc:
                            state.jobs.update(
                                job.job_id,
                                status="error",
                                message=f"خطا در تحلیل فایل ZIP: {exc}",
                                error=str(exc),
                            )

                    state.jobs.run_in_background(job.job_id, worker)
                    self._send_json({"job_id": job.job_id})
                    return

                if path == "/api/upload-zip":
                    length = int(self.headers.get("Content-Length") or "0")
                    if length <= 0:
                        self._send_json({"error": "فایلی ارسال نشده است."}, status=400)
                        return

                    raw_filename = unquote(self.headers.get("X-Filename") or "session.zip")
                    session_name = sanitize_filename(Path(raw_filename).stem, fallback="session")
                    session_key = uuid.uuid4().hex[:10]
                    session_dir = WORK_DIR / session_key
                    session_dir.mkdir(parents=True, exist_ok=True)
                    zip_dest = session_dir / f"{session_name}.zip"
                    extract_dir = session_dir / "extracted"

                    remaining = length
                    with open(zip_dest, "wb") as out:
                        while remaining > 0:
                            chunk = self.rfile.read(min(65536, remaining))
                            if not chunk:
                                break
                            out.write(chunk)
                            remaining -= len(chunk)

                    job = state.jobs.create("analyze", "فایل دریافت شد. در حال تحلیل محتوای کلاس...")

                    def worker() -> None:
                        try:
                            state.jobs.update(
                                job.job_id,
                                progress=45.0,
                                message="در حال تحلیل صدا، ویدیو، فایل‌ها و چت کلاس...",
                            )
                            analysis = analyze_session_zip(
                                zip_dest,
                                session_key=session_key,
                                extract_dir=extract_dir,
                                session_name=session_name,
                            )
                            state.sessions[session_key] = analysis
                            state.jobs.update(
                                job.job_id,
                                status="done",
                                progress=100.0,
                                message="تحلیل کلاس کامل شد!",
                                result=analysis,
                            )
                        except Exception as exc:
                            state.jobs.update(
                                job.job_id,
                                status="error",
                                message=f"فایل ZIP معتبر نیست یا خطایی رخ داد: {exc}",
                                error=str(exc),
                            )

                    state.jobs.run_in_background(job.job_id, worker)
                    self._send_json({"job_id": job.job_id})
                    return

                if path == "/api/process":
                    body = self._read_json()
                    session_key = str(body.get("session_key") or "")
                    options = body.get("options") or {}
                    analysis = state.sessions.get(session_key)
                    if not analysis:
                        self._send_json({"error": "اطلاعات این جلسه پیدا نشد. لطفاً دوباره بارگذاری کنید."}, status=404)
                        return

                    job = state.jobs.create("process", "در حال آماده‌سازی خروجی‌های انتخابی...")

                    def worker() -> None:
                        try:
                            def on_progress(pct: float, msg: str) -> None:
                                state.jobs.update(job.job_id, progress=pct, message=msg)

                            res = process_session_outputs(analysis, options, progress_cb=on_progress)
                            state.jobs.update(
                                job.job_id,
                                status="done",
                                progress=100.0,
                                message="عملیات با موفقیت به پایان رسید!",
                                result=res,
                            )
                        except Exception as exc:
                            state.jobs.update(
                                job.job_id,
                                status="error",
                                message=str(exc),
                                error=str(exc),
                            )

                    state.jobs.run_in_background(job.job_id, worker)
                    self._send_json({"job_id": job.job_id})
                    return

                if path == "/api/open-folder":
                    body = self._read_json()
                    folder = Path(str(body.get("path") or "")).resolve()
                    allowed_roots = (str(OUTPUT_DIR.resolve()), str(WORK_DIR.resolve()))
                    if not any(str(folder).startswith(r) for r in allowed_roots) or not folder.is_dir():
                        self._send_json({"error": "مسیر پوشه معتبر نیست."}, status=403)
                        return
                    _open_folder_in_os(folder)
                    self._send_json({"ok": True})
                    return

                if path == "/api/settings":
                    body = self._read_json()
                    updated = save_settings(body)
                    self._send_json(updated)
                    return

                if path == "/api/storage/delete":
                    body = self._read_json()
                    kind = str(body.get("kind") or "")
                    item_id = str(body.get("id") or "")
                    deleted = delete_storage_item(kind, item_id)
                    if kind == "cache" and item_id in state.sessions:
                        del state.sessions[item_id]
                    self._send_json({"deleted": deleted, "storage": get_storage_summary()})
                    return

                if path == "/api/storage/clear":
                    body = self._read_json()
                    kind = str(body.get("kind") or "")
                    count = clear_storage_bucket(kind)
                    if kind == "cache":
                        state.sessions.clear()
                    self._send_json({"deleted_count": count, "storage": get_storage_summary()})
                    return

                self.send_error(HTTPStatus.NOT_FOUND, "Not Found")
            except ValueError as ve:
                self._send_json({"error": str(ve)}, status=400)
            except Exception as exc:
                self._send_json({"error": f"خطای غیرمنتظره: {exc}"}, status=500)

    return RequestHandler


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def start_server(host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    state = AppState()
    handler = create_handler(state)
    server = ReusableThreadingHTTPServer((host, port), handler)
    return server
