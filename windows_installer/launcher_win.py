"""
Standalone Windows Desktop App entry point for Class Downloader.
Designed to be packaged with PyInstaller (--windowed) and installed via Inno Setup.
"""

import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

# Store user outputs & cache in Documents\Class Downloader (writable even when installed in Program Files)
os.environ.setdefault(
    "AMIRREZA_APP_DATA_DIR",
    str(Path.home() / "Documents" / "Class Downloader"),
)

# When frozen by PyInstaller, ensure bundled ffmpeg/ffprobe next to the exe are on PATH
if getattr(sys, "frozen", False):
    exe_dir = Path(sys.executable).resolve().parent
    os.environ["PATH"] = str(exe_dir) + os.pathsep + os.environ.get("PATH", "")

from class_downloader.web.server import start_server  # noqa: E402


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _open_edge_app_fallback(url: str) -> None:
    """Fallback standalone window using Microsoft Edge / Chrome --app mode."""
    candidates = [
        Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("PROGRAMFILES", "")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Google/Chrome/Application/chrome.exe",
    ]
    for browser in candidates:
        if browser.is_file():
            proc = subprocess.Popen([str(browser), f"--app={url}", "--window-size=1060,800"])
            proc.wait()
            return
    import webbrowser
    webbrowser.open(url)
    # Keep server alive until user closes process
    while True:
        time.sleep(1)


def main() -> int:
    port = _find_free_port()
    url = f"http://127.0.0.1:{port}"
    server = start_server("127.0.0.1", port)

    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    try:
        try:
            import webview  # type: ignore

            webview.create_window(
                "Class Downloader",
                url=url,
                width=1060,
                height=800,
                min_size=(720, 560),
                background_color="#070b14",
            )
            webview.start(gui="edgechromium")
        except Exception:
            _open_edge_app_fallback(url)
    finally:
        server.shutdown()
        server.server_close()

    return 0


if __name__ == "__main__":
    sys.exit(main())
