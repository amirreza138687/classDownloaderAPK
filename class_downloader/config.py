"""Configuration, persistent user settings, and cross-platform binary discovery."""

import json
import os
import platform
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, Optional

APP_NAME = "Class Downloader"
APP_AUTHOR = "AmiRRezA"
APP_VERSION = "2.1.0"

BASE_DIR = Path(__file__).resolve().parent.parent

# When packaged as a macOS .app (or via env override), store user data in a writable folder
_custom_data_dir = os.environ.get("AMIRREZA_APP_DATA_DIR", "").strip()
if _custom_data_dir:
    DATA_DIR = Path(_custom_data_dir).expanduser().resolve()
elif ".app/Contents/" in str(BASE_DIR):
    DATA_DIR = Path.home() / "Documents" / APP_NAME
else:
    DATA_DIR = BASE_DIR

WORK_DIR = DATA_DIR / "workspace_cache"
OUTPUT_DIR = DATA_DIR / "outputs"
SETTINGS_FILE = DATA_DIR / "settings.json"

WORK_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_SETTINGS: Dict[str, Any] = {
    "auto_clean_cache": False,
    "default_video_quality": "balanced",  # compact | balanced | high
    "default_audio_bitrate": "128k",      # 64k | 128k | 192k
}


def load_settings() -> Dict[str, Any]:
    settings = dict(DEFAULT_SETTINGS)
    if SETTINGS_FILE.is_file():
        try:
            loaded = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                settings.update(loaded)
        except Exception:
            pass
    return settings


def save_settings(updates: Dict[str, Any]) -> Dict[str, Any]:
    settings = load_settings()
    for key in DEFAULT_SETTINGS:
        if key in updates:
            settings[key] = updates[key]
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
    return settings


def _find_binary(name: str) -> Optional[str]:
    """Locate ffmpeg or ffprobe across macOS, Windows, and Linux."""
    found = shutil.which(name)
    if found:
        return found

    system = platform.system().lower()
    candidates = []

    # Check next to the frozen executable and script first (bundled portable binary)
    exe_suffix = ".exe" if system == "windows" else ""
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / f"{name}{exe_suffix}")
        candidates.append(exe_dir / "bin" / f"{name}{exe_suffix}")
    candidates.append(BASE_DIR / f"{name}{exe_suffix}")
    candidates.append(BASE_DIR / "bin" / f"{name}{exe_suffix}")
    candidates.append(DATA_DIR / "bin" / f"{name}{exe_suffix}")

    if system == "darwin":
        candidates.extend([
            Path(f"/opt/homebrew/bin/{name}"),
            Path(f"/usr/local/bin/{name}"),
            Path(f"/opt/local/bin/{name}"),
        ])
    elif system == "windows":
        candidates.extend([
            Path(f"C:/ffmpeg/bin/{name}.exe"),
            Path(f"C:/Program Files/ffmpeg/bin/{name}.exe"),
            Path(os.environ.get("LOCALAPPDATA", "")) / "ffmpeg" / "bin" / f"{name}.exe",
        ])
    else:
        candidates.extend([
            Path(f"/usr/bin/{name}"),
            Path(f"/usr/local/bin/{name}"),
            Path(f"/snap/bin/{name}"),
        ])

    for path in candidates:
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)

    if name == "ffmpeg":
        try:
            import imageio_ffmpeg  # type: ignore

            return imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            pass

    return None


def get_ffmpeg_path() -> Optional[str]:
    return _find_binary("ffmpeg")


def get_ffprobe_path() -> Optional[str]:
    return _find_binary("ffprobe")


def get_user_downloads_dir() -> Path:
    """Return the user's default Downloads directory if it exists."""
    return Path.home() / "Downloads"
