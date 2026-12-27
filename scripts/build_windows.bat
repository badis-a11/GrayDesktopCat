@echo off
rem ===========================================================================
rem  GrayDesktopCat - build a standalone Windows 10/11 x64 app with PyInstaller
rem
rem  Requirements (run once in the project root):
rem      py -3 -m pip install -r requirements.txt -r requirements-build.txt
rem
rem  Output:
rem      dist\GrayDesktopCat\GrayDesktopCat.exe   (one-folder build)
rem
rem  The bundled assets\ (extracted frames + spritesheet + installer art) and
rem  config\ (default settings) are added as read-only data. A frozen build
rem  stores the user's saved position/settings in %APPDATA%\GrayDesktopCat\settings.json.
rem
rem  To also build the installer (dist\installer\GrayDesktopCat_Setup.exe), run:
rem      scripts\build_installer.bat
rem ===========================================================================
setlocal
cd /d "%~dp0.."

where python >nul 2>nul
if errorlevel 1 (
    echo [GrayDesktopCat] Python was not found on PATH.
    echo [GrayDesktopCat] Install 64-bit Python 3.10+ and retry.
    exit /b 1
)

if not exist "assets\images\animations\manifest.json" (
    echo [GrayDesktopCat] Animation assets not found - extracting from spritesheet first...
    python scripts\extract_sprites.py
    if errorlevel 1 (
        echo [GrayDesktopCat] Asset extraction failed. Aborting build.
        exit /b 1
    )
)

if not exist "assets\icons\cat.ico" (
    python scripts\make_icon.py
    if errorlevel 1 (
        echo [GrayDesktopCat] Icon generation failed. Aborting build.
        exit /b 1
    )
)

rem Refresh the Windows version resource from APP_VERSION in src\main.py.
python scripts\make_version_info.py
if errorlevel 1 (
    echo [GrayDesktopCat] Could not generate packaging\windows\version_info.txt.
    exit /b 1
)

rem Bundle every Python dependency from requirements.txt so the installed app
rem needs no separately installed Python runtime or packages.  PyInstaller's
rem PyQt6 and NumPy hooks handle those packages; collect-all makes sure OpenCV
rem and Pillow data files/modules are present as well (OpenCV powers the full
rem frozen --check image validation).
python -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --windowed ^
    --noupx ^
    --name "GrayDesktopCat" ^
    --icon "assets\icons\cat.ico" ^
    --version-file "packaging\windows\version_info.txt" ^
    --paths "." ^
    --add-data "assets;assets" ^
    --add-data "config;config" ^
    --collect-all cv2 ^
    --collect-all PIL ^
    --exclude-module tkinter ^
    src\main.py

if errorlevel 1 (
    echo [GrayDesktopCat] Build failed.
    exit /b 1
)

if not exist "dist\GrayDesktopCat\GrayDesktopCat.exe" (
    echo [GrayDesktopCat] Build finished but dist\GrayDesktopCat\GrayDesktopCat.exe is missing.
    exit /b 1
)

echo.
echo [GrayDesktopCat] Build complete: dist\GrayDesktopCat\GrayDesktopCat.exe
echo [GrayDesktopCat] Run scripts\build_installer.bat to create GrayDesktopCat_Setup.exe
endlocal
