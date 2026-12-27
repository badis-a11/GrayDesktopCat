@echo off
rem ===========================================================================
rem  GrayDesktopCat - build the PyInstaller app and the Inno Setup installer
rem
rem  Requirements on Windows:
rem      py -3 -m pip install -r requirements.txt -r requirements-build.txt
rem      Inno Setup 6.6+ or Inno Setup 7 (https://jrsoftware.org/isdl.php)
rem
rem  Output:
rem      dist\GrayDesktopCat\GrayDesktopCat.exe
rem      dist\installer\GrayDesktopCat_Setup.exe
rem ===========================================================================
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build_installer.ps1" %*
if errorlevel 1 (
    echo [GrayDesktopCat] Installer build failed.
    exit /b 1
)
endlocal
