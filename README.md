# GrayDesktopCat

GrayDesktopCat is a lightweight desktop pet for Windows and Linux: a gray-and-white cat that lives on your desktop, wanders along the bottom of the screen, naps, jumps when you click it, sits and looks up, and can be dragged anywhere. The interface is built with **PyQt6**; the animation frames are bundled in the repository and the Windows application is self-contained — no separate Python installation is required.

![GrayDesktopCat animation preview](assets/images/previews/preview_all.gif)

## Download

Windows builds are published on the [GitHub Releases page](https://github.com/badis-a11/GrayDesktopCat/releases).

The latest Windows release provides:

- **`GrayDesktopCat_Setup.exe`** — 64-bit installer for Windows 10/11 (x64).
- **`SHA256SUMS.txt`** — SHA-256 checksum for the installer.

Direct links to the latest release assets:

- [Download GrayDesktopCat_Setup.exe](https://github.com/badis-a11/GrayDesktopCat/releases/latest/download/GrayDesktopCat_Setup.exe)
- [Download SHA256SUMS.txt](https://github.com/badis-a11/GrayDesktopCat/releases/latest/download/SHA256SUMS.txt)

Verify the download in PowerShell before running it:

```powershell
(Get-FileHash .\GrayDesktopCat_Setup.exe -Algorithm SHA256).Hash.ToLower()
Get-Content .\SHA256SUMS.txt
```

The two hashes must match. On Linux/macOS you can also run `sha256sum -c SHA256SUMS.txt`.

> The installer is not code-signed, so Windows SmartScreen may show an "Unknown publisher" warning. Choose **More info → Run anyway** after verifying the checksum.

## Features

- Animated desktop pet with six animations: **Walk Right**, **Walk Left**, **Idle**, **Sleep**, **Jump / Play**, and **Sit & Look Up**.
- Transparent, frameless, always-on-top window that stays out of the taskbar.
- **Left-click** to play Jump / Play; **drag** to carry the cat; **right-click** for the action menu.
- Autonomous behavior: wandering with screen-edge bouncing, sitting, napping after inactivity, and waking up again.
- Settings for size, animation speed, walking speed, nap timeout, auto-wander, always-on-top, and Windows sign-in launch.
- Position and settings are saved automatically and restored on the next launch.
- Single-instance guard: launching the app again shows the existing cat instead of starting a second one.
- Optional system tray icon with show/hide, preview, settings, and quit actions.
- Built-in animation gallery (**Preview Animations…**) and headless asset validation (`--check`).
- Windows installer with Start Menu and optional Desktop shortcuts, optional launch at sign-in, clean upgrades, and clean uninstallation.

## Installation

### Windows 10/11 (64-bit)

1. Download `GrayDesktopCat_Setup.exe` from [GitHub Releases](https://github.com/badis-a11/GrayDesktopCat/releases).
2. Optionally verify its SHA-256 checksum against `SHA256SUMS.txt` (see [Download](#download)).
3. Run `GrayDesktopCat_Setup.exe`.
4. Choose whether to install for the current user (default, no administrator prompt, into `%LOCALAPPDATA%\Programs\GrayDesktopCat`) or for all users (into Program Files).
5. Select the optional **Desktop shortcut** and **Start automatically when I sign in** tasks. A Start Menu group with **GrayDesktopCat** and **Uninstall GrayDesktopCat** is always created.
6. Leave **Launch GrayDesktopCat** checked on the final page to start the cat immediately.

The installer includes the Python runtime, PyQt6, the other Python dependencies, all animation assets, the application icon, and the default configuration. Python does **not** need to be installed separately.

Silent installation (skipping the Desktop shortcut and sign-in launch):

```bat
GrayDesktopCat_Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /MERGETASKS="!desktopicon,!autostart"
```

Silent installation for all users (requires an elevated prompt):

```bat
GrayDesktopCat_Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /ALLUSERS
```

To uninstall, use **Settings → Apps → Installed apps → GrayDesktopCat → Uninstall**, the Start Menu uninstall shortcut, or **Uninstall GrayDesktopCat** in the installed folder. The uninstaller stops a running pet, removes installed files, shortcuts, the sign-in entry, and the app's own `%APPDATA%\GrayDesktopCat` settings folder. It does not touch unrelated user files.

### From source (Windows, Linux)

Requirements: Python 3.10 or newer. The source tree is developed and tested with Python 3.14 on Linux and the Windows build/test workflow runs Python 3.12 x64.

```bash
python -m pip install -r requirements.txt
python src/main.py
```

On Linux, the app runs under X11 or Wayland with Qt's platform plugins; it is not a native Windows-only application. macOS is not officially tested.

Command-line options:

```bash
python src/main.py            # launch the desktop pet
python src/main.py --preview  # open only the animation preview gallery
python src/main.py --check    # validate assets and metadata without a display
python src/main.py --quit     # ask a running instance to save its position and exit
python src/main.py --version  # print the application version
```

## Usage

| Action | Result |
|---|---|
| Left-click the cat | Plays the Jump / Play animation once, then returns to normal behavior. |
| Drag the cat | Picks the cat up in a calm idle pose and moves it with the pointer. On release, the new position is clamped to the screen and saved. |
| Right-click the cat | Opens the context menu: *Take a Nap* / *Wake Up*, *Play (Jump)*, *Sit & Look Up*, *Walk Left*, *Walk Right*, *Preview Animations…*, *Settings…*, and *Quit*. |
| Tray icon left-click | Shows or hides the pet (when a system tray is available). |
| Tray icon right-click | Show/Hide, Preview Animations…, Settings…, Quit. |

The cat idles, walks left or right, sits and looks up, or falls asleep after the configured inactivity timeout. A sleeping cat wakes up on its own or through the menu. Clicking, dragging, or using the menu resets the inactivity timer.

### Settings

Open **Settings…** from the context menu or tray icon. Changes apply live when you press **Save**:

- Size scale: 0.5×–2.0×
- Animation speed: 0.25×–3.0×
- Walking speed: 10–240 px/s
- Nap timeout: 10–600 s
- Auto-wander on/off
- Always on top on/off
- **Start GrayDesktopCat when Windows starts** (Windows only; stored in `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\GrayDesktopCat`, not in `settings.json`)

**Restore Defaults** resets the controls to the shipped defaults.

Settings are stored as JSON. When running from source the file is `config/settings.json`; the installed Windows build stores user settings in `%APPDATA%\GrayDesktopCat\settings.json` (Linux: `~/.config/GrayDesktopCat/settings.json`). Hand-edited values are sanitized and clamped on load.

```json
{
  "schema_version": 1,
  "pet": {
    "scale": 1.0,
    "always_on_top": true,
    "position": null
  },
  "behavior": {
    "auto_wander": true,
    "walk_speed": 60,
    "sleep_after_seconds": 45,
    "fps_scale": 1.0
  },
  "ui": {
    "show_tray_icon": true
  }
}
```

`pet.position` is `null` until the cat is first dragged; afterwards it stores the horizontal centre and feet baseline in pixels.

## Animations and assets

Every frame is matted to a shared transparent **240×280 RGBA** canvas anchored at the bottom centre, with the sprite baseline on row 267.

| Animation | Frames | FPS | Playback | Files (under `assets/images/`) |
|---|---:|---:|---|---|
| Walk Right | 8 | 10 | Loop | `fallback/walk_right/walk_1..8.png` |
| Walk Left | 8 | 10 | Loop | `walk_left_2..8.png` + `fallback/walk_left/walk_left_1.png` |
| Idle | 5 | 3 | Loop | `animations/idle/idle_1..5.png` |
| Sleep | 4 | 2.5 | Loop | `animations/sleep/sleep_1..4.png` |
| Jump / Play | 6 | 8 | Once, then Idle | `animations/jump/jump_1..6.png` |
| Sit & Look Up | 4 | 3 | Loop | `animations/sit_look_up/sit_look_up_1..4.png` |

The original source sheet is `assets/images/spritesheet.png` (1536×1024 RGBA). Frame paths, provenance, hashes, bounding boxes, and matting settings are recorded in `assets/images/animations/manifest.json`; the extraction log is `assets/images/animations/extraction_report.json`.

Walk-frame protection and fallback behavior:

- Canonical `walk_1..8.png` and `walk_left_1..8.png` frames are never modified by the extraction scripts. If you place your own canonical frames in `assets/images/`, they take precedence over the fallback frames at load time.
- Walk Right uses auto-extracted fallback frames because no canonical `walk_1..8.png` files existed in the original workspace.
- Walk Left frames 2–8 are canonical files; frame 1 falls back to `fallback/walk_left/walk_left_1.png`.
- Before extraction, the original workspace and images were backed up under `backups/` with manifest and SHA-256 hashes.

Additional previews are in `assets/images/previews/`: `preview_all.png` (contact sheet), one GIF per animation, and `preview.html` (interactive browser preview).

## Requirements for developers

- **Python 3.10+** (tested with Python 3.14 on Linux; CI uses Python 3.12 x64 on Windows).
- **Runtime dependencies** (`requirements.txt`): `PyQt6`, `opencv-python-headless`, `numpy`, `Pillow`.
- **Build and test dependencies** (`requirements-build.txt`): `PyInstaller`, `pytest`, `PyYAML`.
- **Inno Setup 6.6+ or Inno Setup 7 x64** to compile the Windows installer locally (GitHub Actions downloads Inno Setup 7.1.1 with a pinned SHA-256 checksum).

```bash
python -m pip install -r requirements.txt -r requirements-build.txt
```

## Building

### Windows application and installer (local Windows machine)

On a Windows 10/11 x64 machine with 64-bit Python and Inno Setup installed:

```bat
py -3 -m pip install -r requirements.txt -r requirements-build.txt
scripts\build_windows.bat
scripts\build_installer.bat
```

`scripts\build_windows.bat`:

1. extracts animation frames and generates the icon if they are missing,
2. refreshes `packaging\windows\version_info.txt` from `APP_VERSION` in `src\main.py`,
3. builds `dist\GrayDesktopCat\GrayDesktopCat.exe` with PyInstaller as a windowed one-folder application, bundling `assets\`, `config\`, PyQt6, OpenCV, NumPy, and Pillow.

`scripts\build_installer.bat` (via `scripts\build_installer.ps1`) locates `ISCC.exe`, reads the application version, and compiles `packaging\windows\GrayDesktopCat.iss` into:

- `dist\installer\GrayDesktopCat_Setup.exe`

Useful options:

```bat
powershell -ExecutionPolicy Bypass -File scripts\build_installer.ps1 -SkipAppBuild
powershell -ExecutionPolicy Bypass -File scripts\build_installer.ps1 -Version 1.0.0
```

The installer is configured for 64-bit Windows 10/11, per-user installation by default with an all-users option, Start Menu and optional Desktop shortcuts, optional sign-in launch, the application icon, version metadata, clean upgrades, and clean uninstallation.

### Automated Windows build and release (GitHub Actions)

The workflow [`.github/workflows/build-windows-installer.yml`](.github/workflows/build-windows-installer.yml) runs on a real `windows-latest` runner:

1. checks out the repository and sets up Python 3.12 x64;
2. installs `requirements.txt` and `requirements-build.txt`;
3. validates that a version tag (`v1.0.0`) matches `APP_VERSION` in `src/main.py`;
4. runs the full `pytest` suite;
5. builds the executable with PyInstaller and smoke-tests `GrayDesktopCat.exe --check`;
6. installs the checksum-pinned Inno Setup 7.1.1 x64 compiler and builds `GrayDesktopCat_Setup.exe`;
7. silently installs the finished installer, verifies the installed payload and Start Menu shortcut, runs the installed `GrayDesktopCat.exe --check`, and silently uninstalls it to confirm clean removal;
8. writes `SHA256SUMS.txt` and uploads the installer and checksum as the `GrayDesktopCat_Setup` workflow artifact;
9. for `v*` version tags, a separate least-privilege release job verifies the checksum and publishes a GitHub Release containing `GrayDesktopCat_Setup.exe` and `SHA256SUMS.txt`.

Workflow permissions default to read-only; only the release job receives `contents: write`. Checkout credentials are not persisted.

A manual **Actions → Build Windows Installer → Run workflow** run builds and smoke-tests the installer without creating a release.

### Releasing a version

The single source of truth for the version is `APP_VERSION` in `src/main.py`. After bumping it, regenerate and commit the Windows version resource:

```bash
# edit APP_VERSION in src/main.py, e.g. "1.1.0"
python scripts/make_version_info.py
git add src/main.py packaging/windows/version_info.txt README.md
git commit -m "Release 1.1.0"
git tag -a v1.1.0 -m "GrayDesktopCat 1.1.0"
git push origin main v1.1.0
```

Pushing the tag triggers the Windows build and publishes the release. If the tag does not match `v<APP_VERSION>`, the workflow stops before building rather than publishing a mislabelled installer.

## Testing

```bash
python -m pytest -q
```

The test suite runs headless (`QT_QPA_PLATFORM=offscreen`) and covers:

- sprite geometry, matting, manifest hashes, preview files, and canonical-frame precedence;
- non-destructive extraction behavior on temporary copies of the sprite sheet;
- animation player, behavior state machine, movement clamping, and pet controller;
- desktop widget, mouse click/drag, context menu, settings dialog, and preview gallery;
- settings sanitization and frozen-build config paths;
- Windows startup registry logic (simulated `winreg`, never the real registry);
- single-instance IPC (`QLocalServer`/`QLocalSocket`);
- installer artwork, Inno Setup script, Python build scripts, README, and GitHub Actions workflow.

The test suite imports OpenCV, NumPy, Pillow, PyQt6, pytest, and PyYAML from the development environment.

### Regenerating derived assets

```bash
python scripts/extract_sprites.py                    # full non-destructive extraction + backups + previews + report
python scripts/extract_sprites.py --dry-run          # print the extraction plan without writing
python scripts/extract_sprites.py --no-preview       # skip preview files
python scripts/extract_sprites.py --force-generated  # refresh generated files only; canonical walk frames stay untouched
python scripts/preview_animations.py                 # rebuild previews from the current manifest
python scripts/make_icon.py                          # rebuild assets/icons/cat.ico and cat.png
python scripts/make_version_info.py                  # refresh packaging/windows/version_info.txt
python scripts/make_installer_art.py                 # rebuild assets/installer/wizard-*.png
```

## Troubleshooting

**The app starts and reports missing animation assets (source run).**
Run `python scripts/extract_sprites.py` to rebuild the generated frames and manifest from `assets/images/spritesheet.png`, then run `python src/main.py --check`.

**The installed app reports missing assets.**
The installation is incomplete. Reinstall `GrayDesktopCat_Setup.exe`; the installer and CI smoke test verify that `_internal\assets\images\animations\manifest.json` is present.

**Launching the app a second time does nothing visible.**
This is intentional: only one instance runs per desktop session, and a second launch asks the running pet to show itself. Use the tray icon or right-click menu to find a hidden pet. `GrayDesktopCat.exe --quit` asks the running instance to save its position and exit cleanly.

**The cat is not visible after changing monitors or resolution.**
Drag it back from the screen edge, or quit and delete the saved `pet.position` entry from the settings file so it starts at the default bottom-right position.

**Where are my settings?**
Installed Windows build: `%APPDATA%\GrayDesktopCat\settings.json`. Running from source: `config/settings.json`. Delete that file (or the `pet.position` key) to reset.

**The installer is blocked by SmartScreen.**
The installer is unsigned. Verify `GrayDesktopCat_Setup.exe` against `SHA256SUMS.txt` and choose **More info → Run anyway** if you trust the release. For silent installations, add `/LOG=install.log` to the installer arguments to capture a log for diagnosis.

**The sign-in checkbox is missing in Settings.**
Launch-at-sign-in uses the Windows registry and is only available on Windows. On other platforms the option is hidden.

**Linux headless tests fail with a Qt platform error.**
Set `QT_QPA_PLATFORM=offscreen` before running pytest or `--check` (the test suite sets this automatically).

**Which Windows versions are supported?**
The installer targets 64-bit Windows 10 and Windows 11 (`x64compatible`). 32-bit Windows and Windows versions older than 10 are not supported.

## Project layout

```
.github/workflows/build-windows-installer.yml   Windows CI, smoke tests, checksum, artifact and Release publishing
assets/
  icons/                      cat.ico, cat.png (generated multi-size icon)
  installer/                  branded Inno Setup wizard artwork
  images/
    spritesheet.png           original source sheet
    walk_left_2..8.png        canonical Walk Left frames
    fallback/                 auto-extracted fallback frames
    animations/               manifest, extraction report, Idle/Sleep/Jump/Sit frames
    previews/                 contact sheet, GIFs, interactive HTML preview
backups/                      original workspace and pre-extraction backups
config/settings.json          default settings template (clean defaults)
packaging/windows/
  GrayDesktopCat.iss          Inno Setup installer script
  version_info.txt            Windows version resource generated from APP_VERSION
requirements.txt              application dependencies
requirements-build.txt        build and test tooling
scripts/
  build_windows.bat           PyInstaller one-folder build
  build_installer.ps1, .bat   Inno Setup build wrapper
  extract_sprites.py          non-destructive sprite extraction pipeline
  preview_animations.py       preview generation
  make_icon.py, make_version_info.py, make_installer_art.py
src/
  main.py                     application entry point and CLI
  core/                       animation, behavior, movement and pet controller
  ui/                         desktop widget, context menu, settings, preview dialog
  utils/                      assets loader, config, single instance, Windows startup
tests/                        headless pytest suite
```
