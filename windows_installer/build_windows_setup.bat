@echo off
chcp 65001 >nul
title Build All-in-One Class-Downloader-Setup.exe
cd /d "%~dp0\.."

echo [1/4] Checking Python build tools (PyInstaller + pywebview)...
python -m pip install --upgrade pyinstaller pywebview
if %errorlevel% neq 0 goto :fail

echo [2/4] Checking portable FFmpeg and FFprobe for Windows...
if exist "%CD%\windows_installer\ffmpeg_bin\ffmpeg.exe" goto :ffmpeg_ready

if not exist "%CD%\windows_installer\ffmpeg_bin" mkdir "%CD%\windows_installer\ffmpeg_bin"
echo Downloading FFmpeg essentials ~90MB with curl...
curl.exe -L --progress-bar -o "%TEMP%\ffmpeg_essentials.zip" "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
if %errorlevel% neq 0 goto :ffmpeg_dl_fail

echo Extracting ffmpeg.exe and ffprobe.exe...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; $zip='%TEMP%\ffmpeg_essentials.zip'; $ext='%TEMP%\ffmpeg_essentials_ext'; if (Test-Path $ext) { Remove-Item -Recurse -Force $ext }; Expand-Archive -Path $zip -DestinationPath $ext -Force; $binDir=(Get-ChildItem -Path $ext -Recurse -Filter 'ffmpeg.exe' | Select-Object -First 1).DirectoryName; Copy-Item (Join-Path $binDir 'ffmpeg.exe') '%CD%\windows_installer\ffmpeg_bin\ffmpeg.exe' -Force; Copy-Item (Join-Path $binDir 'ffprobe.exe') '%CD%\windows_installer\ffmpeg_bin\ffprobe.exe' -Force; Remove-Item -Force $zip; Remove-Item -Recurse -Force $ext"
if %errorlevel% neq 0 goto :ffmpeg_ext_fail
echo FFmpeg and FFprobe ready!
goto :build_py

:ffmpeg_ready
echo FFmpeg and FFprobe already cached in windows_installer\ffmpeg_bin\

:build_py
echo [3/4] Building standalone Windows desktop executable (ClassDownloader.exe)...
pyinstaller --noconfirm --clean ^
    --onedir --windowed ^
    --name "ClassDownloader" ^
    --paths "%CD%" ^
    --icon "%CD%\windows_installer\AppIcon.ico" ^
    --distpath "%CD%\windows_installer\build_dist" ^
    --workpath "%CD%\windows_installer\build_tmp" ^
    --specpath "%CD%\windows_installer\build_tmp" ^
    --add-data "%CD%\class_downloader\web\static;class_downloader\web\static" ^
    "%CD%\windows_installer\launcher_win.py"
if %errorlevel% neq 0 goto :py_fail

echo [4/4] Building All-in-One Windows Setup Wizard (Class-Downloader-Setup.exe)...
set "ISCC="
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not "%ISCC%"=="" goto :run_inno

echo [INFO] Inno Setup 6 not found. Installing via winget...
winget install --id JRSoftware.InnoSetup -e --accept-source-agreements --accept-package-agreements
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if "%ISCC%"=="" goto :inno_missing

:run_inno
"%ISCC%" "%CD%\windows_installer\ClassDownloader.iss"
if %errorlevel% neq 0 goto :inno_fail

echo Copying installer to target folder...
if not exist "%CD%\target" mkdir "%CD%\target"
copy /y "%CD%\dist\Class-Downloader-Setup.exe" "%CD%\target\Class-Downloader-Setup.exe" >nul

echo Cleaning up temporary build folders...
if exist "%CD%\windows_installer\build_tmp" rmdir /s /q "%CD%\windows_installer\build_tmp"
if exist "%CD%\windows_installer\build_dist" rmdir /s /q "%CD%\windows_installer\build_dist"

echo.
echo ============================================================
echo   SUCCESS! All-in-One Windows Installer ready at:
echo   target\Class-Downloader-Setup.exe
echo   Includes Python + PyWebView + FFmpeg + FFprobe!
echo ============================================================
pause
exit /b 0

:ffmpeg_dl_fail
echo [ERROR] Failed to download FFmpeg! Check internet connection and try again.
pause
exit /b 1

:ffmpeg_ext_fail
echo [ERROR] Failed to extract FFmpeg!
pause
exit /b 1

:py_fail
echo [ERROR] PyInstaller failed!
pause
exit /b 1

:inno_missing
echo [ERROR] Please install Inno Setup 6 from https://jrsoftware.org/isdl.php and run this script again.
pause
exit /b 1

:inno_fail
echo [ERROR] Inno Setup build failed!
pause
exit /b 1

:fail
echo [ERROR] Build step failed!
pause
exit /b 1
