# GrayDesktopCat

A gray-and-white cat that lives on your desktop: it wanders left and right, sits, naps, jumps when you click it, sits and looks up, and can be dragged anywhere. Built with **PyQt6**; all remaining animations were automatically extracted from `assets/images/spritesheet.png` with **Python + OpenCV** and background removal.

![Animation preview](assets/images/previews/preview_all.gif)

## Animation assets

The sheet (`assets/images/spritesheet.png`, 1536×1024 RGBA, sha256 `8f08256dcd5da48a56d7e4aff22cf6e68d38a49e11e82333c7ec8d209fac9411`, never modified) contains 35 cat sprites plus 6 label pills. The pills are detected and discarded automatically; every cat is matted onto a shared transparent **240×280 RGBA** canvas, anchored bottom-centre with the foot baseline at `y = 268` (bottom-most cat pixel on row 267).

| Animation | Frames | FPS | Playback | Files (relative to `assets/images/`) | Source |
|---|---:|---:|---|---|---|
| Walk Right | 8 | 10 | loop | `fallback/walk_right/walk_1..8.png` | 8 fallback (auto-extracted) |
| Walk Left | 8 | 10 | loop | `walk_left_2..8.png` + `fallback/walk_left/walk_left_1.png` | 7 auto-extracted + 1 fallback |
| Idle | 5 | 3 | loop | `animations/idle/idle_1..5.png` | auto-extracted |
| Sleep | 4 | 2.5 | loop | `animations/sleep/sleep_1..4.png` | auto-extracted |
| Jump / Play | 6 | 8 | once, then returns to Idle | `animations/jump/jump_1..6.png` | auto-extracted |
| Sit & Look Up | 4 | 3 | loop | `animations/sit_look_up/sit_look_up_1..4.png` | auto-extracted |

The canonical frame list, source hashes, sheet bounding boxes and matting parameters live in `assets/images/animations/manifest.json`; the full run log is `assets/images/animations/extraction_report.json`.

### Status of the original walk frames (important)

When extraction first ran, the workspace held **no existing walk frames** — `walk_1..8.png`, `walk_left_1..8.png` and every source file except `spritesheet.png` were 0-byte placeholders (verified inventory: `backups/20261227-130956_initial_workspace/MANIFEST.json`). Nothing was silently overwritten; the original 20-file workspace is preserved verbatim in that backup.

To keep your walk frames strictly protected while still giving you a fully working pet:

- **Existing canonical frames are never modified.** `walk_1..8.png` and `walk_left_1..8.png` are never overwritten, renamed, deleted or replaced — not even with `--force-generated`. The extractor snapshots them before writing and verifies their SHA-256 hashes afterwards.
- **Walk Right:** because canonical `walk_1..8.png` were absent, auto-extracted substitutes were written to `fallback/walk_right/walk_N.png` — never to the canonical names.
- **Walk Left:** frames 2–8 were extracted to the canonical files `walk_left_2..8.png`; frame 1 was absent, so its substitute is `fallback/walk_left/walk_left_1.png` (canonical `walk_left_1.png` was not created). If a canonical `walk_left_1.png` exists it is always preferred.
- **Live precedence:** the loader checks for canonical files at load time. Drop your own `walk_1..8.png` or `walk_left_1.png` into `assets/images/` at any time — they immediately take precedence over the fallback frames, with no config change or re-extraction.
- **Backups:** before writing anything, the extractor copies the current `assets/images` and `assets/icons` trees to `backups/<timestamp>_pre_extract/` with a `BACKUP_MANIFEST.json` of sizes and hashes. The extraction run for this delivery is in `backups/20261227-133250_pre_extract/`.

### Previews

Generated in `assets/images/previews/`:

- `preview_all.png` — 1680×1684 labelled contact sheet of every frame, with fps, loop mode and origin badges.
- `preview_all.gif` — all six animations playing together in one animated grid (4.8 s loop).
- `<animation>.gif` — one looping GIF per animation (`walk_right`, `walk_left`, `idle`, `sleep`, `jump`, `sit_look_up`).
- `preview.html` — dependency-free interactive preview (pause/resume/restart) that resolves frames through the same rules as the app.

Inside the app: right-click the cat → **Preview Animations…**, or run `python src/main.py --preview`.

## Setup

Requires Python 3.10+ (developed and tested on Python 3.14).

```bash
python -m pip install -r requirements.txt
```

Dependencies: `PyQt6`, `opencv-python-headless`, `numpy`, `Pillow`. Test/build tooling lives in `requirements-build.txt` (`pytest`, PyInstaller, PyYAML):

```bash
python -m pip install -r requirements.txt -r requirements-build.txt
```

## Running the desktop pet

```bash
python src/main.py            # or: python -m src.main
```

Other entry points:

```bash
python src/main.py --check    # validate all assets/manifest and print a summary (no display needed)
python src/main.py --preview  # open only the animation preview gallery
python src/main.py --quit     # ask the running instance to save its position and exit (installer helper)
python src/main.py --version
```

Only one instance runs per desktop session: launching a second copy forwards a "show" request to the running pet and exits. `--quit` uses the same local channel to shut the pet down gracefully; the Windows installer/uninstaller calls it before replacing or removing files.

Controls:

- **Left-click** the cat — plays Jump / Play, then returns to normal behavior.
- **Drag** the cat — picks it up (calm idle pose) and moves it; its position is clamped to the available desktop area and saved on release.
- **Right-click** — context menu: *Take a Nap* / *Wake Up*, *Play (Jump)*, *Sit & Look Up*, *Walk Left*, *Walk Right*, *Preview Animations…*, *Settings…*, *Quit*.
- **Tray icon** (when a system tray is available; toggle with `ui.show_tray_icon`) — click to show/hide, menu for Show/Hide, Preview, Settings and Quit.

Autonomous behavior (`src/core/behavior.py`): an Idle cat either keeps idling, starts walking in a random direction (bouncing off screen edges while flipping its walk animation), sits and looks up, or — after `sleep_after_seconds` of inactivity — curls up to Sleep. A sleeping cat wakes naturally or via the menu. Clicking/dragging/using the menu resets the inactivity timer. Jump / Play plays once at 8 fps and hands control back to Idle.

Settings are edited in **Settings…** (size 0.5–2.0×, animation speed 0.25–3.0×, walk speed 10–240 px/s, nap timeout 10–600 s, auto-wander, always-on-top). On Windows an additional **Start GrayDesktopCat when Windows starts** checkbox toggles the per-user `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\GrayDesktopCat` entry (it is not stored in `settings.json`). Settings apply live and are saved atomically to `config/settings.json` when running from source (frozen builds use `%APPDATA%\GrayDesktopCat\settings.json` on Windows and `~/.config/GrayDesktopCat/settings.json` on Linux):

```json
{
  "schema_version": 1,
  "pet": { "scale": 1.0, "always_on_top": true, "position": null },
  "behavior": { "auto_wander": true, "walk_speed": 60, "sleep_after_seconds": 45, "fps_scale": 1.0 },
  "ui": { "show_tray_icon": true }
}
```

`pet.position` is `null` until the cat is first dragged; then it stores `{"x": horizontal-centre px, "y": foot-baseline px}`. Hand-edited values are sanitised and clamped on load.

## Re-running extraction and previews

```bash
python scripts/extract_sprites.py                 # full non-destructive run + backups + previews + report
python scripts/extract_sprites.py --dry-run       # analyse and print the plan, write nothing
python scripts/extract_sprites.py --no-preview    # skip preview files
python scripts/extract_sprites.py --force-generated  # refresh only generated files (animations/, fallback/); canonical walk frames stay untouchable
python scripts/preview_animations.py              # rebuild previews from the current manifest/library
python scripts/make_icon.py                       # rebuild assets/icons/cat.ico + cat.png from idle_1.png
python scripts/make_version_info.py               # refresh packaging/windows/version_info.txt from APP_VERSION
python scripts/make_installer_art.py              # rebuild assets/installer/wizard-*.png (needs numpy + Pillow)
```

How the extraction works (`scripts/extract_sprites.py`):

1. **Backup first** — existing `assets/images` + `assets/icons` are copied to `backups/<timestamp>_pre_extract/`.
2. **Background removal / matting** — the sheet's per-cat alpha matte is cleaned: alpha values below 8 (wide haze) are zeroed, components are detected at threshold 16 after a 3×3 ellipse closing, tiny noise (< 300 px) is dropped, and label pills are recognised by aspect ratio ≥ 2.3 and height ≤ 60 px. Each cat uses only its own component's alpha (dilated 1 px inside the gated haze), and RGB under fully transparent pixels is cleared so resampling cannot bleed colour.
3. **Layout grouping** — the 35 detected cats are grouped by centroid rows and left/right splits into the six animations; the exact expected counts (8/8/5/4/6/4) are validated and extraction aborts with a clear message on any mismatch.
4. **Alignment** — each cat is centred horizontally on the 240×280 canvas with its bottom edge on row 267 (`baseline_y = 268`), transparent everywhere else.
5. **Non-destructive writes** — existing canonical walk frames are recorded and left alone; only missing frames are written (to canonical `walk_left_2..8.png` or to `fallback/...` as described above); existing generated files that differ are kept and reported as conflicts unless `--force-generated` is passed.
6. **Manifest, previews, report** — `animations/manifest.json`, the preview suite (built via the real app loader so it reflects exactly what the pet shows) and `animations/extraction_report.json`.

## Windows 10/11 app and installer

The Windows release is `GrayDesktopCat_Setup.exe`, a native 64-bit installer for Windows 10/11 built from the PyQt6 application. It is produced on a Windows machine or by GitHub Actions (`windows-latest`); it is not cross-compiled on Linux.

### What the installed application provides

- **Standalone app** — a PyInstaller one-folder build (`GrayDesktopCat.exe` + `_internal\`) containing PyQt6, the animation frames, icons and default config. OpenCV and NumPy are excluded because only the source extraction/validation scripts need them; the frozen app renders through Qt and `--check` still validates the manifest, hashes and frame metadata.
- **Install location** — per-user by default (`%LOCALAPPDATA%\Programs\GrayDesktopCat`, no administrator prompt). The welcome dialog (or `/ALLUSERS`) lets you install for all users into Program Files instead.
- **Shortcuts** — a Start Menu group with **GrayDesktopCat** and **Uninstall GrayDesktopCat**, plus an optional Desktop shortcut (checked by default).
- **Launch at sign-in** — an optional task (checked by default) writes the per-user `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\GrayDesktopCat` value. The same setting can be changed later in **Settings… → Start GrayDesktopCat when Windows starts**.
- **Launch after setup** — optional checkbox on the finish page.
- **Single instance** — starting the app again brings the existing cat to the front instead of spawning a second one.
- **Clean upgrades and uninstall** — before replacing files or uninstalling, Setup runs `GrayDesktopCat.exe --quit` so the running pet saves its position and exits (also on silent installs and before the Restart Manager check). Upgrades remove the previous `_internal` payload first. The uninstaller removes installed files, shortcuts, the autostart value (whether set by Setup or by the app) and `%APPDATA%\GrayDesktopCat`.
- **Branding** — Setup icon from `assets/icons/cat.ico`, Windows version resource generated from `APP_VERSION` (`scripts/make_version_info.py`), and DPI-aware branded wizard artwork in `assets/installer/`.

Silent install example (skips the desktop and autostart tasks):

```bat
GrayDesktopCat_Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /MERGETASKS="!desktopicon,!autostart"
```

### Releasing from Kali with GitHub Actions

The workflow `.github/workflows/build-windows-installer.yml` runs on a real `windows-latest` runner:

1. checks out the repository and installs 64-bit Python 3.12 plus `requirements.txt` and `requirements-build.txt`;
2. reads `APP_VERSION` from `src/main.py` and, for tags, requires the tag to be exactly `v<APP_VERSION>`;
3. runs the full `pytest` suite;
4. runs `scripts\build_windows.bat` (version resource + PyInstaller one-folder build);
5. smoke-tests `dist\GrayDesktopCat\GrayDesktopCat.exe --check` and checks its exit code;
6. downloads the pinned Inno Setup 7.1.1 x64 compiler, verifies its SHA-256, installs it silently and runs `scripts\build_installer.ps1 -SkipAppBuild -Version <APP_VERSION>`;
7. writes `GrayDesktopCat_Setup.exe.sha256` and uploads both files as the `GrayDesktopCat_Setup` workflow artifact (30 days);
8. on a `v*` tag, creates/updates the GitHub Release via `softprops/action-gh-release@v2` and attaches `GrayDesktopCat_Setup.exe` and `GrayDesktopCat_Setup.exe.sha256`.

A manual **Actions → Build Windows Installer → Run workflow** builds the same installer and uploads the artifact without creating a release (the workflow must already be on the default branch).

The version has one source of truth: `APP_VERSION` in `src/main.py`. After changing it, refresh the committed Windows resource and commit it together with the bump:

```bash
# edit APP_VERSION in src/main.py, e.g. "1.1.0"
python scripts/make_version_info.py
git add src/main.py packaging/windows/version_info.txt
git commit -m "Release 1.1.0"
git tag -a v1.1.0 -m "GrayDesktopCat 1.1.0"
git push origin main v1.1.0
```

If the tag and `APP_VERSION` disagree, the workflow stops in the "Determine application version" step with an explanatory error rather than publishing a mislabelled installer.

#### First-time publishing commands

Run these in the project root on Kali (GitHub CLI `gh` is convenient but optional):

```bash
git init -b main
git add .
git commit -m "GrayDesktopCat 1.0.0 with Windows installer pipeline"

# One-time: authenticate and create an empty repository, then push main.
gh auth login
gh repo create GrayDesktopCat --public --source=. --remote=origin --push
# Without gh: create the repository on github.com (no README/.gitignore), then:
# git remote add origin https://github.com/<you>/GrayDesktopCat.git
# git push -u origin main

# Tagging starts the Windows build and the GitHub Release.
git tag -a v1.0.0 -m "GrayDesktopCat 1.0.0"
git push origin v1.0.0

# Monitor it and view the published assets.
gh run list --workflow=build-windows-installer.yml --limit 5
gh run watch
gh release view v1.0.0
```

The installer is then downloadable from the Releases page or directly from
`https://github.com/<you>/GrayDesktopCat/releases/download/v1.0.0/GrayDesktopCat_Setup.exe` (checksum next to it as `GrayDesktopCat_Setup.exe.sha256`; verify in PowerShell with `Get-FileHash .\GrayDesktopCat_Setup.exe -Algorithm SHA256`). Without `gh`, push the tag with any Git client and follow the **Actions** tab. If the release step fails with a permissions error, open **Settings → Actions → General → Workflow permissions** and allow read/write permissions for the `GITHUB_TOKEN`.

### Building locally on Windows (optional)

On a Windows 10/11 x64 machine with 64-bit Python 3.10+ and [Inno Setup 6.6+ or 7](https://jrsoftware.org/isdl.php) installed:

```bat
py -3 -m pip install -r requirements.txt -r requirements-build.txt
scripts\build_installer.bat
```

This produces:

- `dist\GrayDesktopCat\GrayDesktopCat.exe` — standalone app folder (built by `scripts\build_windows.bat`, which first regenerates `packaging\windows\version_info.txt` and then runs PyInstaller with `--windowed --noupx --icon assets\icons\cat.ico --version-file packaging\windows\version_info.txt --paths . --add-data "assets;assets" --add-data "config;config" --exclude-module tkinter --exclude-module cv2 --exclude-module numpy`; `--noupx` avoids UPX-packed Qt DLLs that trigger antivirus false positives);
- `dist\installer\GrayDesktopCat_Setup.exe` — Inno Setup installer compiled from `packaging\windows\GrayDesktopCat.iss` by `scripts\build_installer.ps1` (via `scripts\build_installer.bat`). The PowerShell script reads `APP_VERSION` unless `-Version` is passed and looks for `ISCC.exe` on `PATH`, in `INNO_SETUP_HOME`, or in the standard `Inno Setup 7` / `Inno Setup 6` folders.

Useful individual steps:

```bat
scripts\build_windows.bat
powershell -ExecutionPolicy Bypass -File scripts\build_installer.ps1 -SkipAppBuild
```

A frozen build reads bundled assets from `_internal\` and stores user settings in `%APPDATA%\GrayDesktopCat\settings.json`.

## Tests

```bash
python -m pytest -q
```

The suite runs headless (Qt `offscreen` platform) and covers: asset geometry/matting invariants, manifest and preview integrity, canonical-frame precedence over fallback, extractor protection/backup/conflict/dry-run/no-fallback behavior on temporary copies of the sheet, the animation player, behavior state machine, movement math, config sanitisation, UI/widget smoke tests (pet controller, pet window, context menu, settings dialog, preview gallery), Windows startup-registry logic (simulated `winreg`, never touching the real registry), single-instance IPC, installer artwork, the Inno Setup script, the PyInstaller/installer scripts and the GitHub Actions workflow.

## Project layout

```
assets/
  icons/cat.ico, cat.png           generated multi-size icon (from idle_1.png)
  installer/wizard-{side,small}-{100,150,200}.png   branded Inno Setup wizard artwork
  images/
    spritesheet.png                original source sheet (untouched)
    walk_left_2..8.png             extracted remaining Walk Left frames (canonical)
    fallback/walk_right/walk_1..8.png
    fallback/walk_left/walk_left_1.png
    animations/<name>/<name>_N.png Idle, Sleep, Jump / Play, Sit & Look Up
    animations/manifest.json       frame index, provenance, hashes, fps/loop
    animations/extraction_report.json
    previews/                      contact sheet, animated GIFs, interactive HTML
.github/workflows/build-windows-installer.yml   CI: test, build EXE + installer, publish Release on v* tags
backups/
  20261227-130956_initial_workspace/   verbatim original workspace + MANIFEST.json
  20261227-133250_pre_extract/         automatic backup taken before the first write
config/settings.json               defaults (position saved after dragging)
packaging/windows/
  GrayDesktopCat.iss               Inno Setup installer script (shortcuts, autostart, clean uninstall)
  version_info.txt                 PyInstaller Windows version resource (generated from APP_VERSION)
scripts/
  extract_sprites.py               OpenCV extraction pipeline (non-destructive)
  preview_animations.py            contact sheet, GIFs, HTML preview
  make_icon.py                     builds assets/icons/cat.ico + cat.png
  make_version_info.py             regenerates packaging/windows/version_info.txt from APP_VERSION
  make_installer_art.py            regenerates assets/installer/wizard-*.png
  build_windows.bat                PyInstaller one-folder build script
  build_installer.ps1, .bat        Inno Setup build wrapper (reads APP_VERSION, finds ISCC.exe)
src/
  main.py                          launcher: pet window, tray, --check, --preview, --quit, single instance
  core/animation.py                frame player (fps, loop, one-shot finish)
  core/behavior.py                 autonomous state machine (idle/walk/sleep/jump/sit)
  core/movement.py                 clamping and horizontal stepping
  core/pet.py                      Pet controller (signals, actions, simulation tick)
  ui/desktop_widget.py             frameless translucent pet window, dragging, context menu
  ui/context_menu.py               state-aware menu builder
  ui/settings.py                   settings dialog (incl. Windows startup checkbox)
  ui/preview_dialog.py             in-app animated preview gallery
  utils/assets_loader.py           manifest loader, fallback precedence, validation
  utils/config.py                  JSON settings, defaults, sanitising
  utils/startup.py                 Windows HKCU Run registry integration (no-op elsewhere)
  utils/single_instance.py         QLocalServer/QLocalSocket single-instance guard + IPC
requirements.txt                   runtime dependencies
requirements-build.txt             build/test dependencies (PyInstaller, pytest, PyYAML)
tests/                             pytest suite (incl. test_packaging.py, test_startup.py, test_single_instance.py)
```
