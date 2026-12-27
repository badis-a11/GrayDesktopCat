"""Delivered asset integrity, manifest, loader, preview and CLI checks."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

from src.utils.assets_loader import (
    ANIMATION_ORDER,
    DEFAULT_FPS,
    DEFAULT_FRAME_COUNTS,
    DEFAULT_LOOP,
    DISPLAY_NAMES,
    AssetError,
    load_library,
)
from src.utils.config import DEFAULT_SETTINGS

ROOT = Path(__file__).resolve().parents[1]
IMAGES = ROOT / "assets" / "images"
SHEET_SHA256 = "8f08256dcd5da48a56d7e4aff22cf6e68d38a49e11e82333c7ec8d209fac9411"
CANVAS = {"width": 240, "height": 280, "anchor": "bottom-center", "baseline_y": 268}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _copy_delivered_images(tmp_path: Path) -> Path:
    dest = tmp_path / "images"
    shutil.copytree(IMAGES, dest, ignore=shutil.ignore_patterns("previews"))
    return dest


# --------------------------------------------------------------------------- sheet & backups
def test_spritesheet_untouched_and_backed_up():
    sheet = IMAGES / "spritesheet.png"
    assert _sha256(sheet) == SHEET_SHA256
    assert sheet.stat().st_size == 2_029_272

    initial_manifests = sorted((ROOT / "backups").glob("*_initial_workspace/MANIFEST.json"))
    assert initial_manifests, "the pre-change initial workspace backup is missing"
    initial = json.loads(initial_manifests[0].read_text(encoding="utf-8"))
    entries = {entry["path"]: entry for entry in initial["files"]}
    assert initial["backup_type"] == "initial_workspace"
    # The original workspace had 20 placeholder files; only the sheet had image data.
    assert len(entries) == 20
    assert entries["assets/images/spritesheet.png"]["sha256"] == SHEET_SHA256
    assert entries["assets/images/spritesheet.png"]["size"] == 2_029_272
    zero_sized = [path for path, entry in entries.items() if entry["size"] == 0]
    assert len(zero_sized) == 19
    # None of the canonical walk frames existed in the original workspace.
    assert not any(p.startswith("assets/images/walk") for p in entries)
    initial_backup_sheet = initial_manifests[0].parent / "assets" / "images" / "spritesheet.png"
    assert initial_backup_sheet.is_file() and _sha256(initial_backup_sheet) == SHEET_SHA256

    pre = sorted((ROOT / "backups").glob("*_pre_extract"))
    assert pre, "no automatic pre-extraction backup was created"
    backup_manifest_path = pre[0] / "BACKUP_MANIFEST.json"
    assert backup_manifest_path.is_file()
    backup = json.loads(backup_manifest_path.read_text(encoding="utf-8"))
    backup_entries = {entry["path"]: entry for entry in backup["files"]}
    assert backup["backup_type"] == "pre_extract"
    assert backup_entries["assets/images/spritesheet.png"]["sha256"] == SHEET_SHA256
    backed_sheet = pre[0] / "assets" / "images" / "spritesheet.png"
    assert backed_sheet.is_file() and _sha256(backed_sheet) == SHEET_SHA256


# --------------------------------------------------------------------------- manifest
def test_manifest_metadata(manifest):
    assert manifest["manifest_version"] == 1
    assert manifest["sheet"] == {
        "path": "spritesheet.png",
        "sha256": SHEET_SHA256,
        "width": 1536,
        "height": 1024,
    }
    assert manifest["canvas"] == CANVAS
    assert manifest["matting"]["alpha_gate"] == 8
    assert manifest["matting"]["component_threshold"] == 16
    assert manifest["matting"]["label_pills_removed"] == 6
    # No canonical frame existed when extraction first ran.
    assert manifest["protected_canonical"] == []
    assert list(manifest["animations"]) == list(ANIMATION_ORDER)


def test_manifest_frames_and_provenance(manifest, images_dir):
    animations = manifest["animations"]

    # Walk Right: every frame is a fallback; canonical names are linked but untouched.
    wr = animations["walk_right"]
    assert wr["display_name"] == "Walk Right" and wr["fps"] == 10.0 and wr["loop"] is True
    assert wr["sources"] == {"fallback": 8}
    assert wr["fallback_active"] is True
    assert wr["canonical_missing"] == [f"walk_{i}.png" for i in range(1, 9)]
    assert len(wr["frames"]) == 8
    for i, frame in enumerate(wr["frames"], start=1):
        assert frame["index"] == i
        assert frame["source"] == "fallback"
        assert frame["canonical"] == f"walk_{i}.png"
        assert frame["path"] == f"fallback/walk_right/walk_{i}.png"
        assert (images_dir / frame["path"]).is_file()
        assert frame["sha256"] == _sha256(images_dir / frame["path"])
        assert frame["width"] == 240 and frame["height"] == 280
        assert len(frame["sheet_bbox"]) == 4

    # Walk Left: frame 1 is fallback; frames 2..8 are extracted to canonical names.
    wl = animations["walk_left"]
    assert wl["display_name"] == "Walk Left" and wl["fps"] == 10.0 and wl["loop"] is True
    assert wl["sources"] == {"fallback": 1, "extracted": 7}
    assert wl["fallback_active"] is True
    assert wl["canonical_missing"] == [f"walk_left_{i}.png" for i in range(1, 9)]
    assert len(wl["frames"]) == 8
    first = wl["frames"][0]
    assert first["index"] == 1 and first["source"] == "fallback"
    assert first["canonical"] == "walk_left_1.png"
    assert first["path"] == "fallback/walk_left/walk_left_1.png"
    assert (images_dir / first["path"]).is_file()
    assert first["sha256"] == _sha256(images_dir / first["path"])
    for i, frame in enumerate(wl["frames"][1:], start=2):
        assert frame["index"] == i and frame["source"] == "extracted"
        assert frame["path"] == f"walk_left_{i}.png"
        assert frame["canonical"] == f"walk_left_{i}.png"
        assert (images_dir / frame["path"]).is_file()
        assert frame["sha256"] == _sha256(images_dir / frame["path"])
        assert frame["width"] == 240 and frame["height"] == 280

    # Extracted standalone animations.
    for name in ("idle", "sleep", "jump", "sit_look_up"):
        spec = animations[name]
        count = DEFAULT_FRAME_COUNTS[name]
        assert spec["display_name"] == DISPLAY_NAMES[name]
        assert spec["fps"] == DEFAULT_FPS[name]
        assert spec["loop"] is DEFAULT_LOOP[name]
        assert spec["sources"] == {"extracted": count}
        assert len(spec["frames"]) == count
        for i, frame in enumerate(spec["frames"], start=1):
            assert frame["index"] == i and frame["source"] == "extracted"
            assert frame["path"] == f"animations/{name}/{name}_{i}.png"
            assert (images_dir / frame["path"]).is_file()
            assert frame["sha256"] == _sha256(images_dir / frame["path"])
            assert frame["width"] == 240 and frame["height"] == 280
            assert len(frame["sheet_bbox"]) == 4


def test_canonical_walk_frame_policy_on_disk(images_dir):
    # Canonical Walk Right frames do not exist and were NOT created by extraction.
    for i in range(1, 9):
        assert not (images_dir / f"walk_{i}.png").exists()
        assert (images_dir / "fallback" / "walk_right" / f"walk_{i}.png").is_file()
    # Canonical walk_left_1.png does not exist; frames 2..8 were extracted.
    assert not (images_dir / "walk_left_1.png").exists()
    assert (images_dir / "fallback" / "walk_left" / "walk_left_1.png").is_file()
    for i in range(2, 9):
        assert (images_dir / f"walk_left_{i}.png").is_file()
    assert sorted(p.name for p in (images_dir / "fallback" / "walk_left").iterdir()) == ["walk_left_1.png"]

    extraction_report = json.loads(
        (images_dir / "animations" / "extraction_report.json").read_text(encoding="utf-8")
    )
    assert extraction_report["protected_existing_canonical"] == []
    assert extraction_report["conflicts"] == []
    assert extraction_report["matting"]["cats_detected"] == 35
    assert extraction_report["matting"]["alpha_gate"] == 8
    assert extraction_report["matting"]["alpha_haze_pixels_removed"] > 0
    assert extraction_report["backup_dir"].endswith("_pre_extract")
    assert len(extraction_report["matting"]["label_pills_ignored"]) == 6
    for name in ANIMATION_ORDER:
        assert len(extraction_report["layout"][name]) == DEFAULT_FRAME_COUNTS[name]


# --------------------------------------------------------------------------- frame invariants
def test_all_delivered_frames_geometry_and_matte(library):
    total = 0
    for name in ANIMATION_ORDER:
        clip = library.clip(name)
        assert clip.frame_count == DEFAULT_FRAME_COUNTS[name]
        for frame in clip.frames:
            total += 1
            image = cv2.imread(str(frame.path), cv2.IMREAD_UNCHANGED)
            assert image is not None, frame.path
            assert image.shape == (280, 240, 4), frame.path
            assert image.dtype == np.uint8
            alpha = image[..., 3]
            assert alpha.min() == 0 and alpha.max() > 0
            # Background removal invariant: no residual haze values 1..7 anywhere.
            assert not np.any((alpha > 0) & (alpha < 8)), f"haze left in {frame.path}"
            # RGB was cleared under fully transparent pixels to avoid colour bleed.
            assert np.all(image[..., :3][alpha == 0] == 0), f"dirty RGB under transparency in {frame.path}"

            rows = np.flatnonzero(alpha.any(axis=1))
            cols = np.flatnonzero(alpha.any(axis=0))
            # Shared foot baseline: bottom-most cat pixel sits on row 267, rows 268..279 empty.
            assert rows[-1] == 267, frame.path
            assert np.all(alpha[268:, :] == 0), frame.path
            assert np.all(alpha[:, :1] == 0) and np.all(alpha[:, -1:] == 0), frame.path
            # Horizontal centring on the 240 px canvas.
            center_x = (cols[0] + cols[-1] + 1) / 2.0
            assert abs(center_x - 120.0) <= 0.75, f"{frame.path}: centre {center_x}"
            # Real transparent margins exist around every sprite.
            assert (alpha == 0).mean() > 0.25, frame.path
    assert total == 35


def test_loader_contract(library):
    assert tuple(library.clips) == ANIMATION_ORDER
    assert library.canvas == CANVAS
    assert library.validate() == []
    for name in ANIMATION_ORDER:
        clip = library.clip(name)
        assert clip.display_name == DISPLAY_NAMES[name]
        assert clip.fps == DEFAULT_FPS[name]
        assert clip.loop is DEFAULT_LOOP[name]
        assert clip.frame_duration_ms == pytest.approx(1000.0 / clip.fps)
        assert clip.frame_count == DEFAULT_FRAME_COUNTS[name]
        assert [f.index for f in clip.frames] == list(range(1, clip.frame_count + 1))
        assert clip.frame(-1) is clip.frames[-1]
        assert clip.frame(0) is clip.frames[0]
        assert clip.frame(clip.frame_count) is clip.frames[0]
    assert library.clip("walk_right").has_fallback is True
    assert library.clip("walk_left").has_fallback is True
    assert library.clip("idle").has_fallback is False
    assert library.clip("walk_right").sources_summary == "8 fallback (auto-extracted)"
    assert library.clip("walk_left").sources_summary == "7 auto-extracted + 1 fallback (auto-extracted)"
    assert library.clip("idle").sources_summary == "5 auto-extracted"
    summary = library.summary()
    assert "240x280" in summary and "Walk Right" in summary and "Sit & Look Up" in summary
    with pytest.raises(AssetError, match="Unknown animation clip"):
        library.clip("nope")


def test_loader_prefers_canonical_over_fallback(tmp_path):
    dest = _copy_delivered_images(tmp_path)
    lib = load_library(dest)

    first = lib.clip("walk_right").frames[0]
    assert first.source == "fallback"
    assert first.relative_path == "fallback/walk_right/walk_1.png"
    left_first = lib.clip("walk_left").frames[0]
    assert left_first.source == "fallback"
    assert left_first.relative_path == "fallback/walk_left/walk_left_1.png"
    assert lib.clip("walk_left").frames[1].source == "extracted"

    # The user's canonical frames appear later -> they win immediately at load time.
    shutil.copy2(dest / "fallback/walk_right/walk_1.png", dest / "walk_1.png")
    shutil.copy2(dest / "fallback/walk_left/walk_left_1.png", dest / "walk_left_1.png")
    lib2 = load_library(dest)

    wr0 = lib2.clip("walk_right").frames[0]
    assert wr0.source == "canonical"
    assert wr0.relative_path == "walk_1.png"
    assert wr0.path == dest / "walk_1.png"
    assert wr0.canonical_relative == "walk_1.png"
    assert lib2.clip("walk_right").frames[1].source == "fallback"

    wl0 = lib2.clip("walk_left").frames[0]
    assert wl0.source == "canonical"
    assert wl0.relative_path == "walk_left_1.png"
    assert wl0.path == dest / "walk_left_1.png"
    assert lib2.clip("walk_left").frames[1].source == "extracted"
    assert lib2.clip("walk_left").sources_summary.startswith("1 canonical")

    # Even if only one canonical frame exists, it takes over just that frame.
    (dest / "walk_left_1.png").unlink()
    lib3 = load_library(dest)
    assert lib3.clip("walk_left").frames[0].source == "fallback"
    assert lib3.clip("walk_right").frames[0].source == "canonical"


def test_loader_error_messages(tmp_path):
    with pytest.raises(AssetError, match="manifest not found"):
        load_library(tmp_path / "no-such-images")

    dest = _copy_delivered_images(tmp_path)
    (dest / "fallback/walk_right/walk_2.png").unlink()
    with pytest.raises(AssetError, match=r"walk_right frame 2"):
        load_library(dest)


def test_validate_reports_empty_and_undecodable_frames(tmp_path):
    dest = _copy_delivered_images(tmp_path)
    lib = load_library(dest)
    assert lib.validate() == []

    (dest / "animations/idle/idle_2.png").write_bytes(b"")
    (dest / "animations/idle/idle_3.png").write_bytes(b"not a png at all")

    issues = lib.validate()
    assert any("idle: frame 2 is an empty file" in issue for issue in issues)
    assert any("idle: frame 3 could not be decoded" in issue for issue in issues)
    assert len(issues) == 2

    # Skipping image decoding still catches empty files.
    shallow = lib.validate(check_images=False)
    assert shallow == ["idle: frame 2 is an empty file: " + str(dest / "animations/idle/idle_2.png")]

    # Sheet tampering is detected via the manifest hash.
    other = _copy_delivered_images(tmp_path / "second")
    (other / "spritesheet.png").write_bytes(b"tampered")
    assert any("spritesheet.png changed since extraction" in issue for issue in load_library(other).validate())


# --------------------------------------------------------------------------- previews / icons / docs
def test_previews_generated(library, images_dir):
    out = images_dir / "previews"
    expected = {"preview_all.png", "preview_all.gif", "preview.html"} | {
        f"{name}.gif" for name in ANIMATION_ORDER
    }
    assert expected <= {p.name for p in out.iterdir() if p.is_file()}

    with Image.open(out / "preview_all.png") as sheet:
        assert sheet.size == (1680, 1684)
        assert sheet.mode == "RGB"
        assert len(sheet.getcolors(maxcolors=1_000_000) or []) > 500

    with Image.open(out / "preview_all.gif") as grid:
        assert grid.size == (1120, 772)
        assert grid.info.get("loop") == 0
        durations = []
        for i in range(grid.n_frames):
            grid.seek(i)
            durations.append(grid.info.get("duration", 0))
        # 4.8 s of animation; Pillow merges identical consecutive ticks, total time is preserved.
        assert grid.n_frames >= 30
        assert sum(durations) == 4800
        assert min(durations) >= 80

    for name in ANIMATION_ORDER:
        with Image.open(out / f"{name}.gif") as gif:
            assert gif.size == (268, 308)
            assert gif.info.get("loop") == 0
            assert gif.n_frames == library.clip(name).frame_count

    html = (out / "preview.html").read_text(encoding="utf-8")
    for name in ANIMATION_ORDER:
        assert DISPLAY_NAMES[name] in html
    for needle in (
        "../fallback/walk_right/walk_1.png",
        "../fallback/walk_right/walk_8.png",
        "../fallback/walk_left/walk_left_1.png",
        "../walk_left_2.png",
        "../walk_left_8.png",
        "../animations/idle/idle_5.png",
        "../animations/sleep/sleep_4.png",
        "../animations/jump/jump_6.png",
        "../animations/sit_look_up/sit_look_up_4.png",
        "requestAnimationFrame",
    ):
        assert needle in html, needle


def test_icons_and_project_files():
    ico = ROOT / "assets" / "icons" / "cat.ico"
    png = ROOT / "assets" / "icons" / "cat.png"
    assert ico.stat().st_size > 1000 and png.stat().st_size > 1000
    with Image.open(ico) as icon:
        assert icon.format == "ICO"
        sizes = set(icon.ico.sizes())
        assert {(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)} <= sizes
    with Image.open(png) as image:
        assert image.size == (256, 256) and image.mode == "RGBA"
        arr = np.asarray(image)
        assert arr[0, 0, 3] == 0 and arr[0, 255, 3] == 0
        assert arr[255, 0, 3] == 0 and arr[255, 255, 3] == 0
        assert (arr[..., 3] > 0).mean() > 0.08
        # The icon is centred and keeps real transparent padding on all sides.
        rows = np.flatnonzero((arr[..., 3] > 0).any(axis=1))
        cols = np.flatnonzero((arr[..., 3] > 0).any(axis=0))
        assert rows[0] >= 4 and rows[-1] <= 251
        assert cols[0] >= 4 and cols[-1] <= 251
        assert abs((cols[0] + cols[-1] + 1) / 2.0 - 128.0) <= 2.0

    for rel in ("README.md", "requirements.txt", ".gitignore", "scripts/build_windows.bat"):
        assert (ROOT / rel).stat().st_size > 0, rel
    text = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    for dep in ("PyQt6", "opencv-python-headless", "numpy", "Pillow"):
        assert dep in text
    bat = (ROOT / "scripts" / "build_windows.bat").read_text(encoding="utf-8")
    assert '--add-data "assets;assets"' in bat
    assert '--add-data "config;config"' in bat
    assert "PyInstaller" in bat

    # Shipped settings are clean defaults (no leftover test position).
    shipped = json.loads((ROOT / "config" / "settings.json").read_text(encoding="utf-8"))
    assert shipped == DEFAULT_SETTINGS
    assert shipped["pet"]["position"] is None


def test_cli_check_and_version():
    proc = subprocess.run(
        [sys.executable, str(ROOT / "src" / "main.py"), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert "All animation assets are present and valid." in proc.stdout
    assert "Walk Right" in proc.stdout and "Sit & Look Up" in proc.stdout

    proc = subprocess.run(
        [sys.executable, "-m", "src.main", "--version"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    from src.main import APP_VERSION

    assert proc.returncode == 0
    assert f"GrayDesktopCat {APP_VERSION}" in proc.stdout
