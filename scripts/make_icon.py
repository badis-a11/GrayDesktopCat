#!/usr/bin/env python3
"""Build ``assets/icons/cat.ico`` (and ``cat.png``) from an extracted frame.

Usage::

    python scripts/make_icon.py [--source assets/images/animations/idle/idle_1.png]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def _resize_rgba(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Premultiplied-alpha resize so fur edges stay clean on every background."""
    arr = np.asarray(image.convert("RGBA"), dtype=np.float32)
    alpha = arr[..., 3:4] / 255.0
    pm = np.concatenate([arr[..., :3] * alpha, arr[..., 3:4]], axis=2)
    pm_img = Image.fromarray(np.clip(pm + 0.5, 0, 255).astype(np.uint8), "RGBA")
    resized = np.asarray(pm_img.resize(size, Image.Resampling.LANCZOS), dtype=np.float32)
    out_alpha = resized[..., 3:4]
    rgb = np.where(out_alpha > 0, resized[..., :3] / np.maximum(out_alpha / 255.0, 1e-6), 0.0)
    rgba = np.concatenate([rgb, out_alpha], axis=2)
    return Image.fromarray(np.clip(rgba + 0.5, 0, 255).astype(np.uint8), "RGBA")


def make_icon(source: Path, icons_dir: Path) -> tuple[Path, Path]:
    with Image.open(source) as handle:
        frame = handle.convert("RGBA")
    arr = np.asarray(frame)
    ys, xs = np.where(arr[..., 3] > 8)
    if xs.size == 0:
        raise SystemExit(f"Source frame has no opaque pixels: {source}")
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
    crop = frame.crop((x0, y0, x1, y1))

    # Fit the cat on a square 256x256 canvas with a little breathing room.
    side = int(max(crop.width, crop.height) * 1.12)
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.alpha_composite(crop, ((side - crop.width) // 2, (side - crop.height) // 2))
    base = _resize_rgba(square, (256, 256))

    icons_dir.mkdir(parents=True, exist_ok=True)
    png_path = icons_dir / "cat.png"
    ico_path = icons_dir / "cat.ico"
    base.save(png_path, "PNG", optimize=True)
    # Build explicit small sizes for crisp 16–64 px tray/taskbar icons.
    frames = [_resize_rgba(base, size) for size in ICO_SIZES]
    base.save(ico_path, format="ICO", sizes=ICO_SIZES, append_images=frames)
    return ico_path, png_path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Generate GrayDesktopCat icons from an extracted animation frame")
    parser.add_argument(
        "--source",
        default=str(PROJECT_ROOT / "assets" / "images" / "animations" / "idle" / "idle_1.png"),
        help="RGBA frame to use (default: idle_1.png)",
    )
    parser.add_argument("--icons-dir", default=str(PROJECT_ROOT / "assets" / "icons"))
    args = parser.parse_args(argv)
    ico_path, png_path = make_icon(Path(args.source), Path(args.icons_dir))
    print(f"Wrote {ico_path} ({ico_path.stat().st_size} bytes)")
    print(f"Wrote {png_path} ({png_path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
