#!/usr/bin/env python3
"""Generate the installer wizard artwork for GrayDesktopCat.

Inno Setup 6.6+ (and Inno Setup 7) sizes the welcome/finish image and the small
header image according to the system DPI.  This script renders branded artwork
at the recommended pixel sizes from the generated application icon.

Outputs (in ``assets/installer/``):
    wizard-side-100.png   202x386
    wizard-side-150.png   336x643
    wizard-side-200.png   430x824
    wizard-small-100.png   58x58
    wizard-small-150.png   97x97
    wizard-small-200.png  124x124

Usage::

    python scripts/make_installer_art.py
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ICON = PROJECT_ROOT / "assets" / "icons" / "cat.png"
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "assets" / "installer"

#: Inno Setup 6.6+ / 7 image area sizes at 100%, 150% and 200% DPI scaling.
SIDE_SIZES = ((202, 386), (336, 643), (430, 824))
SMALL_SIZES = ((58, 58), (97, 97), (124, 124))
SUPERSAMPLE = 4

# Palette shared with the in-app preview gallery.
NAVY_TOP = (11, 18, 32)
NAVY_BOTTOM = (30, 44, 76)
GLOW = (74, 112, 184)
TITLE_COLOR = (248, 250, 252)
SUBTITLE_COLOR = (168, 184, 208)
FOOTER_COLOR = (126, 146, 176)
ACCENT = (125, 211, 252)


def _load_font(size: int) -> ImageFont.FreeTypeFont:
    """Load Pillow's bundled scalable font (portable across build machines)."""
    return ImageFont.load_default(size=size)


def _fit_text(draw: ImageDraw.ImageDraw, text: str, max_width: int, start_size: int, min_size: int = 8):
    """Pick the largest font size that keeps ``text`` within ``max_width``."""
    size = start_size
    while size > min_size:
        font = _load_font(size)
        left, _top, right, _bottom = draw.textbbox((0, 0), text, font=font)
        if right - left <= max_width:
            return font
        size -= 1
    return _load_font(min_size)


def _trimmed_cat(icon_path: Path, max_width: int, max_height: int) -> Image.Image:
    """Load the cat icon, trim its transparent padding and fit it in a box."""
    with Image.open(icon_path) as handle:
        cat = handle.convert("RGBA")
    bbox = cat.getchannel("A").getbbox()
    if bbox:
        cat = cat.crop(bbox)
    scale = min(max_width / cat.width, max_height / cat.height)
    size = (max(1, round(cat.width * scale)), max(1, round(cat.height * scale)))
    return cat.resize(size, Image.Resampling.LANCZOS)


def _vertical_gradient(width: int, height: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    ramp = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None, None]
    top_arr = np.array(top, dtype=np.float32)[None, None, :]
    bottom_arr = np.array(bottom, dtype=np.float32)[None, None, :]
    arr = top_arr + (bottom_arr - top_arr) * ramp
    arr = np.repeat(arr, width, axis=1)
    return Image.fromarray(np.clip(arr + 0.5, 0, 255).astype(np.uint8), "RGB")


def render_side(icon_path: Path, width: int, height: int) -> Image.Image:
    """Render the large welcome/finish image at ``width`` x ``height``."""
    s = SUPERSAMPLE
    w, h = width * s, height * s

    canvas = _vertical_gradient(w, h, NAVY_TOP, NAVY_BOTTOM).convert("RGBA")

    # Soft radial glow behind the cat.
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy = w * 0.5, h * 0.40
    rx, ry = w * 0.58, h * 0.28
    dist = ((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2
    glow_alpha = np.clip(np.exp(-dist * 1.6), 0.0, 1.0) * 0.46
    glow_layer = np.zeros((h, w, 4), dtype=np.uint8)
    glow_layer[..., 0] = GLOW[0]
    glow_layer[..., 1] = GLOW[1]
    glow_layer[..., 2] = GLOW[2]
    glow_layer[..., 3] = np.clip(glow_alpha * 255.0, 0, 255).astype(np.uint8)
    canvas.alpha_composite(Image.fromarray(glow_layer, "RGBA"))

    # Subtle decorative rings in opposite corners.
    decor = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    decor_draw = ImageDraw.Draw(decor)
    ring = (148, 163, 184, 26)
    decor_draw.ellipse((-w * 0.38, -h * 0.10, w * 0.34, h * 0.17), outline=ring, width=max(2, int(w * 0.006)))
    decor_draw.ellipse((w * 0.66, h * 0.88, w * 1.38, h * 1.10), outline=ring, width=max(2, int(w * 0.006)))
    canvas.alpha_composite(decor)

    # Cat with a soft drop shadow / ground glow.
    cat = _trimmed_cat(icon_path, int(w * 0.66), int(h * 0.34))
    cat_x = (w - cat.width) // 2
    cat_y = int(h * 0.40) - cat.height // 2

    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow)
    ground_y = cat_y + cat.height
    shadow_draw.ellipse(
        (w * 0.24, ground_y - h * 0.018, w * 0.76, ground_y + h * 0.030),
        fill=(0, 0, 0, 130),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=max(4, int(h * 0.014))))
    canvas.alpha_composite(shadow)
    canvas.alpha_composite(cat, (cat_x, cat_y))

    draw = ImageDraw.Draw(canvas)

    # Title, accent bar, subtitle and footer.
    title_font = _fit_text(draw, "GrayDesktopCat", int(w * 0.86), int(h * 0.066))
    title_y = int(h * 0.655)
    draw.text(
        (w / 2, title_y),
        "GrayDesktopCat",
        font=title_font,
        fill=TITLE_COLOR,
        anchor="mt",
        stroke_width=max(1, int(h * 0.0011)),
        stroke_fill=TITLE_COLOR,
    )

    bar_w, bar_h = int(w * 0.16), max(3, int(h * 0.0052))
    bar_y = int(h * 0.730)
    draw.rounded_rectangle(
        (w / 2 - bar_w / 2, bar_y, w / 2 + bar_w / 2, bar_y + bar_h),
        radius=bar_h / 2,
        fill=ACCENT + (255,),
    )

    tagline = "A cozy companion for your desktop"
    tagline_font = _fit_text(draw, tagline, int(w * 0.86), int(h * 0.0265))
    draw.text((w / 2, int(h * 0.768)), tagline, font=tagline_font, fill=SUBTITLE_COLOR, anchor="mt")

    footer = "Windows 10 / 11 - 64-bit"
    footer_font = _fit_text(draw, footer, int(w * 0.80), int(h * 0.0215))
    draw.text((w / 2, int(h * 0.925)), footer, font=footer_font, fill=FOOTER_COLOR, anchor="mt")

    return canvas.convert("RGB").resize((width, height), Image.Resampling.LANCZOS)


def render_small(icon_path: Path, width: int, height: int) -> Image.Image:
    """Render the square header logo with transparent rounded corners."""
    s = SUPERSAMPLE
    size = width * s
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    inset = int(size * 0.035)
    radius = int(size * 0.23)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((inset, inset, size - inset - 1, size - inset - 1), radius=radius, fill=255)

    tile = _vertical_gradient(size, size, (30, 41, 59), (15, 23, 42)).convert("RGBA")
    canvas.paste(tile, (0, 0), mask)

    # Cat inside the tile.
    cat = _trimmed_cat(icon_path, int(size * 0.72), int(size * 0.72))
    cat_x = (size - cat.width) // 2
    cat_y = (size - cat.height) // 2 + int(size * 0.015)
    canvas.alpha_composite(cat, (cat_x, cat_y))

    # Thin light border to separate the tile from light or dark wizard headers.
    border = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(border).rounded_rectangle(
        (inset, inset, size - inset - 1, size - inset - 1),
        radius=radius,
        outline=(148, 163, 184, 190),
        width=max(2, int(size * 0.022)),
    )
    canvas.alpha_composite(border)
    return canvas.resize((width, height), Image.Resampling.LANCZOS)


def make_art(icon_path: Path, output_dir: Path) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for (width, height), percent in zip(SIDE_SIZES, (100, 150, 200)):
        path = output_dir / f"wizard-side-{percent}.png"
        render_side(icon_path, width, height).save(path, "PNG", optimize=True)
        written.append(path)
    for (width, height), percent in zip(SMALL_SIZES, (100, 150, 200)):
        path = output_dir / f"wizard-small-{percent}.png"
        render_small(icon_path, width, height).save(path, "PNG", optimize=True)
        written.append(path)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate GrayDesktopCat installer wizard artwork")
    parser.add_argument("--icon", default=str(DEFAULT_ICON), help="Source cat PNG (default: assets/icons/cat.png)")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR), help="Output folder (default: assets/installer)")
    args = parser.parse_args(argv)
    written = make_art(Path(args.icon), Path(args.output_dir))
    for path in written:
        with Image.open(path) as image:
            print(f"Wrote {path} ({image.width}x{image.height}, {path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
