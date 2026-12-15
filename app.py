#!/usr/bin/env python3
"""
Entry point for the Adobe Connect Class Downloader & Smart Extractor.

Runs a local web interface using 100% Python standard library (cross-platform:
macOS, Windows, Linux) and opens it automatically in your default browser.
"""

import argparse
import socket
import sys
import threading
import time
import webbrowser

from class_downloader.config import OUTPUT_DIR, get_ffmpeg_path
from class_downloader.web.server import start_server


def find_free_port(preferred: int = 8765) -> int:
    for port in range(preferred, preferred + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def main() -> int:
    parser = argparse.ArgumentParser(description="دانلود و استخراج هوشمند کلاس آنلاین (Adobe Connect)")
    parser.add_argument("--host", default="127.0.0.1", help="Host to bind (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Preferred port (default: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open browser automatically")
    args = parser.parse_args()

    port = find_free_port(args.port) if args.port > 0 else find_free_port(8765)
    server = start_server(args.host, port)
    actual_port = server.server_address[1]
    url = f"http://{args.host}:{actual_port}"

    ffmpeg = get_ffmpeg_path()
    print("=" * 60)
    print("  Class Downloader — استودیو دانلود کلاس آنلاین (v2.0)")
    print("=" * 60)
    print(f"  آدرس برنامه : {url}")
    print(f"  پوشه خروجی  : {OUTPUT_DIR}")
    print(f"  وضعیت FFmpeg: {'فعال (' + ffmpeg + ')' if ffmpeg else 'نصب نیست (فقط استخراج فایل‌ها فعال است)'}")
    print("  برای خروج، کلیدهای Ctrl+C را فشار دهید.")
    print("=" * 60)
    print(f"AMIRREZA_READY {url}", flush=True)

    if not args.no_browser:
        def _open() -> None:
            time.sleep(0.35)
            webbrowser.open(url)
        threading.Thread(target=_open, daemon=True).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nبرنامه با موفقیت بسته شد.")
    finally:
        server.server_close()

    return 0


if __name__ == "__main__":
    sys.exit(main())
