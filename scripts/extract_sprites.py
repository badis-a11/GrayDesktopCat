#!/usr/bin/env python3
"""Automatic sprite-sheet extractor for GrayDesktopCat (Python + OpenCV).

What it does
------------
1. Backs up the current ``assets/images`` + ``assets/icons`` trees first.
2. Loads ``assets/images/spritesheet.png`` and locates every cat automatically
   (alpha-matte gating + OpenCV connected-component analysis, label pills excluded).
3. Groups the 35 detected cats into the six animations encoded by the sheet layout.
4. Cuts each cat out with background removal, centres it on a shared transparent
   240x280 RGBA canvas anchored bottom-centre at a common foot baseline.
5. Writes ONLY what is safe to write:

   * ``walk_left_2.png`` .. ``walk_left_8.png``  – the remaining Walk Left frames
   * ``fallback/walk_left/walk_left_1.png``       – ONLY if walk_left_1.png is missing
   * ``fallback/walk_right/walk_N.png``           – ONLY for canonical walk_N.png
                                                   frames that are missing; canonical
                                                   Walk Right frames are never touched
   * ``animations/<name>/<name>_N.png``           – Idle, Sleep, Jump / Play, Sit & Look Up
   * ``animations/manifest.json`` + ``extraction_report.json``
   * ``previews/*``                                – contact sheet, GIFs, HTML preview

   Existing canonical ``walk_*.png`` / ``walk_left_*.png`` files are NEVER
   overwritten, renamed, deleted or replaced – not even with ``--force-generated``.
6. Re-checks that every pre-existing canonical walk frame is byte-identical afterwards.

Run::

    python scripts/extract_sprites.py
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import re
import shutil
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# --------------------------------------------------------------------------- constants
CANVAS_W, CANVAS_H = 240, 280
BASELINE_Y = 268  # bottom-most cat pixel lands on row 267; rows 268..279 stay transparent

ALPHA_GATE = 8  # raw sheet alpha below this is background haze -> removed
COMPONENT_THRESHOLD = 16  # alpha threshold for component detection
CLOSE_KERNEL_SIZE = 3
MIN_COMPONENT_AREA = 300
PILL_ASPECT_RATIO = 2.3  # label pills are wide & short (aspect 2.6..4.9); cats are <= 2.05
PILL_MAX_HEIGHT = 60
DEVICE_MARGIN_PX = 0  # optional safety margin kept transparent around the sprite
PNG_COMPRESSION = 9

WALK_FPS = 10.0
ANIMATION_SPECS: dict[str, dict[str, Any]] = {
    "idle": {"display_name": "Idle", "fps": 3.0, "loop": True, "expected": 5},
    "sleep": {"display_name": "Sleep", "fps": 2.5, "loop": True, "expected": 4},
    "jump": {"display_name": "Jump / Play", "fps": 8.0, "loop": False, "expected": 6},
    "sit_look_up": {"display_name": "Sit & Look Up", "fps": 3.0, "loop": True, "expected": 4},
}
WALK_SPECS: dict[str, dict[str, Any]] = {
    "walk_right": {"display_name": "Walk Right", "fps": WALK_FPS, "loop": True, "expected": 8},
    "walk_left": {"display_name": "Walk Left", "fps": WALK_FPS, "loop": True, "expected": 8},
}
EXPECTED_COUNTS: dict[str, int] = {
    **{name: spec["expected"] for name, spec in WALK_SPECS.items()},
    **{name: spec["expected"] for name, spec in ANIMATION_SPECS.items()},
}
ANIMATION_ORDER = ("walk_right", "walk_left", "idle", "sleep", "jump", "sit_look_up")

CANONICAL_WALK_RE = re.compile(r"^(walk|walk_left)_([1-8])\.png$")
ROW_SPLITS_CY = (250.0, 480.0, 695.0)  # cy thresholds for sheet rows 0/1/2/3
IDLE_CX_SPLIT = 768.0  # row 2: Idle left half, Sleep right half
JUMP_CX_SPLIT = 960.0  # row 3: Jump / Play left, Sit & Look Up right


class ExtractionError(RuntimeError):
    """Raised when the sheet layout or file system state is not what we expect."""


# --------------------------------------------------------------------------- data types
@dataclass
class CatComponent:
    label_id: int
    x: int
    y: int
    w: int
    h: int
    area: int
    soft_x: int
    soft_y: int
    soft_w: int
    soft_h: int
    center_x: float
    center_y: float

    @property
    def soft_bbox(self) -> list[int]:
        return [self.soft_x, self.soft_y, self.soft_w, self.soft_h]


@dataclass
class RenderedFrame:
    animation: str
    index: int
    image: np.ndarray  # BGRA uint8, CANVAS_H x CANVAS_W
    data: bytes
    sheet_bbox: list[int]
    sha256: str


# --------------------------------------------------------------------------- small helpers
def now_iso() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_canonical_walk(relpath: str) -> bool:
    return bool(CANONICAL_WALK_RE.match(relpath))


def _probe_image(path: Path) -> tuple[int, int] | None:
    if not path.is_file():
        return None
    image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if image is None:
        return None
    return int(image.shape[1]), int(image.shape[0])


def _encode_png(frame_bgra: np.ndarray, compression: int = PNG_COMPRESSION) -> bytes:
    ok, buffer = cv2.imencode(
        ".png", frame_bgra, [cv2.IMWRITE_PNG_COMPRESSION, max(0, min(9, int(compression)))]
    )
    if not ok:
        raise ExtractionError("OpenCV failed to encode a PNG frame")
    return buffer.tobytes()


# --------------------------------------------------------------------------- backup / snapshot
def snapshot_tree(images_dir: Path, skip_dirs: Iterable[str] = ("previews",)) -> dict[str, dict[str, Any]]:
    """Map relative POSIX path -> {sha256, size} for every file under images_dir."""
    snapshot: dict[str, dict[str, Any]] = {}
    if not images_dir.is_dir():
        return snapshot
    skip = set(skip_dirs)
    for path in sorted(images_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(images_dir)
        if rel.parts and rel.parts[0] in skip:
            continue
        snapshot[rel.as_posix()] = {"sha256": sha256_file(path), "size": path.stat().st_size}
    return snapshot


def backup_assets(assets_dir: Path, backups_root: Path, sheet_path: Path | None = None) -> tuple[Path, dict[str, Any]]:
    """Copy existing images/icons (and optional external sheet) before any write."""
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    base = backups_root / f"{stamp}_pre_extract"
    counter = 2
    while base.exists():
        base = backups_root / f"{stamp}-{counter}_pre_extract"
        counter += 1
    base.mkdir(parents=True, exist_ok=False)

    entries: list[dict[str, Any]] = []
    for sub in ("images", "icons"):
        src_root = assets_dir / sub
        if not src_root.is_dir():
            continue
        for path in sorted(src_root.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(assets_dir)
            dst = base / "assets" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dst)
            rel_posix = rel.as_posix()
            entries.append(
                {
                    "path": f"assets/{rel_posix}",
                    "size": path.stat().st_size,
                    "sha256": sha256_file(path),
                    "canonical_walk_frame": _is_canonical_walk(rel_posix[len("images/") :])
                    if rel_posix.startswith("images/")
                    else False,
                }
            )
    if sheet_path is not None:
        try:
            sheet_path.resolve().relative_to((assets_dir / "images").resolve())
            sheet_is_inside = True
        except ValueError:
            sheet_is_inside = False
        if not sheet_is_inside and sheet_path.is_file():
            dst = base / "external_sheet" / sheet_path.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(sheet_path, dst)
            entries.append(
                {
                    "path": f"external_sheet/{sheet_path.name}",
                    "size": sheet_path.stat().st_size,
                    "sha256": sha256_file(sheet_path),
                    "canonical_walk_frame": False,
                }
            )

    manifest = {
        "backup_type": "pre_extract",
        "created_at": now_iso(),
        "source_assets": str(assets_dir),
        "note": (
            "Verbatim backup taken automatically by scripts/extract_sprites.py before writing any output. "
            "Canonical walk frames (walk_1..8.png, walk_left_1..8.png) are never overwritten by the extractor."
        ),
        "files": entries,
    }
    (base / "BACKUP_MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return base, manifest


# --------------------------------------------------------------------------- OpenCV extraction
def segment_sheet(sheet_bgra: np.ndarray) -> tuple[np.ndarray, np.ndarray, list[CatComponent], list[dict[str, Any]]]:
    """Clean the alpha matte and split the sheet into cat and label components."""
    if sheet_bgra.ndim != 3 or sheet_bgra.shape[2] != 4:
        raise ExtractionError(f"Expected a 4-channel RGBA sheet, got shape {sheet_bgra.shape}")
    raw_alpha = sheet_bgra[..., 3]
    if int(raw_alpha.max()) < COMPONENT_THRESHOLD:
        raise ExtractionError("The sprite sheet has no usable alpha channel / matte")

    # 1) Background removal: discard the faint alpha haze (values 1..ALPHA_GATE-1)
    gate = np.where(raw_alpha >= ALPHA_GATE, raw_alpha, 0).astype(np.uint8)
    # 2) Binary mask at a stable threshold, with a tiny close to heal 1px pinholes
    binary = (gate >= COMPONENT_THRESHOLD).astype(np.uint8) * 255
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (CLOSE_KERNEL_SIZE, CLOSE_KERNEL_SIZE))
    closed = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)

    count, labels, stats, _centroids = cv2.connectedComponentsWithStats(closed, connectivity=8)
    cats: list[CatComponent] = []
    pills: list[dict[str, Any]] = []
    for label_id in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[label_id])
        if area < MIN_COMPONENT_AREA:
            continue
        aspect = w / max(h, 1)
        if aspect >= PILL_ASPECT_RATIO and h <= PILL_MAX_HEIGHT:
            pills.append({"x": x, "y": y, "w": w, "h": h, "area": area})
            continue
        # Soft bbox: component pixels grown by 1px, intersected with the gated alpha
        pad = 2
        rx0, ry0 = max(0, x - pad), max(0, y - pad)
        rx1, ry1 = min(sheet_bgra.shape[1], x + w + pad), min(sheet_bgra.shape[0], y + h + pad)
        comp_roi = (labels[ry0:ry1, rx0:rx1] == label_id).astype(np.uint8)
        grown = cv2.dilate(comp_roi, kernel, iterations=1) > 0
        soft = grown & (gate[ry0:ry1, rx0:rx1] > 0)
        ys, xs = np.where(soft)
        if xs.size == 0:  # pragma: no cover - cannot happen with area >= 300
            raise ExtractionError(f"Empty soft mask for component at {(x, y, w, h)}")
        soft_x, soft_y = int(xs.min()) + rx0, int(ys.min()) + ry0
        soft_w, soft_h = int(xs.max()) - int(xs.min()) + 1, int(ys.max()) - int(ys.min()) + 1
        cats.append(
            CatComponent(
                label_id=label_id,
                x=x,
                y=y,
                w=w,
                h=h,
                area=area,
                soft_x=soft_x,
                soft_y=soft_y,
                soft_w=soft_w,
                soft_h=soft_h,
                center_x=x + w / 2.0,
                center_y=y + h / 2.0,
            )
        )
    cats.sort(key=lambda c: (c.center_y, c.center_x))
    return gate, labels, cats, pills


def group_components(cats: list[CatComponent]) -> dict[str, list[CatComponent]]:
    """Assign detected cats to animations based on the documented sheet layout."""
    rows: dict[int, list[CatComponent]] = {0: [], 1: [], 2: [], 3: []}
    for cat in cats:
        cy = cat.center_y
        if cy < ROW_SPLITS_CY[0]:
            row = 0
        elif cy < ROW_SPLITS_CY[1]:
            row = 1
        elif cy < ROW_SPLITS_CY[2]:
            row = 2
        else:
            row = 3
        rows[row].append(cat)

    def ordered(items: Iterable[CatComponent]) -> list[CatComponent]:
        return sorted(items, key=lambda c: c.center_x)

    groups: dict[str, list[CatComponent]] = {
        "walk_right": ordered(rows[0]),
        "walk_left": ordered(rows[1]),
        "idle": ordered(c for c in rows[2] if c.center_x < IDLE_CX_SPLIT),
        "sleep": ordered(c for c in rows[2] if c.center_x >= IDLE_CX_SPLIT),
        "jump": ordered(c for c in rows[3] if c.center_x < JUMP_CX_SPLIT),
        "sit_look_up": ordered(c for c in rows[3] if c.center_x >= JUMP_CX_SPLIT),
    }
    counts = {name: len(groups[name]) for name in ANIMATION_ORDER}
    if counts != EXPECTED_COUNTS:
        boxes = "; ".join(
            f"{name}: " + ", ".join(f"({c.x},{c.y},{c.w},{c.h})" for c in items) for name, items in groups.items()
        )
        raise ExtractionError(
            "Unexpected sprite-sheet layout.\n"
            f"  expected frame counts: {EXPECTED_COUNTS}\n"
            f"  detected frame counts: {counts}\n"
            f"  components: {boxes}\n"
            "Make sure you are using the original 1536x1024 spritesheet.png with the six labelled sections."
        )
    return groups


def cut_frame(
    sheet_bgra: np.ndarray,
    gate: np.ndarray,
    labels: np.ndarray,
    cat: CatComponent,
) -> tuple[np.ndarray, list[int]]:
    """Cut one cat with transparent background onto the shared canvas."""
    x0, y0, w, h = cat.soft_x, cat.soft_y, cat.soft_w, cat.soft_h
    crop = sheet_bgra[y0 : y0 + h, x0 : x0 + w].copy()
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    comp_roi = (labels[y0 : y0 + h, x0 : x0 + w] == cat.label_id).astype(np.uint8)
    owned = cv2.dilate(comp_roi, kernel, iterations=1) > 0
    alpha = np.where(owned, gate[y0 : y0 + h, x0 : x0 + w], 0).astype(np.uint8)
    crop[..., 3] = alpha

    # Drop RGB data under fully transparent pixels so downstream scalers cannot bleed colours.
    crop[crop[..., 3] == 0, :3] = 0

    canvas = np.zeros((CANVAS_H, CANVAS_W, 4), dtype=np.uint8)
    dx = int(round(CANVAS_W / 2.0 - w / 2.0))
    dy = BASELINE_Y - h
    if dx < DEVICE_MARGIN_PX or dy < DEVICE_MARGIN_PX or dx + w > CANVAS_W - DEVICE_MARGIN_PX or dy + h > CANVAS_H:
        raise ExtractionError(
            f"Frame {cat.soft_bbox} does not fit on the {CANVAS_W}x{CANVAS_H} canvas (dx={dx}, dy={dy})"
        )
    canvas[dy : dy + h, dx : dx + w] = crop
    return canvas, [x0, y0, w, h]


def render_all_frames(
    sheet_bgra: np.ndarray,
    gate: np.ndarray,
    labels: np.ndarray,
    groups: dict[str, list[CatComponent]],
    *,
    compression: int = PNG_COMPRESSION,
) -> dict[str, list[RenderedFrame]]:
    rendered: dict[str, list[RenderedFrame]] = {}
    for name in ANIMATION_ORDER:
        frames: list[RenderedFrame] = []
        for index, cat in enumerate(groups[name], start=1):
            canvas, bbox = cut_frame(sheet_bgra, gate, labels, cat)
            data = _encode_png(canvas, compression)
            frames.append(
                RenderedFrame(
                    animation=name,
                    index=index,
                    image=canvas,
                    data=data,
                    sheet_bbox=bbox,
                    sha256=sha256_bytes(data),
                )
            )
        rendered[name] = frames
    return rendered


# --------------------------------------------------------------------------- writing helpers
def write_generated(path: Path, data: bytes, *, allow_overwrite: bool, dry_run: bool) -> str:
    """Write a generated file. Returns an action label; never deletes anything."""
    if path.exists():
        if path.is_file() and path.read_bytes() == data:
            return "unchanged"
        if not allow_overwrite:
            return "conflict_kept_existing"
        if dry_run:
            return "would_overwrite"
        path.write_bytes(data)
        return "overwritten"
    if dry_run:
        return "would_write"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return "written"


def write_json(path: Path, payload: dict[str, Any], *, dry_run: bool) -> str:
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return "unchanged"
    if dry_run:
        return "would_write"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    return "written"


# --------------------------------------------------------------------------- main extraction flow
def extract(
    sheet_path: Path | str | None = None,
    images_dir: Path | str | None = None,
    backups_dir: Path | str | None = None,
    *,
    walk_right_fallback: bool = True,
    force_generated: bool = False,
    generate_previews: bool = True,
    make_backup: bool = True,
    dry_run: bool = False,
    png_compression: int = PNG_COMPRESSION,
) -> dict[str, Any]:
    """Run the full extraction and return the report dictionary."""
    images = Path(images_dir) if images_dir is not None else PROJECT_ROOT / "assets" / "images"
    sheet = Path(sheet_path) if sheet_path is not None else images / "spritesheet.png"
    backups = Path(backups_dir) if backups_dir is not None else PROJECT_ROOT / "backups"
    assets_dir = images.parent

    if not sheet.is_file():
        raise ExtractionError(f"Sprite sheet not found: {sheet}")

    sheet_bgra = cv2.imread(str(sheet), cv2.IMREAD_UNCHANGED)
    if sheet_bgra is None:
        raise ExtractionError(f"OpenCV could not read sprite sheet: {sheet}")
    sheet_h, sheet_w = sheet_bgra.shape[:2]
    sheet_sha = sha256_file(sheet)
    raw_alpha = sheet_bgra[..., 3] if sheet_bgra.ndim == 3 and sheet_bgra.shape[2] == 4 else None

    # --- 1) automatic detection & extraction (all in memory before touching disk)
    gate, labels, cats, pills = segment_sheet(sheet_bgra)
    if len(pills) != 6:
        # Not fatal by itself, but it means the layout is not the sheet we know.
        raise ExtractionError(f"Expected 6 label pills to ignore, found {len(pills)}: {pills}")
    groups = group_components(cats)
    rendered = render_all_frames(sheet_bgra, gate, labels, groups, compression=png_compression)

    # --- 2) snapshot + backup BEFORE any modification
    pre_snapshot = snapshot_tree(images)
    backup_dir: Path | None = None
    if make_backup and not dry_run:
        backup_dir, _backup_manifest = backup_assets(assets_dir, backups, sheet)

    report: dict[str, Any] = {
        "report_version": 1,
        "generated_at": now_iso(),
        "dry_run": dry_run,
        "sheet": {"path": str(sheet), "sha256": sheet_sha, "width": int(sheet_w), "height": int(sheet_h)},
        "opencv_version": cv2.__version__,
        "canvas": {"width": CANVAS_W, "height": CANVAS_H, "anchor": "bottom-center", "baseline_y": BASELINE_Y},
        "matting": {
            "method": "source alpha matte + OpenCV cleanup",
            "alpha_gate": ALPHA_GATE,
            "component_threshold": COMPONENT_THRESHOLD,
            "closing_kernel": CLOSE_KERNEL_SIZE,
            "label_pills_ignored": pills,
            "cats_detected": len(cats),
            "alpha_haze_pixels_removed": int(((raw_alpha > 0) & (raw_alpha < ALPHA_GATE)).sum()) if raw_alpha is not None else 0,
            "row_splits_cy": list(ROW_SPLITS_CY),
            "idle_cx_split": IDLE_CX_SPLIT,
            "jump_cx_split": JUMP_CX_SPLIT,
        },
        "layout": {
            name: [
                {
                    "index": i,
                    "bbox": cat.soft_bbox,
                    "component_bbox": [cat.x, cat.y, cat.w, cat.h],
                    "area": cat.area,
                }
                for i, cat in enumerate(groups[name], start=1)
            ]
            for name in ANIMATION_ORDER
        },
        "backup_dir": None,
        "manifest": None,
        "previews": {},
        "files": [],
        "protected_existing_canonical": [],
        "canonical_missing": {"walk_right": [], "walk_left": []},
        "conflicts": [],
        "notes": [],
        "warnings": [],
    }
    if backup_dir is not None:
        try:
            report["backup_dir"] = backup_dir.resolve().relative_to(PROJECT_ROOT).as_posix()
        except ValueError:
            report["backup_dir"] = str(backup_dir)

    def record(action: str, animation: str, index: int, relpath: str, **extra: Any) -> None:
        entry = {"action": action, "animation": animation, "index": index, "path": f"images/{relpath}"}
        entry.update(extra)
        report["files"].append(entry)
        if action in ("conflict_kept_existing", "skipped_missing_canonical"):
            report["conflicts"].append(entry)

    manifest_animations: dict[str, dict[str, Any]] = {}

    def frame_entry(
        frame: RenderedFrame,
        relpath: str,
        canonical_rel: str | None,
        source: str,
    ) -> dict[str, Any]:
        """Describe a frame as it actually exists on disk after the write attempt."""
        entry: dict[str, Any] = {"index": frame.index, "path": relpath}
        if canonical_rel is not None:
            entry["canonical"] = canonical_rel
        entry["source"] = source
        on_disk = None if dry_run else images / relpath
        if on_disk is not None and on_disk.is_file():
            final_sha = sha256_file(on_disk)
        else:
            final_sha = frame.sha256
        entry["sha256"] = final_sha
        if final_sha == frame.sha256:
            entry["width"], entry["height"] = CANVAS_W, CANVAS_H
            entry["sheet_bbox"] = frame.sheet_bbox
        else:
            size = None if on_disk is None else _probe_image(on_disk)
            if size:
                entry["width"], entry["height"] = size
        return entry

    def protected_entry(animation: str, index: int, canonical_rel: str, frames_list: list[dict[str, Any]]) -> None:
        """Existing canonical walk frame: record and NEVER touch it."""
        rel_under_images = canonical_rel
        pre = pre_snapshot.get(rel_under_images)
        sha = pre["sha256"] if pre else sha256_file(images / canonical_rel)
        report["protected_existing_canonical"].append(
            {"path": f"images/{canonical_rel}", "animation": animation, "index": index, "sha256": sha}
        )
        entry: dict[str, Any] = {
            "index": index,
            "path": canonical_rel,
            "canonical": canonical_rel,
            "source": "existing",
            "sha256": sha,
        }
        size = _probe_image(images / canonical_rel)
        if size:
            entry["width"], entry["height"] = size
        frames_list.append(entry)
        record("protected_existing", animation, index, canonical_rel, sha256=sha)

    # --- 3) plan & write: Walk Right (canonical frames protected; fallback only for missing ones)
    wr_frames: list[dict[str, Any]] = []
    missing_wr: list[str] = []
    for frame in rendered["walk_right"]:
        canonical_rel = f"walk_{frame.index}.png"
        fallback_rel = f"fallback/walk_right/walk_{frame.index}.png"
        if (images / canonical_rel).is_file():
            protected_entry("walk_right", frame.index, canonical_rel, wr_frames)
            continue
        missing_wr.append(canonical_rel)
        if not walk_right_fallback:
            report["warnings"].append(
                f"walk_right frame {frame.index}: canonical {canonical_rel} is missing and fallback generation is disabled"
            )
            record("skipped_missing_canonical", "walk_right", frame.index, canonical_rel)
            continue
        action = write_generated(images / fallback_rel, frame.data, allow_overwrite=force_generated, dry_run=dry_run)
        record(action, "walk_right", frame.index, fallback_rel, fallback_for=canonical_rel)
        wr_frames.append(frame_entry(frame, fallback_rel, canonical_rel, "fallback"))
    report["canonical_missing"]["walk_right"] = missing_wr
    wr_spec = WALK_SPECS["walk_right"]
    manifest_animations["walk_right"] = {
        "animation": "walk_right",
        "display_name": wr_spec["display_name"],
        "fps": wr_spec["fps"],
        "loop": wr_spec["loop"],
        "canonical_pattern": "walk_{index}.png",
        "fallback_pattern": "fallback/walk_right/walk_{index}.png",
        "canonical_missing": missing_wr,
        "fallback_active": any(f.get("source") == "fallback" for f in wr_frames),
        "frames": wr_frames,
    }

    # --- 4) Walk Left: keep existing walk_left_1.png; extract frames 2..8; frame 1 fallback only if missing
    wl_frames: list[dict[str, Any]] = []
    missing_wl: list[str] = []
    for frame in rendered["walk_left"]:
        canonical_rel = f"walk_left_{frame.index}.png"
        fallback_rel = f"fallback/walk_left/walk_left_{frame.index}.png"
        if (images / canonical_rel).is_file():
            protected_entry("walk_left", frame.index, canonical_rel, wl_frames)
            continue
        missing_wl.append(canonical_rel)
        if frame.index == 1:
            action = write_generated(images / fallback_rel, frame.data, allow_overwrite=force_generated, dry_run=dry_run)
            record(action, "walk_left", 1, fallback_rel, fallback_for=canonical_rel)
            wl_frames.append(frame_entry(frame, fallback_rel, canonical_rel, "fallback"))
        else:
            # Remaining Walk Left frames -> canonical files (never overwrite an existing one).
            action = write_generated(images / canonical_rel, frame.data, allow_overwrite=False, dry_run=dry_run)
            record(action, "walk_left", frame.index, canonical_rel)
            if action in ("conflict_kept_existing", "unchanged"):
                wl_frames.append(frame_entry(frame, canonical_rel, canonical_rel, "existing"))
            else:
                wl_frames.append(frame_entry(frame, canonical_rel, canonical_rel, "extracted"))
    report["canonical_missing"]["walk_left"] = missing_wl
    wl_spec = WALK_SPECS["walk_left"]
    manifest_animations["walk_left"] = {
        "animation": "walk_left",
        "display_name": wl_spec["display_name"],
        "fps": wl_spec["fps"],
        "loop": wl_spec["loop"],
        "canonical_pattern": "walk_left_{index}.png",
        "fallback_pattern": "fallback/walk_left/walk_left_{index}.png",
        "canonical_missing": missing_wl,
        "fallback_active": any(f.get("source") == "fallback" for f in wl_frames),
        "frames": wl_frames,
    }

    # --- 5) Idle, Sleep, Jump / Play, Sit & Look Up
    for name in ("idle", "sleep", "jump", "sit_look_up"):
        spec = ANIMATION_SPECS[name]
        frames_list: list[dict[str, Any]] = []
        for frame in rendered[name]:
            rel = f"animations/{name}/{name}_{frame.index}.png"
            action = write_generated(images / rel, frame.data, allow_overwrite=force_generated, dry_run=dry_run)
            record(action, name, frame.index, rel)
            final_sha = frame.sha256
            if not dry_run and (images / rel).exists():
                final_sha = sha256_file(images / rel)
            entry: dict[str, Any] = {
                "index": frame.index,
                "path": rel,
                "source": "extracted",
                "sha256": final_sha,
            }
            if final_sha == frame.sha256:
                entry["width"], entry["height"] = CANVAS_W, CANVAS_H
                entry["sheet_bbox"] = frame.sheet_bbox
            else:
                size = _probe_image(images / rel)
                if size:
                    entry["width"], entry["height"] = size
            frames_list.append(entry)
        manifest_animations[name] = {
            "animation": name,
            "display_name": spec["display_name"],
            "fps": spec["fps"],
            "loop": spec["loop"],
            "directory": f"animations/{name}",
            "frames": frames_list,
        }

    # --- 6) verify that no pre-existing canonical walk frame was modified
    for rel, meta in pre_snapshot.items():
        if not _is_canonical_walk(rel):
            continue
        path = images / rel
        if not path.is_file():
            raise ExtractionError(f"PROTECTION VIOLATION: pre-existing canonical frame disappeared: {rel}")
        if sha256_file(path) != meta["sha256"]:
            raise ExtractionError(f"PROTECTION VIOLATION: pre-existing canonical frame changed: {rel}")

    # --- 7) manifest
    manifest: dict[str, Any] = {
        "manifest_version": 1,
        "generated_by": "scripts/extract_sprites.py",
        "generated_at": report["generated_at"],
        "sheet": {"path": "spritesheet.png", "sha256": sheet_sha, "width": int(sheet_w), "height": int(sheet_h)},
        "canvas": {"width": CANVAS_W, "height": CANVAS_H, "anchor": "bottom-center", "baseline_y": BASELINE_Y},
        "matting": {
            "method": "source alpha matte refined with OpenCV",
            "alpha_gate": ALPHA_GATE,
            "component_threshold": COMPONENT_THRESHOLD,
            "closing_kernel": CLOSE_KERNEL_SIZE,
            "label_pills_removed": len(pills),
            "opencv_version": cv2.__version__,
        },
        "protected_canonical": [
            {"path": item["path"], "sha256": item["sha256"]} for item in report["protected_existing_canonical"]
        ],
        "animations": {},
    }
    for name in ANIMATION_ORDER:
        spec = manifest_animations[name]
        frames = spec.get("frames", [])
        if not frames:
            # Fallback generation was disabled and no canonical frame exists -> omit with warning.
            report["warnings"].append(f"No frames available for animation '{name}' (no canonical files, fallback disabled)")
            continue
        spec = dict(spec)
        spec["sources"] = dict(Counter(str(f.get("source", "extracted")) for f in frames))
        manifest["animations"][name] = spec

    manifest_path = images / "animations" / "manifest.json"
    manifest_action = write_json(manifest_path, manifest, dry_run=dry_run)
    record(manifest_action, "_manifest", 0, "animations/manifest.json")
    report["manifest"] = "images/animations/manifest.json"

    # --- 8) previews (read back through the real application loader)
    if generate_previews and not dry_run:
        from scripts.preview_animations import build_all_previews
        from src.utils.assets_loader import load_library

        library = load_library(images)
        preview_outputs = build_all_previews(library=library)
        report["previews"] = {
            label: (path.resolve().relative_to(images.resolve()).as_posix() if path.is_relative_to(images) else str(path))
            for label, path in preview_outputs.items()
        }
        for label, path in preview_outputs.items():
            record("written", "_preview", 0, path.name, preview=label, full_path=str(path))

    # --- 9) report JSON (written after previews so it lists them)
    report_path = images / "animations" / "extraction_report.json"
    report["manifest_written"] = manifest_action
    report["report_path"] = "images/animations/extraction_report.json"
    if not dry_run:
        write_json(report_path, report, dry_run=False)
    return report


# --------------------------------------------------------------------------- reporting
def format_report(report: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("GrayDesktopCat — sprite extraction summary")
    if report.get("dry_run"):
        lines.append("  (DRY RUN — nothing was written)")
    lines.append(f"  sheet   : {report['sheet']['path']}  ({report['sheet']['width']}x{report['sheet']['height']}, sha256 {report['sheet']['sha256'][:16]}…)")
    lines.append(f"  canvas  : {report['canvas']['width']}x{report['canvas']['height']}, anchor {report['canvas']['anchor']}, baseline y={report['canvas']['baseline_y']}")
    mat = report["matting"]
    lines.append(
        f"  matting : alpha gate {mat['alpha_gate']}, component threshold {mat['component_threshold']}, "
        f"{mat['cats_detected']} cats found, {len(mat['label_pills_ignored'])} label pills ignored, "
        f"{mat['alpha_haze_pixels_removed']} haze pixels removed"
    )
    if report.get("backup_dir"):
        lines.append(f"  backup  : {report['backup_dir']}")

    icons = {
        "written": "+",
        "fallback_written": "+",
        "overwritten": "~",
        "would_write": "+",
        "would_overwrite": "~",
        "unchanged": "=",
        "protected_existing": "KEEP",
        "conflict_kept_existing": "KEPT!",
        "skipped_missing_canonical": "SKIP!",
    }
    order = {"walk_right": 0, "walk_left": 1, "idle": 2, "sleep": 3, "jump": 4, "sit_look_up": 5, "_manifest": 6, "_preview": 7}
    files = sorted(report["files"], key=lambda f: (order.get(f["animation"], 9), f["index"]))
    lines.append("  files:")
    for item in files:
        if item["animation"] == "_preview":
            continue
        mark = icons.get(item["action"], item["action"])
        extra = f"  (fallback for {item['fallback_for']})" if "fallback_for" in item else ""
        lines.append(f"    [{mark:>5}] {item['path']}{extra}")

    prot = report["protected_existing_canonical"]
    if prot:
        lines.append(f"  protected pre-existing walk frames ({len(prot)}): " + ", ".join(p["path"] for p in prot))
    else:
        lines.append("  protected pre-existing walk frames: none found on disk before extraction")
    missing = report["canonical_missing"]
    if missing["walk_right"]:
        lines.append("  Walk Right canonical files missing: " + ", ".join(missing["walk_right"]) + " -> fallback frames generated, canonical names untouched")
    if missing["walk_left"]:
        lines.append("  Walk Left canonical files missing: " + ", ".join(missing["walk_left"]) + " -> frame 1 served from fallback; frames 2-8 extracted")
    if not missing["walk_right"] and not missing["walk_left"]:
        lines.append("  All canonical walk frames were present; no walk fallback frames were generated")
    if report.get("previews"):
        lines.append(f"  previews ({len(report['previews'])} files): " + ", ".join(sorted(Path(p).name for p in report["previews"].values())))
    for warning in report.get("warnings", []):
        lines.append(f"  WARNING: {warning}")
    if report.get("conflicts"):
        lines.append(f"  conflicts kept untouched: {len(report['conflicts'])} (use --force-generated for generated files only)")
    return "\n".join(lines)


# --------------------------------------------------------------------------- CLI
def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Extract GrayDesktopCat animations from spritesheet.png with OpenCV (non-destructive).",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--sheet", default=None, help="path to spritesheet.png (default: assets/images/spritesheet.png)")
    parser.add_argument("--images-dir", default=None, help="assets/images directory (default: project assets/images)")
    parser.add_argument("--backups-dir", default=None, help="backup root directory (default: project backups/)")
    parser.add_argument(
        "--no-walk-right-fallback",
        action="store_true",
        help="do not generate fallback Walk Right frames when canonical walk_1..8.png are missing",
    )
    parser.add_argument(
        "--force-generated",
        action="store_true",
        help="allow overwriting existing generated files under animations/ and fallback/ (canonical walk frames are STILL never overwritten)",
    )
    parser.add_argument("--no-preview", action="store_true", help="skip preview generation")
    parser.add_argument("--no-backup", action="store_true", help="skip the automatic pre-extraction backup (not recommended)")
    parser.add_argument("--dry-run", action="store_true", help="analyse the sheet and print the plan without writing anything")
    parser.add_argument("--json", action="store_true", help="print the full extraction report as JSON")
    args = parser.parse_args(list(argv) if argv is not None else None)

    try:
        report = extract(
            sheet_path=args.sheet,
            images_dir=args.images_dir,
            backups_dir=args.backups_dir,
            walk_right_fallback=not args.no_walk_right_fallback,
            force_generated=args.force_generated,
            generate_previews=not args.no_preview,
            make_backup=not args.no_backup,
            dry_run=args.dry_run,
        )
    except ExtractionError as exc:
        print(f"Extraction failed: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(format_report(report))
        if report.get("conflicts") and not args.dry_run:
            print("Some generated files differed from this extraction and were kept untouched; re-run with --force-generated to refresh only generated outputs.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
