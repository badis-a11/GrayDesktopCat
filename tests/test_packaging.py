"""Tests for the Windows packaging, installer and release pipeline.

These run on Linux (development) and on the windows-latest CI runner without
requiring PyInstaller, Inno Setup or Windows to be present on the test machine.
They validate generated artifacts, the Inno Setup script, the GitHub Actions
workflow and the Windows-only code paths via monkeypatching.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
ISS_PATH = ROOT / "packaging" / "windows" / "GrayDesktopCat.iss"
WORKFLOW_PATH = ROOT / ".github" / "workflows" / "build-windows-installer.yml"


# =========================================================================== version resource
class _Record:
    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs


def _eval_version_info(text: str):
    names = [
        "VSVersionInfo",
        "FixedFileInfo",
        "StringFileInfo",
        "StringTable",
        "StringStruct",
        "VarFileInfo",
        "VarStruct",
    ]
    scope = {name: type(name, (_Record,), {}) for name in names}
    body = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    return eval(compile(body, "version_info.txt", "eval"), {"__builtins__": {}}, scope)


def test_version_info_matches_app_version_and_parses():
    from scripts.make_version_info import build_version_info, numeric_version
    from src.main import APP_VERSION

    assert numeric_version("1.2.3") == (1, 2, 3, 0)
    assert numeric_version("2.0.1.4") == (2, 0, 1, 4)
    with pytest.raises(ValueError):
        numeric_version("not-a-version")
    with pytest.raises(ValueError):
        numeric_version("1.70000.0")

    path = ROOT / "packaging" / "windows" / "version_info.txt"
    text = path.read_text(encoding="utf-8")
    assert text == build_version_info(APP_VERSION)

    tree = _eval_version_info(text)
    ffi = tree.kwargs["ffi"]
    expected_tuple = numeric_version(APP_VERSION)
    assert ffi.kwargs["filevers"] == expected_tuple
    assert ffi.kwargs["prodvers"] == expected_tuple
    assert ffi.kwargs["fileType"] == 0x1
    assert ffi.kwargs["OS"] == 0x40004

    string_table = tree.kwargs["kids"][0].args[0][0]
    assert string_table.args[0] == "040904B0"
    strings = {entry.args[0]: entry.args[1] for entry in string_table.args[1]}
    assert strings["ProductName"] == "GrayDesktopCat"
    assert strings["OriginalFilename"] == "GrayDesktopCat.exe"
    assert strings["FileVersion"] == APP_VERSION
    assert strings["ProductVersion"] == APP_VERSION
    assert strings["CompanyName"] == "GrayDesktopCat"

    var_info = tree.kwargs["kids"][1]
    assert var_info.args[0][0].args == ("Translation", [1033, 1200])

    # The checked-in file must already be up to date (scripts/build_windows.bat
    # regenerates it too, but CI and tests should catch a stale version early).
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "make_version_info.py"), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout


def test_app_version_is_semver_like():
    from src.main import APP_VERSION

    assert re.fullmatch(r"\d+\.\d+\.\d+(?:\.\d+)?", APP_VERSION)


# =========================================================================== installer artwork
SIDE_IMAGES = {
    "wizard-side-100.png": (202, 386),
    "wizard-side-150.png": (336, 643),
    "wizard-side-200.png": (430, 824),
}
SMALL_IMAGES = {
    "wizard-small-100.png": (58, 58),
    "wizard-small-150.png": (97, 97),
    "wizard-small-200.png": (124, 124),
}


def test_installer_artwork_is_complete_and_branded():
    art_dir = ROOT / "assets" / "installer"
    for name, size in SIDE_IMAGES.items():
        path = art_dir / name
        assert path.is_file() and path.stat().st_size > 5_000, name
        with Image.open(path) as image:
            assert image.format == "PNG"
            assert image.size == size
            assert image.mode == "RGB"
            # Dark navy artwork, not a blank placeholder.
            top_left = image.getpixel((2, 2))
            assert sum(top_left) < 200 and top_left[2] >= top_left[0]
            colors = image.resize((32, 32)).getcolors(maxcolors=4096)
            assert colors is not None and len(colors) > 50
    for name, size in SMALL_IMAGES.items():
        path = art_dir / name
        assert path.is_file() and path.stat().st_size > 1_000, name
        with Image.open(path) as image:
            assert image.format == "PNG"
            assert image.size == size
            assert image.mode == "RGBA"
            # Rounded corners are transparent, the tile/cat interior is opaque.
            width, height = image.size
            assert image.getpixel((0, 0))[3] == 0
            assert image.getpixel((width - 1, 0))[3] == 0
            assert image.getpixel((0, height - 1))[3] == 0
            assert image.getpixel((width - 1, height - 1))[3] == 0
            assert image.getpixel((width // 2, height // 2))[3] == 255


def test_make_installer_art_script_reproduces_committed_art(tmp_path):
    from PIL import ImageChops, ImageStat

    from scripts.make_installer_art import make_art

    written = make_art(ROOT / "assets" / "icons" / "cat.png", tmp_path)
    assert len(written) == 6
    for path in written:
        original = ROOT / "assets" / "installer" / path.name
        assert original.is_file()
        with Image.open(path) as made, Image.open(original) as committed:
            assert made.size == committed.size
            assert made.mode == committed.mode
            # Pillow/FreeType versions on the build runner can differ slightly
            # from the machine that generated the committed art, so allow tiny
            # antialiasing differences while still detecting stale artwork.
            diff = ImageChops.difference(made.convert("RGBA"), committed.convert("RGBA"))
            mean_diff = sum(ImageStat.Stat(diff).mean) / 4.0
            assert mean_diff < 2.0, f"{path.name} differs from committed art (mean {mean_diff:.3f})"
            histogram = diff.convert("L").histogram()
            total = sum(histogram)
            strongly_different = sum(histogram[32:]) / total
            assert strongly_different < 0.02, f"{path.name} has {strongly_different:.1%} changed pixels"


# =========================================================================== Inno Setup script
def test_inno_setup_script_contains_required_installer_features():
    text = ISS_PATH.read_text(encoding="utf-8")

    # Installer name and Windows 10+ 64-bit targeting.
    assert "OutputBaseFilename=GrayDesktopCat_Setup" in text
    assert "AppId={{72BCED2F-E045-44CA-BD3B-F79CBA501FB3}" in text
    assert "MinVersion=10.0" in text
    assert "ArchitecturesAllowed=x64compatible" in text
    assert "ArchitecturesInstallIn64BitMode=x64compatible" in text
    assert "DefaultDirName={autopf}\\GrayDesktopCat" in text
    assert "PrivilegesRequired=lowest" in text
    assert "PrivilegesRequiredOverridesAllowed=dialog commandline" in text

    # Application icon for setup, uninstall entry and shortcuts.
    assert "SetupIconFile={#ProjectRoot}\\assets\\icons\\cat.ico" in text
    assert "UninstallDisplayIcon={app}\\{#AppExeName}" in text
    assert "UninstallDisplayName={#AppName}" in text

    # Payload from the PyInstaller one-folder build.
    assert 'Source: "{#ProjectRoot}\\dist\\GrayDesktopCat\\*"; DestDir: "{app}"' in text

    # Start Menu shortcut (always), Uninstall shortcut, optional Desktop shortcut.
    assert 'Name: "{group}\\{#AppName}"; Filename: "{app}\\{#AppExeName}"' in text
    assert 'Name: "{group}\\Uninstall {#AppName}"; Filename: "{uninstallexe}"' in text
    assert 'Name: "{autodesktop}\\{#AppName}"; Filename: "{app}\\{#AppExeName}"' in text
    assert "; Tasks: desktopicon" in text

    # Tasks: desktop shortcut and launch at Windows sign-in.
    tasks_section = text.split("[Tasks]", 1)[1].split("[", 1)[0]
    assert 'Name: "desktopicon"' in tasks_section
    assert 'Name: "autostart"' in tasks_section
    assert "sign in" in tasks_section.lower()
    # Both default to checked (no "unchecked" flag) and remember choices across upgrades.
    assert "unchecked" not in tasks_section

    # Autostart registry entry shared with src/utils/startup.py.
    registry_section = text.split("[Registry]", 1)[1].split("[", 1)[0]
    assert 'Root: HKCU' in registry_section
    assert 'Subkey: "{#RunSubKey}"' in registry_section
    assert 'ValueName: "{#RunValueName}"' in registry_section
    assert 'ValueData: """{app}\\{#AppExeName}"""' in registry_section
    assert 'Tasks: autostart' in registry_section
    assert 'Flags: uninsdeletevalue' in registry_section
    assert '#define RunSubKey "Software\\Microsoft\\Windows\\CurrentVersion\\Run"' in text
    assert '#define RunValueName "GrayDesktopCat"' in text

    # Offer to launch the app after installation.
    run_section = text.split("[Run]", 1)[1].split("[", 1)[0]
    assert 'Filename: "{app}\\{#AppExeName}"' in run_section
    assert "postinstall" in run_section and "skipifsilent" in run_section

    # Upgrade hygiene: replace the old PyInstaller payload.
    install_delete = text.split("[InstallDelete]", 1)[1].split("[", 1)[0]
    assert 'Type: filesandordirs; Name: "{app}\\_internal"' in install_delete
    assert 'Type: files; Name: "{app}\\{#AppExeName}"' in install_delete

    # Clean uninstall: files, settings folder, runtime autostart cleanup.
    uninstall_delete = text.split("[UninstallDelete]", 1)[1].split("[", 1)[0]
    assert 'Type: filesandordirs; Name: "{app}\\_internal"' in uninstall_delete
    assert 'Type: files; Name: "{app}\\{#AppExeName}"' in uninstall_delete
    assert 'Type: filesandordirs; Name: "{userappdata}\\GrayDesktopCat"' in uninstall_delete

    code_section = text.split("[Code]", 1)[1]
    assert "procedure StopRunningApp();" in code_section
    assert "function PrepareToInstall(var NeedsRestart: Boolean): String;" in code_section
    assert "CurStepChanged" in code_section and "ssInstall" in code_section
    assert "CurUninstallStepChanged" in code_section and "usUninstall" in code_section
    assert "'--quit'" in code_section
    assert "ewWaitUntilTerminated" in code_section
    assert "ewWaitUntilTerminate," not in code_section
    assert "RegDeleteValue(HKCU, '{#RunSubKey}', '{#RunValueName}')" in code_section


def test_inno_setup_wizard_images_exist():
    text = ISS_PATH.read_text(encoding="utf-8")
    script_dir = ISS_PATH.parent
    for directive, expected in (
        ("WizardImageFile", SIDE_IMAGES),
        ("WizardSmallImageFile", SMALL_IMAGES),
    ):
        line = next(line for line in text.splitlines() if line.startswith(directive + "="))
        entries = line.split("=", 1)[1].split(",")
        names = []
        for entry in entries:
            raw = entry.strip().replace("{#ProjectRoot}", "../..").replace("\\", "/")
            resolved = (script_dir / raw).resolve()
            assert resolved.is_file(), f"{directive} references missing file: {resolved}"
            names.append(resolved.name)
        assert names == list(expected)


def test_installer_uses_icon_and_artistry_files():
    # All referenced static installer inputs exist in the repository.
    assert (ROOT / "assets" / "icons" / "cat.ico").is_file()
    assert (ROOT / "assets" / "icons" / "cat.png").is_file()
    assert (ROOT / "packaging" / "windows" / "version_info.txt").is_file()
    script_refs = [
        ROOT / "assets" / "installer" / name for name in (*SIDE_IMAGES, *SMALL_IMAGES)
    ]
    assert all(path.is_file() for path in script_refs)


# =========================================================================== build scripts
def test_build_windows_bat_uses_pyinstaller_flags():
    bat = (ROOT / "scripts" / "build_windows.bat").read_text(encoding="utf-8")
    assert "PyInstaller" in bat
    assert '--add-data "assets;assets"' in bat
    assert '--add-data "config;config"' in bat
    assert "--windowed" in bat
    assert "--noupx" in bat
    assert '--name "GrayDesktopCat"' in bat
    assert '--icon "assets\\icons\\cat.ico"' in bat
    assert '--version-file "packaging\\windows\\version_info.txt"' in bat
    assert '--paths "."' in bat
    # All third-party runtime dependencies are bundled, not excluded.
    assert "--collect-all cv2" in bat
    assert "--collect-all PIL" in bat
    assert "--exclude-module cv2" not in bat
    assert "--exclude-module numpy" not in bat
    assert "make_version_info.py" in bat
    assert "scripts\\extract_sprites.py" in bat
    assert "dist\\GrayDesktopCat\\GrayDesktopCat.exe" in bat


def test_build_installer_scripts_reference_inno_setup():
    ps1 = (ROOT / "scripts" / "build_installer.ps1").read_text(encoding="utf-8")
    bat = (ROOT / "scripts" / "build_installer.bat").read_text(encoding="utf-8")
    assert "GrayDesktopCat.iss" in ps1
    assert "ISCC.exe" in ps1
    assert '"/DAppVersion=$Version"' in ps1
    assert "GrayDesktopCat_Setup.exe" in ps1
    assert "build_windows.bat" in ps1
    assert "-SkipAppBuild" in ps1
    assert "build_installer.ps1" in bat
    build_reqs = (ROOT / "requirements-build.txt").read_text(encoding="utf-8")
    assert "pyinstaller" in build_reqs.lower()
    assert "pytest" in build_reqs.lower()


def test_single_instance_cli_flag_is_available():
    from src.main import build_parser

    args = build_parser().parse_args(["--quit"])
    assert args.quit is True
    args = build_parser().parse_args([])
    assert args.quit is False and args.preview is False and args.check is False


def test_quit_cli_is_a_quiet_noop_when_nothing_is_running():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "src" / "main.py"), "--quit"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout == ""


# =========================================================================== GitHub Actions workflow
def test_github_actions_workflow_builds_and_publishes_on_tag():
    yaml = pytest.importorskip("yaml")
    text = WORKFLOW_PATH.read_text(encoding="utf-8")
    doc = yaml.load(text, Loader=yaml.BaseLoader)  # BaseLoader keeps "on" as a string

    assert "push" in doc["on"] and doc["on"]["push"]["tags"] == ["v*"]
    assert "workflow_dispatch" in doc["on"]

    # Least privilege: read by default, write only for the isolated release job.
    assert doc["permissions"]["contents"] == "read"

    job = doc["jobs"]["build-windows"]
    assert job["runs-on"] == "windows-latest"
    assert "permissions" not in job or job["permissions"]["contents"] == "read"

    steps = job["steps"]
    uses = [step.get("uses", "") for step in steps]
    runs = "\n".join(step.get("run", "") for step in steps)
    names = [step.get("name", "") for step in steps]

    # Real Windows runner with 64-bit Python and the full dependency set.
    checkout = next(step for step in steps if step.get("uses", "").startswith("actions/checkout@"))
    assert checkout.get("with", {}).get("persist-credentials") == "false"
    assert any(u.startswith("actions/setup-python@") for u in uses)
    setup = next(step for step in steps if step.get("uses", "").startswith("actions/setup-python@"))
    assert setup["with"]["architecture"] == "x64"
    assert setup["with"]["python-version"] == "3.12"
    assert "requirements.txt" in runs and "requirements-build.txt" in runs
    assert "pip install" in runs

    # Version guard, tests, real PyInstaller build, frozen smoke test.
    assert "APP_VERSION" in runs and "GITHUB_REF_NAME" in runs
    assert "pytest" in runs
    assert r"scripts\build_windows.bat" in runs
    assert "Start-Process" in runs and "--check" in runs

    # Inno Setup installed on the runner (checksum-pinned) and used to compile the installer.
    assert "innosetup-7.1.1-x64.exe" in runs and "ISCC.exe" in runs
    assert "8a5a6711c3766a6e5fb74f280ba0e3551e719ce94538d901fdbd1f8f9920b3f0" in runs
    assert "build_installer.ps1" in runs and "-SkipAppBuild" in runs
    assert "GrayDesktopCat_Setup.exe" in runs

    # The compiled installer is silently installed, --check is run, then uninstalled cleanly.
    assert "/VERYSILENT" in runs and "Start Menu shortcut" in runs
    assert "Uninstall left" in runs and "clean uninstall passed" in runs

    # Installer + standard SHA256SUMS.txt uploaded as workflow artifact.
    upload = next(step for step in steps if step.get("uses", "").startswith("actions/upload-artifact@"))
    assert upload["with"]["if-no-files-found"] == "error"
    assert "dist/installer/GrayDesktopCat_Setup.exe" in upload["with"]["path"]
    assert "dist/installer/SHA256SUMS.txt" in upload["with"]["path"]
    assert "GrayDesktopCat_Setup.exe.sha256" not in upload["with"]["path"]
    assert "Get-FileHash" in runs and "SHA256SUMS.txt" in runs

    # No step is allowed to write repository contents outside the release job.
    assert not any(step.get("uses", "").startswith("softprops/action-gh-release@") for step in steps)

    # Isolated GitHub Release job, gated to version tags, attaching the installer and SHA256SUMS.txt.
    release_job = doc["jobs"]["publish-release"]
    assert release_job["needs"] == "build-windows"
    assert release_job["runs-on"] == "ubuntu-latest"
    assert release_job["permissions"]["contents"] == "write"
    assert "github.ref_type == 'tag'" in release_job["if"]
    assert "startsWith(github.ref_name, 'v')" in release_job["if"]
    release_steps = release_job["steps"]
    assert all(step.get("name") for step in release_steps)
    assert any(step.get("uses", "").startswith("actions/download-artifact@") for step in release_steps)
    release_runs = "\n".join(step.get("run", "") for step in release_steps)
    assert "sha256sum -c SHA256SUMS.txt" in release_runs
    release = next(step for step in release_steps if step.get("uses", "").startswith("softprops/action-gh-release@"))
    assert "generate_release_notes" in release["with"]
    assert "fail_on_unmatched_files" in release["with"]
    assert "release-assets/GrayDesktopCat_Setup.exe" in release["with"]["files"]
    assert "release-assets/SHA256SUMS.txt" in release["with"]["files"]

    # Every step has a readable name; both jobs have bounded runtimes.
    assert all(names)
    assert int(job["timeout-minutes"]) > 0
    assert int(release_job["timeout-minutes"]) > 0


def test_readme_has_professional_download_build_and_usage_sections():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for heading in ("## Download", "## Installation", "## Features", "## Usage", "## Building", "## Troubleshooting"):
        assert heading in readme, heading
    assert "https://github.com/badis-a11/GrayDesktopCat/releases" in readme
    assert "GrayDesktopCat_Setup.exe" in readme and "SHA256SUMS.txt" in readme
    assert "assets/images/previews/preview_all.gif" in readme
    # No LICENSE file exists, so the README must not claim a license.
    if not (ROOT / "LICENSE").exists():
        assert "## License" not in readme and "MIT License" not in readme


# =========================================================================== frozen configuration paths
def test_frozen_build_reads_bundled_assets_and_writes_appdata_settings(tmp_path, monkeypatch):
    from src.utils import config as config_module

    bundle = tmp_path / "bundle"
    appdata = tmp_path / "Roaming"
    monkeypatch.setattr(config_module.sys, "frozen", True, raising=False)
    monkeypatch.setattr(config_module.sys, "_MEIPASS", str(bundle), raising=False)
    monkeypatch.setattr(config_module.sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(appdata))

    assert config_module.is_frozen() is True
    assert config_module.project_root() == bundle
    assert config_module.bundled_settings_path() == bundle / "config" / "settings.json"
    assert config_module.user_settings_path() == appdata / "GrayDesktopCat" / "settings.json"


def test_frozen_build_uses_xdg_config_home_on_linux(tmp_path, monkeypatch):
    from src.utils import config as config_module

    bundle = tmp_path / "bundle"
    xdg = tmp_path / "xdg-config"
    monkeypatch.setattr(config_module.sys, "frozen", True, raising=False)
    monkeypatch.setattr(config_module.sys, "_MEIPASS", str(bundle), raising=False)
    monkeypatch.setattr(config_module.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))

    assert config_module.user_settings_path() == xdg / "GrayDesktopCat" / "settings.json"


def test_shipped_settings_stay_clean_for_packaging():
    from src.utils.config import DEFAULT_SETTINGS

    shipped = json.loads((ROOT / "config" / "settings.json").read_text(encoding="utf-8"))
    assert shipped == DEFAULT_SETTINGS
    assert shipped["pet"]["position"] is None
