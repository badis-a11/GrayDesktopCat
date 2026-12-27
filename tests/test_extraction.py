"""Extraction pipeline tests on temporary copies of the real sheet.

These never touch the delivered ``assets/`` or ``backups/`` trees.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import cv2
import numpy as np
import pytest

from scripts import extract_sprites as ex
from src.utils.assets_loader import AssetError, load_library

ROOT = Path(__file__).resolve().parents[1]
REAL_SHEET = ROOT / "assets" / "images" / "spritesheet.png"


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_images(tmp_path: Path) -> Path:
    images = tmp_path / "assets" / "images"
    images.mkdir(parents=True)
    shutil.copy2(REAL_SHEET, images / "spritesheet.png")
    return images


def _write_fake_frame(path: Path, rgba=(200, 120, 40, 255), size: int = 40) -> str:
    """Write a small valid RGBA PNG standing in for a user's canonical walk frame."""
    path.parent.mkdir(parents=True, exist_ok=True)
    image = np.zeros((size, size, 4), dtype=np.uint8)
    image[...] = rgba
    ok, buffer = cv2.imencode(".png", image)
    assert ok
    path.write_bytes(buffer.tobytes())
    return _sha(path)


def _snapshot(root: Path) -> dict[str, tuple[int, str]]:
    return {
        p.relative_to(root).as_posix(): (p.stat().st_size, _sha(p))
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def test_extract_protects_existing_canonical_and_uses_fallbacks(tmp_path):
    images = _make_images(tmp_path)
    fake = {
        "walk_3.png": _write_fake_frame(images / "walk_3.png", (255, 0, 0, 255)),
        "walk_7.png": _write_fake_frame(images / "walk_7.png", (0, 255, 0, 255)),
        "walk_left_1.png": _write_fake_frame(images / "walk_left_1.png", (0, 0, 255, 255)),
        "walk_left_4.png": _write_fake_frame(images / "walk_left_4.png", (255, 255, 0, 255)),
    }
    original_bytes = {name: (images / name).read_bytes() for name in fake}
    backups_root = tmp_path / "backups"

    report = ex.extract(
        images_dir=images,
        backups_dir=backups_root,
        generate_previews=False,
        png_compression=1,
    )

    # --- pre-extraction backup was created before any writes and contains only pre-existing files
    backup_dir = Path(report["backup_dir"])
    if not backup_dir.is_absolute():
        backup_dir = ROOT / backup_dir
    assert backup_dir.is_dir() and backup_dir.parent == backups_root
    backup_manifest = json.loads((backup_dir / "BACKUP_MANIFEST.json").read_text(encoding="utf-8"))
    backup_entries = {e["path"]: e for e in backup_manifest["files"]}
    assert set(backup_entries) == {
        "assets/images/spritesheet.png",
        "assets/images/walk_3.png",
        "assets/images/walk_7.png",
        "assets/images/walk_left_1.png",
        "assets/images/walk_left_4.png",
    }
    assert backup_entries["assets/images/walk_3.png"]["sha256"] == fake["walk_3.png"]
    assert backup_entries["assets/images/walk_left_1.png"]["sha256"] == fake["walk_left_1.png"]
    assert backup_entries["assets/images/walk_3.png"]["canonical_walk_frame"] is True
    assert backup_entries["assets/images/spritesheet.png"]["canonical_walk_frame"] is False
    for name in fake:
        backed = backup_dir / "assets" / "images" / name
        assert backed.read_bytes() == original_bytes[name]

    # --- protected canonical files are byte-identical after extraction
    for name in fake:
        assert (images / name).read_bytes() == original_bytes[name]
        assert _sha(images / name) == fake[name]
    assert {p["path"] for p in report["protected_existing_canonical"]} == {
        "images/walk_3.png",
        "images/walk_7.png",
        "images/walk_left_1.png",
        "images/walk_left_4.png",
    }
    assert report["conflicts"] == []

    # --- Walk Right: fallback generated ONLY for the missing canonical frames
    fallback_dir = images / "fallback" / "walk_right"
    assert sorted(p.name for p in fallback_dir.iterdir()) == [
        "walk_1.png",
        "walk_2.png",
        "walk_4.png",
        "walk_5.png",
        "walk_6.png",
        "walk_8.png",
    ]
    for missing_index in (1, 2, 4, 5, 6, 8):
        assert not (images / f"walk_{missing_index}.png").exists()
        assert cv2.imread(str(fallback_dir / f"walk_{missing_index}.png"), cv2.IMREAD_UNCHANGED).shape == (
            280,
            240,
            4,
        )

    # --- Walk Left: frame 1 present (protected), no fallback dir; missing frames 2,3,5..8 extracted
    assert not (images / "fallback" / "walk_left").exists()
    for index in (2, 3, 5, 6, 7, 8):
        path = images / f"walk_left_{index}.png"
        assert path.is_file()
        assert cv2.imread(str(path), cv2.IMREAD_UNCHANGED).shape == (280, 240, 4)
    assert (images / "walk_left_1.png").read_bytes() == original_bytes["walk_left_1.png"]

    # --- manifest
    manifest = json.loads((images / "animations" / "manifest.json").read_text(encoding="utf-8"))
    assert list(manifest["animations"]) == list(ex.ANIMATION_ORDER)
    assert {p["path"] for p in manifest["protected_canonical"]} == {
        "images/walk_3.png",
        "images/walk_7.png",
        "images/walk_left_1.png",
        "images/walk_left_4.png",
    }

    wr = manifest["animations"]["walk_right"]
    assert wr["sources"] == {"existing": 2, "fallback": 6}
    assert wr["fallback_active"] is True
    assert wr["canonical_missing"] == [
        "walk_1.png",
        "walk_2.png",
        "walk_4.png",
        "walk_5.png",
        "walk_6.png",
        "walk_8.png",
    ]
    assert [f["index"] for f in wr["frames"]] == list(range(1, 9))
    for index in (3, 7):
        entry = wr["frames"][index - 1]
        assert entry["source"] == "existing"
        assert entry["path"] == entry["canonical"] == f"walk_{index}.png"
        assert entry["sha256"] == fake[f"walk_{index}.png"]
        assert entry["width"] == 40 and entry["height"] == 40
        assert "sheet_bbox" not in entry
    for index in (1, 2, 4, 5, 6, 8):
        entry = wr["frames"][index - 1]
        assert entry["source"] == "fallback"
        assert entry["path"] == f"fallback/walk_right/walk_{index}.png"
        assert entry["canonical"] == f"walk_{index}.png"
        assert entry["sha256"] == _sha(images / entry["path"])
        assert entry["width"] == 240 and entry["height"] == 280
        assert len(entry["sheet_bbox"]) == 4

    wl = manifest["animations"]["walk_left"]
    assert wl["sources"] == {"existing": 2, "extracted": 6}
    assert wl["fallback_active"] is False
    assert wl["canonical_missing"] == [
        "walk_left_2.png",
        "walk_left_3.png",
        "walk_left_5.png",
        "walk_left_6.png",
        "walk_left_7.png",
        "walk_left_8.png",
    ]
    assert wl["frames"][0]["source"] == "existing"
    assert wl["frames"][0]["sha256"] == fake["walk_left_1.png"]
    assert wl["frames"][0]["width"] == 40
    assert wl["frames"][3]["source"] == "existing"
    assert wl["frames"][3]["sha256"] == fake["walk_left_4.png"]
    for index in (2, 3, 5, 6, 7, 8):
        entry = wl["frames"][index - 1]
        assert entry["source"] == "extracted"
        assert entry["path"] == entry["canonical"] == f"walk_left_{index}.png"
        assert entry["sha256"] == _sha(images / f"walk_left_{index}.png")
        assert entry["width"] == 240 and entry["height"] == 280

    for name, count in (("idle", 5), ("sleep", 4), ("jump", 6), ("sit_look_up", 4)):
        spec = manifest["animations"][name]
        assert len(spec["frames"]) == count
        assert spec["sources"] == {"extracted": count}
        for i, entry in enumerate(spec["frames"], start=1):
            path = images / "animations" / name / f"{name}_{i}.png"
            assert path.is_file()
            assert entry["path"] == f"animations/{name}/{name}_{i}.png"
            assert entry["sha256"] == _sha(path)
            assert cv2.imread(str(path), cv2.IMREAD_UNCHANGED).shape == (280, 240, 4)

    assert (images / "animations" / "extraction_report.json").is_file()

    # --- the real application loader resolves the mixed canonical/fallback state
    lib = load_library(images)
    wr_clip = lib.clip("walk_right")
    assert wr_clip.frames[2].source == "existing"
    assert wr_clip.frames[2].path == images / "walk_3.png"
    assert wr_clip.frames[0].source == "fallback"
    assert wr_clip.frames[0].path == images / "fallback" / "walk_right" / "walk_1.png"
    wl_clip = lib.clip("walk_left")
    assert wl_clip.frames[0].source == "existing"
    assert wl_clip.frames[0].path == images / "walk_left_1.png"
    assert wl_clip.frames[1].source == "extracted"


def test_canonical_never_overwritten_even_with_force_and_generated_refresh(tmp_path):
    images = _make_images(tmp_path)
    fake_walk_2 = _write_fake_frame(images / "walk_2.png", (12, 34, 56, 255))
    backups_root = tmp_path / "backups"

    first = ex.extract(images_dir=images, backups_dir=backups_root, generate_previews=False, png_compression=1)
    assert first["conflicts"] == []
    idle_1 = images / "animations" / "idle" / "idle_1.png"
    fallback_1 = images / "fallback" / "walk_right" / "walk_1.png"
    good_idle_sha = _sha(idle_1)
    good_fallback_sha = _sha(fallback_1)

    # Canonical files now present (the fake user frame + frames the extractor just created).
    # walk_left_1.png did not exist, so frame 1 lives only in the fallback folder.
    canonical_names = ["walk_2.png"] + [f"walk_left_{i}.png" for i in range(2, 9)]
    canonical_hashes = {name: _sha(images / name) for name in canonical_names}
    assert canonical_hashes["walk_2.png"] == fake_walk_2
    assert not (images / "walk_left_1.png").exists()
    fallback_left_1 = images / "fallback" / "walk_left" / "walk_left_1.png"
    assert fallback_left_1.is_file()
    fallback_left_1_sha = _sha(fallback_left_1)

    # Corrupt two generated files.
    idle_1.write_bytes(b"corrupted by user")
    fallback_1.write_bytes(b"corrupted fallback")

    second = ex.extract(
        images_dir=images,
        backups_dir=backups_root,
        generate_previews=False,
        make_backup=False,
        force_generated=False,
        png_compression=1,
    )
    conflict_paths = {entry["path"] for entry in second["conflicts"]}
    assert conflict_paths == {"images/animations/idle/idle_1.png", "images/fallback/walk_right/walk_1.png"}
    assert {entry["action"] for entry in second["conflicts"]} == {"conflict_kept_existing"}
    assert idle_1.read_bytes() == b"corrupted by user"
    assert fallback_1.read_bytes() == b"corrupted fallback"
    assert {name: _sha(images / name) for name in canonical_names} == canonical_hashes
    assert {p["path"] for p in second["protected_existing_canonical"]} == {
        f"images/{name}" for name in canonical_names
    }

    # --force-generated refreshes generated outputs but STILL protects canonical frames.
    third = ex.extract(
        images_dir=images,
        backups_dir=backups_root,
        generate_previews=False,
        make_backup=False,
        force_generated=True,
        png_compression=1,
    )
    assert third["conflicts"] == []
    overwritten = {entry["path"] for entry in third["files"] if entry["action"] == "overwritten"}
    assert overwritten == {"images/animations/idle/idle_1.png", "images/fallback/walk_right/walk_1.png"}
    assert _sha(idle_1) == good_idle_sha
    assert _sha(fallback_1) == good_fallback_sha
    assert cv2.imread(str(idle_1), cv2.IMREAD_UNCHANGED).shape == (280, 240, 4)
    assert cv2.imread(str(fallback_1), cv2.IMREAD_UNCHANGED).shape == (280, 240, 4)
    # Every canonical file — including the extractor's own earlier walk_left frames — is untouched.
    assert {name: _sha(images / name) for name in canonical_names} == canonical_hashes
    assert sorted(p.name for p in images.glob("walk_[0-9].png")) == ["walk_2.png"]
    assert not (images / "walk_left_1.png").exists()
    assert _sha(fallback_left_1) == fallback_left_1_sha
    # This second run only changed generated files, so the extractor's own canonical
    # walk_left_2..8 are now reported as protected existing canonical frames too.
    assert {p["path"] for p in third["protected_existing_canonical"]} == {
        f"images/{name}" for name in canonical_names
    }


def test_no_walk_right_fallback_option(tmp_path):
    images = _make_images(tmp_path)
    backups_root = tmp_path / "backups"
    report = ex.extract(
        images_dir=images,
        backups_dir=backups_root,
        walk_right_fallback=False,
        generate_previews=False,
        make_backup=False,
        png_compression=1,
    )

    assert not (images / "fallback" / "walk_right").exists()
    for i in range(1, 9):
        assert not (images / f"walk_{i}.png").exists()
    skipped = [entry for entry in report["conflicts"] if entry["action"] == "skipped_missing_canonical"]
    assert [entry["path"] for entry in skipped] == [f"images/walk_{i}.png" for i in range(1, 9)]
    assert any("walk_right" in warning for warning in report["warnings"])

    manifest = json.loads((images / "animations" / "manifest.json").read_text(encoding="utf-8"))
    assert list(manifest["animations"]) == ["walk_left", "idle", "sleep", "jump", "sit_look_up"]
    wl = manifest["animations"]["walk_left"]
    assert wl["sources"] == {"fallback": 1, "extracted": 7}
    assert wl["fallback_active"] is True
    assert (images / "fallback" / "walk_left" / "walk_left_1.png").is_file()
    for i in range(2, 9):
        assert (images / f"walk_left_{i}.png").is_file()

    # With Walk Right entirely unavailable, the loader refuses to run with a clear message.
    with pytest.raises(AssetError, match="walk_right"):
        load_library(images)


def test_dry_run_writes_nothing(tmp_path):
    images = _make_images(tmp_path)
    fake_walk_1 = _write_fake_frame(images / "walk_1.png")
    before = _snapshot(images)
    backups_root = tmp_path / "backups"

    report = ex.extract(
        images_dir=images,
        backups_dir=backups_root,
        generate_previews=False,
        dry_run=True,
        png_compression=1,
    )

    assert report["dry_run"] is True
    assert _snapshot(images) == before
    assert not backups_root.exists()
    assert report["backup_dir"] is None
    assert report["previews"] == {}
    assert report["conflicts"] == []
    assert report["manifest_written"] == "would_write"
    assert not (images / "animations" / "manifest.json").exists()

    actions = {entry["path"]: entry["action"] for entry in report["files"]}
    assert actions["images/walk_1.png"] == "protected_existing"
    assert actions["images/fallback/walk_right/walk_2.png"] == "would_write"
    assert actions["images/fallback/walk_left/walk_left_1.png"] == "would_write"
    assert actions["images/walk_left_2.png"] == "would_write"
    assert actions["images/animations/idle/idle_1.png"] == "would_write"
    assert actions["images/animations/manifest.json"] == "would_write"
    assert "images/walk_2.png" not in actions  # canonical missing => never written, fallback instead
    assert report["protected_existing_canonical"][0]["path"] == "images/walk_1.png"
    assert report["canonical_missing"]["walk_right"][0] == "walk_2.png"


def test_sheet_validation_errors(tmp_path):
    # 1) No usable alpha matte at all.
    blank = tmp_path / "blank"
    blank.mkdir()
    transparent = np.zeros((64, 64, 4), dtype=np.uint8)
    cv2.imwrite(str(blank / "sheet.png"), transparent)
    with pytest.raises(ex.ExtractionError, match="no usable alpha channel"):
        ex.extract(sheet_path=blank / "sheet.png", images_dir=blank, generate_previews=False, dry_run=True,
                   backups_dir=tmp_path / "b1")

    # 2) Six pills but no cats -> layout validation error before any writes.
    pills_only = tmp_path / "pills"
    pills_only.mkdir()
    canvas = np.zeros((80, 420, 4), dtype=np.uint8)
    for i in range(6):
        x = 10 + i * 66
        canvas[30:50, x : x + 60] = (200, 200, 200, 255)
    cv2.imwrite(str(pills_only / "sheet.png"), canvas)
    with pytest.raises(ex.ExtractionError, match="Unexpected sprite-sheet layout"):
        ex.extract(sheet_path=pills_only / "sheet.png", images_dir=pills_only, generate_previews=False, dry_run=True,
                   backups_dir=tmp_path / "b2")
    assert not (pills_only / "animations").exists()
    assert not (tmp_path / "b2").exists()

    # 3) One cat but no pills -> explicit pill-count failure.
    one_cat = tmp_path / "one"
    one_cat.mkdir()
    sprite = np.zeros((160, 160, 4), dtype=np.uint8)
    sprite[20:120, 20:120] = (180, 180, 180, 255)
    cv2.imwrite(str(one_cat / "sheet.png"), sprite)
    with pytest.raises(ex.ExtractionError, match="Expected 6 label pills"):
        ex.extract(sheet_path=one_cat / "sheet.png", images_dir=one_cat, generate_previews=False, dry_run=True,
                   backups_dir=tmp_path / "b3")


def test_format_report_and_cli_dry_run(tmp_path, capsys):
    images = _make_images(tmp_path)
    code = ex.main(
        [
            "--images-dir",
            str(images),
            "--backups-dir",
            str(tmp_path / "backups"),
            "--dry-run",
            "--no-preview",
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out
    assert "35 cats found, 6 label pills ignored" in out
    assert "Walk Right canonical files missing" in out
    assert not (images / "animations").exists()
