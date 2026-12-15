#!/usr/bin/env python3
"""
Build distributable installers for AmiRRezA Class Downloader:
  1. macOS Native App Bundle: dist/AmiRRezA Class Downloader.app
  2. macOS Drag-and-Drop Installer DMG: dist/AmiRRezA-Class-Downloader-macOS.dmg
  3. Windows Portable & Installer ZIP: dist/AmiRRezA-Class-Downloader-Windows.zip
"""

import os
import shutil
import stat
import subprocess
import tempfile
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
APP_NAME = "Class Downloader"
BUNDLE_ID = "com.amirreza.classdownloader"
VERSION = "2.0.0"


def generate_icon_png(out_png: Path, size: int = 1024) -> None:
    """Draw a sleek luxury dark-indigo & gold app icon."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rounded squircle background with vertical gradient
    pad = int(size * 0.06)
    radius = int(size * 0.22)

    # Build gradient rectangle then mask with rounded rect
    grad = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(grad)
    for y in range(size):
        t = y / max(1, size - 1)
        r = int(15 + (67 - 15) * t)
        g = int(20 + (45 - 20) * t)
        b = int(46 + (138 - 46) * t)
        gdraw.line([(0, y), (size, y)], fill=(r, g, b, 255))

    mask = Image.new("L", (size, size), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle([pad, pad, size - pad, size - pad], radius=radius, fill=255)
    img.paste(grad, (0, 0), mask)

    draw = ImageDraw.Draw(img)
    # Subtle inner gold border
    border_pad = int(size * 0.085)
    draw.rounded_rectangle(
        [border_pad, border_pad, size - border_pad, size - border_pad],
        radius=int(size * 0.20),
        outline=(245, 196, 81, 140),
        width=max(4, size // 128),
    )

    # Stylized Graduation Cap (Gold)
    cx, cy = size // 2, int(size * 0.44)
    gold = (245, 196, 81, 255)
    white = (248, 250, 252, 245)

    cap_top = [
        (cx, cy - int(size * 0.19)),
        (cx + int(size * 0.29), cy - int(size * 0.04)),
        (cx, cy + int(size * 0.11)),
        (cx - int(size * 0.29), cy - int(size * 0.04)),
    ]
    draw.polygon(cap_top, fill=gold)

    # Cap base arc/body
    base_w = int(size * 0.18)
    base_top = cy + int(size * 0.05)
    base_bot = cy + int(size * 0.21)
    draw.rounded_rectangle(
        [cx - base_w, base_top, cx + base_w, base_bot],
        radius=int(size * 0.06),
        fill=white,
    )

    # Downward download arrow inside/below cap
    arrow_y = int(size * 0.72)
    aw = int(size * 0.045)
    draw.rounded_rectangle(
        [cx - aw, arrow_y - int(size * 0.07), cx + aw, arrow_y + int(size * 0.02)],
        radius=int(size * 0.015),
        fill=gold,
    )
    draw.polygon(
        [
            (cx - int(size * 0.11), arrow_y + int(size * 0.01)),
            (cx + int(size * 0.11), arrow_y + int(size * 0.01)),
            (cx, arrow_y + int(size * 0.11)),
        ],
        fill=gold,
    )

    img.save(out_png, "PNG")


def build_icns(out_icns: Path) -> None:
    """Create a macOS .icns icon file directly via Pillow."""
    with tempfile.TemporaryDirectory() as td:
        base_png = Path(td) / "icon_1024.png"
        generate_icon_png(base_png, 1024)
        src = Image.open(base_png)
        src.save(
            out_icns,
            format="ICNS",
            sizes=[(16, 16), (32, 32), (64, 64), (128, 128), (256, 256), (512, 512), (1024, 1024)],
        )


def build_ico(out_ico: Path) -> None:
    """Create a multi-resolution Windows .ico file directly via Pillow."""
    out_ico.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        base_png = Path(td) / "icon_1024.png"
        generate_icon_png(base_png, 1024)
        src = Image.open(base_png)
        src.save(
            out_ico,
            format="ICO",
            sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
        )


def copy_project_source(dest_src: Path) -> None:
    """Copy app.py and class_downloader package cleanly (excluding caches/outputs)."""
    dest_src.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / "app.py", dest_src / "app.py")
    shutil.copy2(ROOT / "README.md", dest_src / "README.md")

    def _ignore(_dir: str, names):
        return [n for n in names if n == "__pycache__" or n.endswith(".pyc") or n == ".DS_Store"]

    shutil.copytree(ROOT / "class_downloader", dest_src / "class_downloader", ignore=_ignore)


def build_macos_app_and_dmg() -> tuple[Path, Path]:
    app_bundle = DIST / f"{APP_NAME}.app"
    if app_bundle.exists():
        shutil.rmtree(app_bundle)

    contents = app_bundle / "Contents"
    macos_dir = contents / "MacOS"
    res_dir = contents / "Resources"
    src_dir = res_dir / "src"

    macos_dir.mkdir(parents=True, exist_ok=True)
    res_dir.mkdir(parents=True, exist_ok=True)

    # 1. Copy Python source
    copy_project_source(src_dir)

    # 2. Generate AppIcon.icns
    build_icns(res_dir / "AppIcon.icns")

    # 3. Info.plist (with native Swift executable + local networking enabled)
    info_plist = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleName</key>
    <string>{APP_NAME}</string>
    <key>CFBundleDisplayName</key>
    <string>{APP_NAME}</string>
    <key>CFBundleIdentifier</key>
    <string>{BUNDLE_ID}</string>
    <key>CFBundleVersion</key>
    <string>{VERSION}</string>
    <key>CFBundleShortVersionString</key>
    <string>{VERSION}</string>
    <key>CFBundleExecutable</key>
    <string>AmiRRezAApp</string>
    <key>CFBundleIconFile</key>
    <string>AppIcon</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>LSMinimumSystemVersion</key>
    <string>12.0</string>
    <key>NSHumanReadableCopyright</key>
    <string>© 2026 AmiRRezA</string>
    <key>NSHighResolutionCapable</key>
    <true/>
    <key>NSAppTransportSecurity</key>
    <dict>
        <key>NSAllowsLocalNetworking</key>
        <true/>
    </dict>
</dict>
</plist>
"""
    (contents / "Info.plist").write_text(info_plist, encoding="utf-8")

    # 4. Compile native Swift WKWebView desktop host (Universal macOS 12+ binary)
    swift_src = ROOT / "native_macos" / "MacApp.swift"
    native_bin = macos_dir / "AmiRRezAApp"
    with tempfile.TemporaryDirectory() as td:
        arm64_bin = Path(td) / "AmiRRezAApp_arm64"
        x86_bin = Path(td) / "AmiRRezAApp_x86_64"
        subprocess.run(
            [
                "swiftc",
                "-O",
                "-target", "arm64-apple-macos12.0",
                "-module-cache-path", "/tmp/swift_modcache",
                "-framework", "Cocoa",
                "-framework", "WebKit",
                str(swift_src),
                "-o", str(arm64_bin),
            ],
            check=True,
        )
        x86_proc = subprocess.run(
            [
                "swiftc",
                "-O",
                "-target", "x86_64-apple-macos12.0",
                "-module-cache-path", "/tmp/swift_modcache",
                "-framework", "Cocoa",
                "-framework", "WebKit",
                str(swift_src),
                "-o", str(x86_bin),
            ],
            check=False,
        )
        if x86_proc.returncode == 0 and x86_bin.is_file():
            subprocess.run(
                ["lipo", "-create", str(arm64_bin), str(x86_bin), "-output", str(native_bin)],
                check=True,
            )
        else:
            shutil.copy2(arm64_bin, native_bin)
    native_bin.chmod(native_bin.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    # Ad-hoc sign so Apple Silicon macOS accepts the bundle cleanly
    subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(app_bundle)], check=False)

    # 5. Build DMG installer with Applications symlink
    dmg_path = DIST / "Class-Downloader-macOS.dmg"
    if dmg_path.exists():
        dmg_path.unlink()

    with tempfile.TemporaryDirectory() as td:
        staging = Path(td) / "dmg_stage"
        staging.mkdir()
        shutil.copytree(app_bundle, staging / f"{APP_NAME}.app", symlinks=True)
        os.symlink("/Applications", staging / "Applications")
        (staging / "راهنمای نصب.txt").write_text(
            "Class Downloader — استودیو دانلود کلاس آنلاین\n"
            "==================================================\n\n"
            "۱. برنامه «Class Downloader.app» را بکشید و داخل پوشه Applications بیندازید.\n"
            "۲. از داخل Applications روی آن دابل‌کلیک کنید تا پنجره مستقل برنامه باز شود.\n"
            "۳. اگر مک پیام امنیتی (Unidentified Developer) داد، روی آیکون برنامه راست‌کلیک کرده و Open را بزنید.\n"
            "۴. فایل‌های خروجی شما در پوشه Documents / Class Downloader ذخیره می‌شوند.\n"
            "۵. برای تبدیل صدا به MP3 و ساخت ویدیوی MP4، نصب بودن FFmpeg (مثلاً با دستور brew install ffmpeg) لازم است.\n",
            encoding="utf-8",
        )
        subprocess.run(
            [
                "hdiutil", "create",
                "-volname", APP_NAME,
                "-srcfolder", str(staging),
                "-ov",
                "-format", "UDZO",
                str(dmg_path),
            ],
            check=True,
        )

    return app_bundle, dmg_path


def build_windows_package() -> Path:
    win_zip = DIST / "AmiRRezA-Class-Downloader-Windows.zip"
    if win_zip.exists():
        win_zip.unlink()

    with tempfile.TemporaryDirectory() as td:
        stage = Path(td) / "AmiRRezA-Class-Downloader"
        copy_project_source(stage)

        run_bat = """@echo off
chcp 65001 >nul
title AmiRRezA Class Downloader
cd /d "%~dp0"

where python >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] Python 3 is not installed on this computer.
    echo Please install Python 3 from https://www.python.org/downloads/
    echo (Check "Add Python to PATH" during installation)
    pause
    exit /b 1
)

where ffmpeg >nul 2>&1
if %errorlevel% neq 0 (
    echo [INFO] FFmpeg not found. Attempting quick install via winget...
    where winget >nul 2>&1
    if %errorlevel% equ 0 (
        winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements
    ) else (
        echo [WARN] Please install FFmpeg to enable MP3/MP4 conversion.
    )
)

echo Starting AmiRRezA Class Downloader (Standalone Window)...
start "" /b python app.py --host 127.0.0.1 --port 8765 --no-browser
timeout /t 2 /nobreak >nul

if exist "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" (
    start "" "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" --app=http://127.0.0.1:8765 --window-size=1060,800
) else if exist "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" (
    start "" "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" --app=http://127.0.0.1:8765 --window-size=1060,800
) else (
    start "" http://127.0.0.1:8765
)
exit /b 0
"""
        (stage / "Run_AmiRRezA_Downloader.bat").write_text(run_bat, encoding="utf-8")

        build_exe_bat = """@echo off
chcp 65001 >nul
title Build Standalone EXE - AmiRRezA
cd /d "%~dp0"
python -m pip install --upgrade pyinstaller
pyinstaller --noconfirm --onefile --name "AmiRRezA_Class_Downloader" --add-data "class_downloader/web/static;class_downloader/web/static" app.py
echo Done! Check the dist folder for AmiRRezA_Class_Downloader.exe
pause
"""
        (stage / "Build_Windows_EXE.bat").write_text(build_exe_bat, encoding="utf-8")

        (stage / "راهنمای_اجرا_در_ویندوز.txt").write_text(
            "استودیو دانلود کلاس آنلاین — ساخته شده توسط AmiRRezA\n"
            "==================================================\n\n"
            "۱. فایل ZIP را Extract (از حالت فشرده خارج) کنید.\n"
            "۲. روی فایل «Run_AmiRRezA_Downloader.bat» دابل‌کلیک کنید.\n"
            "۳. برنامه خودکار وضعیت Python و FFmpeg را چک می‌کند و رابط کاربری فارسی را در مرورگر باز می‌کند.\n"
            "۴. اگر می‌خواهید روی ویندوز فایل تک‌فایل .exe بسازید، «Build_Windows_EXE.bat» را اجرا کنید.\n",
            encoding="utf-8",
        )

        with zipfile.ZipFile(win_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in stage.rglob("*"):
                if item.is_file():
                    zf.write(item, arcname=item.relative_to(Path(td)))

    return win_zip


def main() -> None:
    DIST.mkdir(parents=True, exist_ok=True)
    # Remove old branded artifacts if present
    for old_name in (
        "AmiRRezA Class Downloader.app",
        "AmiRRezA-Class-Downloader-macOS.dmg",
        "AmiRRezA-Class-Downloader-Windows.zip",
    ):
        old_path = DIST / old_name
        if old_path.is_dir():
            shutil.rmtree(old_path)
        elif old_path.is_file():
            old_path.unlink()

    ico_path = ROOT / "windows_installer" / "AppIcon.ico"
    build_ico(ico_path)

    app_bundle, dmg_path = build_macos_app_and_dmg()
    print("Built macOS App :", app_bundle)
    print("Built macOS DMG :", dmg_path, f"({dmg_path.stat().st_size / 1024:.1f} KB)")
    print("Built Win Icon  :", ico_path, f"({ico_path.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    main()
