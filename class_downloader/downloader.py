"""Download Adobe Connect ZIP archives with progress tracking and auth detection."""

import os
import ssl
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Dict, List, Optional

from .config import get_user_downloads_dir

ZIP_MAGIC_HEADERS = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")


class AuthRequiredError(Exception):
    """Raised when the Adobe Connect server requires browser login / session cookie."""

    def __init__(self, message: str, zip_url: str, status_code: Optional[int] = None):
        super().__init__(message)
        self.zip_url = zip_url
        self.status_code = status_code


def normalize_cookie_header(raw_cookie: str) -> str:
    """Accept raw Cookie header, 'BREEZESESSION=...', or a bare session token."""
    text = raw_cookie.strip()
    if not text:
        return ""
    if text.lower().startswith("cookie:"):
        text = text.split(":", 1)[1].strip()
    if "=" not in text:
        return f"BREEZESESSION={text}"
    return text


def download_zip(
    zip_url: str,
    dest_path: Path,
    cookie: str = "",
    allow_insecure_ssl: bool = False,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    timeout: int = 30,
) -> Path:
    """
    Download a ZIP file from Adobe Connect with progress reporting.
    Detects login redirects (HTML responses) and raises AuthRequiredError.
    """
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = dest_path.with_suffix(".zip.part")

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept": "application/zip, application/octet-stream, */*",
    }
    cookie_header = normalize_cookie_header(cookie)
    if cookie_header:
        headers["Cookie"] = cookie_header

    req = urllib.request.Request(zip_url, headers=headers)
    ssl_ctx = ssl._create_unverified_context() if allow_insecure_ssl else ssl.create_default_context()

    if progress_cb:
        progress_cb(0, 0, "در حال اتصال به سرور دانشگاه...")

    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ssl_ctx) as resp:
            status = getattr(resp, "status", 200)
            content_type = (resp.headers.get("Content-Type") or "").lower()
            content_length_raw = resp.headers.get("Content-Length")
            total_bytes = int(content_length_raw) if (content_length_raw and content_length_raw.isdigit()) else 0

            if status in (401, 403):
                raise AuthRequiredError(
                    "سرور دانشگاه برای دانلود این جلسه نیاز به احراز هویت (لاگین) دارد.",
                    zip_url=zip_url,
                    status_code=status,
                )

            if "text/html" in content_type or "application/xhtml" in content_type:
                raise AuthRequiredError(
                    "این کلاس خصوصی است و سرور به جای فایل ZIP، صفحه ورود (Login) را برگرداند.",
                    zip_url=zip_url,
                    status_code=status,
                )

            downloaded = 0
            chunk_size = 64 * 1024
            first_chunk_checked = False

            with open(temp_path, "wb") as out_file:
                while True:
                    chunk = resp.read(chunk_size)
                    if not chunk:
                        break
                    if not first_chunk_checked:
                        first_chunk_checked = True
                        if not chunk.startswith(ZIP_MAGIC_HEADERS):
                            out_file.close()
                            if temp_path.exists():
                                temp_path.unlink()
                            raise AuthRequiredError(
                                "فایل دریافتی از سرور، فایل ZIP معتبر نیست (احتمالاً نیاز به لاگین در سایت دانشگاه دارد).",
                                zip_url=zip_url,
                                status_code=status,
                            )
                    out_file.write(chunk)
                    downloaded += len(chunk)
                    if progress_cb:
                        progress_cb(downloaded, total_bytes, "در حال دانلود فایل کلاس...")

            if downloaded == 0:
                if temp_path.exists():
                    temp_path.unlink()
                raise ValueError("فایل دانلود شده خالی است.")

            os.replace(temp_path, dest_path)
            if progress_cb:
                progress_cb(downloaded, total_bytes or downloaded, "دانلود کامل شد.")
            return dest_path

    except urllib.error.HTTPError as exc:
        if temp_path.exists():
            temp_path.unlink()
        if exc.code in (401, 403):
            raise AuthRequiredError(
                f"دسترسی به جلسه نیاز به ورود (Login) دارد (خطای {exc.code}).",
                zip_url=zip_url,
                status_code=exc.code,
            ) from exc
        if exc.code == 404:
            raise ValueError(
                "فایل ZIP این جلسه روی سرور پیدا نشد (خطای 404). مطمئن شوید لینک مربوط به جلسه ضبط‌شده است."
            ) from exc
        raise ValueError(f"خطای سرور هنگام دانلود (کد {exc.code}): {exc.reason}") from exc
    except urllib.error.URLError as exc:
        if temp_path.exists():
            temp_path.unlink()
        reason = str(exc.reason)
        if "CERTIFICATE_VERIFY_FAILED" in reason:
            raise ValueError(
                "گواهی SSL سایت دانشگاه معتبر نیست. گزینه «نادیده گرفتن خطای SSL» را فعال کرده و دوباره تلاش کنید."
            ) from exc
        raise ValueError(f"خطا در اتصال به سرور: {reason}") from exc
    except Exception:
        if temp_path.exists():
            temp_path.unlink()
        raise


def list_recent_download_zips(limit: int = 10) -> List[Dict[str, object]]:
    """List recently modified .zip files in the user's Downloads folder."""
    downloads_dir = get_user_downloads_dir()
    if not downloads_dir.is_dir():
        return []

    zips = []
    try:
        for entry in downloads_dir.iterdir():
            if entry.is_file() and entry.suffix.lower() == ".zip":
                try:
                    stat = entry.stat()
                    zips.append({
                        "name": entry.name,
                        "path": str(entry),
                        "size": stat.st_size,
                        "mtime": stat.st_mtime,
                        "age_seconds": max(0, int(time.time() - stat.st_mtime)),
                    })
                except OSError:
                    continue
    except OSError:
        return []

    zips.sort(key=lambda item: float(item["mtime"]), reverse=True)
    return zips[:limit]
