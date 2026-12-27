#!/usr/bin/env python3
"""Generate visual previews of every animation frame resolved by the library.

Outputs (written to ``assets/images/previews/`` by default):

* ``preview_all.png``         – labelled contact sheet with every frame
* ``preview_all.gif``         – animated grid playing all six animations together
* ``<animation>.gif``         – one looping GIF per animation
* ``preview.html``            – tiny dependency-free interactive HTML preview

Run directly::

    python scripts/preview_animations.py
"""

from __future__ import annotations

import argparse
import datetime as _dt
import html
import sys
from pathlib import Path
from typing import Iterable

import numpy as np
from PIL import Image, ImageDraw, ImageFont

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.utils.assets_loader import (  # noqa: E402
    ANIMATION_ORDER,
    AssetLibrary,
    load_library,
)

# --------------------------------------------------------------------------- theme
ACCENTS: dict[str, tuple[int, int, int]] = {
    "walk_right": (125, 211, 252),
    "walk_left": (165, 180, 252),
    "idle": (251, 191, 36),
    "sleep": (196, 181, 253),
    "jump": (244, 114, 182),
    "sit_look_up": (110, 231, 183),
}
TEXT_PRIMARY = (241, 245, 249)
TEXT_SECONDARY = (159, 176, 200)
TEXT_MUTED = (122, 139, 163)
CHECK_LIGHT = (232, 227, 240)
CHECK_DARK = (204, 196, 219)
AMBER = (251, 191, 36)
AMBER_BG = (74, 55, 18)


# --------------------------------------------------------------------------- fonts/helpers
def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    names = (
        ["DejaVuSans-Bold.ttf", "segoeuib.ttf", "arialbd.ttf", "Arial Bold.ttf"]
        if bold
        else ["DejaVuSans.ttf", "segoeui.ttf", "arial.ttf", "Arial.ttf"]
    )
    dirs = [
        Path("/usr/share/fonts/truetype/dejavu"),
        Path("/usr/share/fonts/dejavu"),
        Path("/usr/share/fonts/TTF"),
        Path("C:/Windows/Fonts"),
        Path("/Library/Fonts"),
        Path("/System/Library/Fonts/Supplemental"),
    ]
    for directory in dirs:
        for name in names:
            candidate = directory / name
            try:
                if candidate.is_file():
                    return ImageFont.truetype(str(candidate), size=size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)  # Pillow >= 10.1
    except TypeError:  # pragma: no cover - very old Pillow
        return ImageFont.load_default()


def _gradient(width: int, height: int, top=(13, 17, 27), bottom=(25, 32, 48)) -> Image.Image:
    ramp = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None, None]
    top_arr = np.array(top, dtype=np.float32)[None, None, :]
    bottom_arr = np.array(bottom, dtype=np.float32)[None, None, :]
    rows = top_arr * (1.0 - ramp) + bottom_arr * ramp
    array = np.repeat(rows, width, axis=1)
    return Image.fromarray(np.clip(array + 0.5, 0, 255).astype(np.uint8), "RGB")


def _checker(width: int, height: int, cell: int = 10) -> Image.Image:
    yy, xx = np.mgrid[0:height, 0:width]
    pattern = ((xx // cell + yy // cell) % 2).astype(bool)
    array = np.empty((height, width, 3), dtype=np.uint8)
    array[~pattern] = CHECK_LIGHT
    array[pattern] = CHECK_DARK
    return Image.fromarray(array, "RGB")


def _round_mask(size: tuple[int, int], radius: int) -> Image.Image:
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius=radius, fill=255)
    return mask


def _resize_rgba(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Alpha-aware Lanczos resize (premultiplied) to avoid dark edge fringes."""
    if image.size == size:
        return image.convert("RGBA")
    arr = np.asarray(image.convert("RGBA"), dtype=np.float32)
    alpha = arr[..., 3:4] / 255.0
    premultiplied = np.concatenate([arr[..., :3] * alpha, arr[..., 3:4]], axis=2)
    pm_image = Image.fromarray(np.clip(premultiplied + 0.5, 0, 255).astype(np.uint8), "RGBA")
    resized = np.asarray(pm_image.resize(size, Image.Resampling.LANCZOS), dtype=np.float32)
    out_alpha = resized[..., 3:4]
    rgb = np.where(out_alpha > 0, resized[..., :3] / np.maximum(out_alpha / 255.0, 1e-6), 0.0)
    rgba = np.concatenate([rgb, out_alpha], axis=2)
    return Image.fromarray(np.clip(rgba + 0.5, 0, 255).astype(np.uint8), "RGBA")


def _tile(frame: Image.Image, size: tuple[int, int], radius: int = 10, cell: int = 10) -> tuple[Image.Image, Image.Image]:
    tile = _checker(size[0], size[1], cell).convert("RGBA")
    tile.alpha_composite(_resize_rgba(frame, size))
    return tile, _round_mask(size, radius)


def _draw_pill(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    font,
    fg: tuple[int, int, int],
    bg: tuple[int, int, int],
    pad_x: int = 10,
    pad_y: int = 5,
) -> tuple[int, int, int, int]:
    x, y = xy
    text_w = draw.textlength(text, font=font)
    ascent, descent = font.getmetrics()
    height = ascent + descent + 2 * pad_y - 2
    width = int(round(text_w)) + 2 * pad_x
    draw.rounded_rectangle((x, y, x + width, y + height), radius=height // 2, fill=bg)
    draw.text((x + pad_x, y + height // 2), text, font=font, fill=fg, anchor="lm")
    return x, y, x + width, y + height


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: float) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if draw.textlength(candidate, font=font) <= max_width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _origin_short(clip) -> str:
    labels = {"existing": "existing", "canonical": "canonical", "extracted": "extracted", "fallback": "fallback"}
    return " + ".join(f"{count} {labels.get(src, src)}" for src, count in sorted(clip.sources.items()))


def _load_frame_images(library: AssetLibrary) -> dict[tuple[str, int], Image.Image]:
    images: dict[tuple[str, int], Image.Image] = {}
    for name, clip in library.clips.items():
        for index, frame in enumerate(clip.frames):
            with Image.open(frame.path) as handle:
                images[(name, index)] = handle.convert("RGBA").copy()
    return images


def _frame_for_time(clip, time_s: float, jump_pause: float = 0.85) -> int:
    n = clip.frame_count
    if clip.loop:
        return int((time_s * clip.fps) % n)
    cycle = n / clip.fps + jump_pause
    local = time_s % cycle
    return min(n - 1, int(local * clip.fps))


def _sheet_hash(library: AssetLibrary) -> str:
    return str(library.manifest.get("sheet", {}).get("sha256", ""))


# --------------------------------------------------------------------------- contact sheet
def build_contact_sheet(library: AssetLibrary, frames: dict[tuple[str, int], Image.Image], out_path: Path) -> Path:
    width = 1680
    margin = 40
    header_h = 118
    row_h = 228
    tile_w, tile_h = 156, 182
    cell_step = 160
    frames_x0 = 352

    footer_font = _font(15)
    footer_notes = [
        "Walk Right: canonical walk_1..8.png frames are NEVER modified. When those files exist they are preferred automatically; "
        "because they were absent from the workspace, auto-extracted fallback frames are shown from assets/images/fallback/walk_right/.",
        "Walk Left: canonical walk_left_1.png is kept untouched when present and frames 2–8 were extracted to walk_left_2..8.png. "
        "Frame 1 shown here comes from assets/images/fallback/walk_left/ because no walk_left_1.png existed at extraction time.",
        "All frames are transparent RGBA cut-outs on a shared 240×280 canvas (bottom-centre anchored, foot baseline y=268). "
        "Previews use alpha-aware scaling; the checkerboard is not part of the sprites.",
    ]
    measure = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    footer_lines: list[str] = []
    for note in footer_notes:
        footer_lines.extend(_wrap(measure, note, footer_font, width - 2 * margin))
        footer_lines.append("")  # paragraph gap
    if footer_lines and footer_lines[-1] == "":
        footer_lines.pop()
    line_h = 22
    footer_top = header_h + row_h * len(ANIMATION_ORDER) + 14
    height = footer_top + line_h * len(footer_lines) + 30

    canvas = _gradient(width, height).convert("RGBA")
    draw = ImageDraw.Draw(canvas)

    # Header
    draw.text((margin, 26), "GrayDesktopCat  ·  Animation Preview", font=_font(40, bold=True), fill=TEXT_PRIMARY)
    header_note = f"{len(library.clips)} animations  ·  {sum(c.frame_count for c in library.clips.values())} frames  ·  "
    extracted = sum(1 for clip in library.clips.values() for frame in clip.frames if frame.source != "existing")
    header_note += f"{extracted} auto-extracted / fallback frames  ·  "
    subtitle = (
        header_note
        + f"canvas {library.canvas.get('width')}×{library.canvas.get('height')}  ·  "
        f"source sheet sha256 {_sheet_hash(library)[:16]}…"
    )
    draw.text((margin, 80), subtitle, font=_font(17), fill=TEXT_SECONDARY)
    badge_font = _font(14, bold=True)
    badge_text = "PREVIEW  ·  CHECKERBOARD = TRANSPARENT"
    badge_w = int(draw.textlength(badge_text, font=badge_font)) + 24
    _draw_pill(draw, (width - margin - badge_w, 36), badge_text, badge_font, (203, 213, 225), (30, 41, 59))

    # Rows
    for row, name in enumerate(ANIMATION_ORDER):
        clip = library.clips[name]
        accent = ACCENTS.get(name, (148, 163, 184))
        top = header_h + row * row_h
        if row > 0:
            draw.line((margin, top, width - margin, top), fill=(35, 45, 63), width=1)

        # Left info panel
        draw.ellipse((margin, top + 42, margin + 14, top + 56), fill=accent)
        draw.text((margin + 24, top + 35), clip.display_name, font=_font(27, bold=True), fill=TEXT_PRIMARY)
        meta = f"{clip.frame_count} frames  ·  {clip.fps:g} fps  ·  {'loop' if clip.loop else 'plays once'}"
        draw.text((margin, top + 82), meta, font=_font(16), fill=TEXT_SECONDARY)
        origin = f"source: {_origin_short(clip)}"
        origin_lines = _wrap(draw, origin, _font(15), 280)
        y_cursor = top + 108
        for line in origin_lines[:2]:
            draw.text((margin, y_cursor), line, font=_font(15), fill=TEXT_MUTED)
            y_cursor += 21
        if clip.has_fallback:
            _draw_pill(draw, (margin, top + 154), "FALLBACK ACTIVE", _font(12, bold=True), AMBER, AMBER_BG, pad_x=9, pad_y=4)
        else:
            _draw_pill(draw, (margin, top + 154), "EXTRACTED", _font(12, bold=True), (134, 239, 172), (22, 60, 44), pad_x=9, pad_y=4)

        # Frames strip
        for index in range(clip.frame_count):
            image = frames[(name, index)]
            tile, mask = _tile(image, (tile_w, tile_h), radius=9, cell=10)
            x = frames_x0 + index * cell_step
            y = top + 12
            canvas.paste(tile, (x, y), mask)
            draw.rounded_rectangle((x, y, x + tile_w - 1, y + tile_h - 1), radius=9, outline=(55, 68, 90), width=1)
            label = str(index + 1)
            draw.text(
                (x + tile_w // 2, y + tile_h + 13),
                label,
                font=_font(13),
                fill=TEXT_MUTED,
                anchor="mm",
            )

    # Footer
    y = footer_top
    draw.line((margin, y - 8, width - margin, y - 8), fill=(35, 45, 63), width=1)
    for line in footer_lines:
        if line:
            draw.text((margin, y), line, font=footer_font, fill=TEXT_MUTED)
            y += line_h
        else:
            y += 8

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out_path, "PNG", optimize=True)
    return out_path


# --------------------------------------------------------------------------- animated grid
def build_animated_grid(
    library: AssetLibrary,
    frames: dict[tuple[str, int], Image.Image],
    out_path: Path,
    *,
    total_seconds: float = 4.8,
    frame_ms: int = 80,
) -> Path:
    width, height = 1120, 772
    card_w, card_h = 344, 326
    gap_x, gap_y = 16, 14
    grid_x0 = (width - (3 * card_w + 2 * gap_x)) // 2
    grid_y0 = 84
    tile_w, tile_h = 168, 196  # 240x280 scaled by 0.70

    base = _gradient(width, height).convert("RGBA")
    draw = ImageDraw.Draw(base)
    draw.text((28, 16), "GrayDesktopCat  ·  Live Animation Preview", font=_font(27, bold=True), fill=TEXT_PRIMARY)
    draw.text(
        (28, 52),
        "All six animations playing together — Walk Right is the auto-extracted fallback set (canonical walk_*.png untouched).",
        font=_font(14),
        fill=TEXT_SECONDARY,
    )

    slots: list[dict] = []
    for order, name in enumerate(ANIMATION_ORDER):
        clip = library.clips[name]
        accent = ACCENTS.get(name, (148, 163, 184))
        col, row = order % 3, order // 3
        x = grid_x0 + col * (card_w + gap_x)
        y = grid_y0 + row * (card_h + gap_y)
        draw.rounded_rectangle((x, y, x + card_w, y + card_h), radius=16, fill=(24, 32, 47), outline=(45, 58, 80), width=1)
        draw.rounded_rectangle((x + 1, y + 1, x + card_w - 1, y + 44), radius=15, fill=(29, 39, 57))
        draw.rectangle((x + 1, y + 30, x + card_w - 1, y + 44), fill=(29, 39, 57))
        draw.ellipse((x + 17, y + 17, x + 27, y + 27), fill=accent)
        draw.text((x + 36, y + 12), clip.display_name, font=_font(18, bold=True), fill=TEXT_PRIMARY)
        meta = f"{clip.fps:g} fps · {'loop' if clip.loop else 'once'}"
        draw.text((x + card_w - 16, y + 18), meta, font=_font(13), fill=TEXT_SECONDARY, anchor="ra")
        tile_x = x + (card_w - tile_w) // 2
        tile_y = y + 52
        frame_slot = {
            "name": name,
            "clip": clip,
            "x": x,
            "y": y,
            "tile_x": tile_x,
            "tile_y": tile_y,
        }
        slots.append(frame_slot)
        # Static chrome below the tile: frame label is drawn per GIF frame at tile_x
        frame_slot["label_anchor"] = (tile_x, tile_y + tile_h + 12)
        source_text = _origin_short(clip)
        short = source_text.replace("extracted", "auto").replace("fallback", "fallback")
        if clip.has_fallback:
            _draw_pill(draw, (x + 16, y + card_h - 36), "USES FALLBACK", _font(11, bold=True), AMBER, AMBER_BG, pad_x=8, pad_y=4)
            draw.text((x + 148, y + card_h - 25), short, font=_font(12), fill=TEXT_MUTED, anchor="lm")
        else:
            _draw_pill(draw, (x + 16, y + card_h - 36), "EXTRACTED", _font(11, bold=True), (134, 239, 172), (22, 60, 44), pad_x=8, pad_y=4)
            draw.text((x + 116, y + card_h - 25), short, font=_font(12), fill=TEXT_MUTED, anchor="lm")

    # Pre-render checker tiles (unchanged across GIF frames)
    chrome = base.convert("RGB")
    gif_frames: list[Image.Image] = []
    total_frames = int(round(total_seconds * 1000 / frame_ms))
    for tick in range(total_frames):
        time_s = tick * frame_ms / 1000.0
        snapshot = chrome.copy()
        snap_draw = ImageDraw.Draw(snapshot)
        for slot in slots:
            clip = slot["clip"]
            idx = _frame_for_time(clip, time_s)
            tile, mask = _tile(frames[(slot["name"], idx)], (tile_w, tile_h), radius=10, cell=10)
            snapshot.paste(tile, (slot["tile_x"], slot["tile_y"]), mask)
            snap_draw.rounded_rectangle(
                (slot["tile_x"], slot["tile_y"], slot["tile_x"] + tile_w - 1, slot["tile_y"] + tile_h - 1),
                radius=10,
                outline=(55, 68, 90),
                width=1,
            )
            lx, ly = slot["label_anchor"]
            snap_draw.text((lx, ly), f"frame {idx + 1}/{clip.frame_count}", font=_font(12), fill=TEXT_SECONDARY, anchor="la")
        gif_frames.append(snapshot.convert("P", palette=Image.Palette.ADAPTIVE, colors=160))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    gif_frames[0].save(
        out_path,
        "GIF",
        save_all=True,
        append_images=gif_frames[1:],
        duration=frame_ms,
        loop=0,
        optimize=True,
        disposal=2,
    )
    return out_path


# --------------------------------------------------------------------------- per-animation GIFs
def build_clip_gif(
    library: AssetLibrary,
    frames: dict[tuple[str, int], Image.Image],
    name: str,
    out_path: Path,
) -> Path:
    clip = library.clips[name]
    pad = 14
    width = library.canvas.get("width", 240) + 2 * pad
    height = library.canvas.get("height", 280) + 2 * pad
    size = (library.canvas.get("width", 240), library.canvas.get("height", 280))
    delay_cs = max(2, int(round(1000.0 / clip.fps / 10.0)))

    gif_frames: list[Image.Image] = []
    for idx in range(clip.frame_count):
        bg = _gradient(width, height, top=(20, 25, 38), bottom=(29, 37, 54)).convert("RGBA")
        tile, mask = _tile(frames[(name, idx)], size, radius=14, cell=12)
        bg.paste(tile, (pad, pad), mask)
        ImageDraw.Draw(bg).rounded_rectangle(
            (pad, pad, pad + size[0] - 1, pad + size[1] - 1), radius=14, outline=(55, 68, 90), width=1
        )
        gif_frames.append(bg.convert("RGB").convert("P", palette=Image.Palette.ADAPTIVE, colors=160))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    gif_frames[0].save(
        out_path,
        "GIF",
        save_all=True,
        append_images=gif_frames[1:],
        duration=delay_cs * 10,
        loop=0,
        optimize=True,
        disposal=2,
    )
    return out_path


# --------------------------------------------------------------------------- HTML preview
def build_html_preview(library: AssetLibrary, out_path: Path) -> Path:
    clip_payload = []
    for name in ANIMATION_ORDER:
        clip = library.clips[name]
        accent = ACCENTS.get(name, (148, 163, 184))
        clip_payload.append(
            {
                "name": name,
                "displayName": clip.display_name,
                "fps": clip.fps,
                "loop": clip.loop,
                "frames": ["../" + frame.relative_path.replace("\\", "/") for frame in clip.frames],
                "sources": [frame.source for frame in clip.frames],
                "sourceSummary": _origin_short(clip),
                "accent": "#%02x%02x%02x" % accent,
            }
        )
    import json

    clips_json = json.dumps(clip_payload)
    generated = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    html_text = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>GrayDesktopCat — Animation Preview</title>
<style>
  :root {{ color-scheme: dark; }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 28px clamp(16px, 4vw, 48px) 48px;
    font-family: "Segoe UI", system-ui, -apple-system, "DejaVu Sans", sans-serif;
    color: #f1f5f9; background: radial-gradient(1200px 600px at 20% -10%, #1e293b, #0d111b 60%);
    min-height: 100vh;
  }}
  header {{ display: flex; flex-wrap: wrap; gap: 14px 24px; align-items: flex-end; justify-content: space-between; margin-bottom: 22px; }}
  h1 {{ margin: 0; font-size: clamp(22px, 3vw, 32px); letter-spacing: -0.01em; }}
  .sub {{ margin: 6px 0 0; color: #9fb0c8; font-size: 14px; }}
  button {{
    font: inherit; font-weight: 600; color: #0f172a; background: #7dd3fc; border: 0; border-radius: 999px;
    padding: 9px 18px; cursor: pointer;
  }}
  button:hover {{ filter: brightness(1.08); }}
  button.secondary {{ background: #1e293b; color: #e2e8f0; border: 1px solid #334155; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 16px; }}
  .card {{
    background: linear-gradient(180deg, #1d2739, #182132); border: 1px solid #2d3a50; border-radius: 16px;
    padding: 14px 14px 12px; display: flex; flex-direction: column; gap: 10px;
  }}
  .card-head {{ display: flex; align-items: center; gap: 9px; }}
  .dot {{ width: 10px; height: 10px; border-radius: 50%; flex: none; }}
  .card h2 {{ margin: 0; font-size: 18px; }}
  .meta {{ margin-left: auto; color: #9fb0c8; font-size: 12.5px; white-space: nowrap; }}
  .stage {{
    display: grid; place-items: center; padding: 10px; border-radius: 12px;
    background-color: #cdc5dc;
    background-image: linear-gradient(45deg, #e8e3f0 25%, transparent 25%, transparent 75%, #e8e3f0 75%),
                      linear-gradient(45deg, #e8e3f0 25%, transparent 25%, transparent 75%, #e8e3f0 75%);
    background-size: 20px 20px; background-position: 0 0, 10px 10px;
  }}
  .stage img {{ width: min(100%, 192px); height: auto; display: block; image-rendering: auto; }}
  .card-foot {{ display: flex; align-items: center; gap: 8px; color: #7a8ba3; font-size: 12px; }}
  .pill {{ background: #163c2c; color: #86efac; border-radius: 999px; padding: 3px 9px; font-weight: 700; font-size: 11px; letter-spacing: .03em; }}
  .pill.fallback {{ background: #4a3712; color: #fbbf24; }}
  footer {{ margin-top: 24px; color: #7a8ba3; font-size: 13px; line-height: 1.55; max-width: 1050px; }}
  code {{ color: #cbd5e1; }}
</style>
</head>
<body>
<header>
  <div>
    <h1>GrayDesktopCat · Animation Preview</h1>
    <p class="sub">Generated {html.escape(generated)} from the extracted RGBA frames · {len(library.clips)} animations · canvas {library.canvas.get('width')}×{library.canvas.get('height')} · sheet <code>{html.escape(_sheet_hash(library)[:16])}…</code></p>
  </div>
  <div>
    <button id="toggle" type="button">Pause</button>
    <button id="restart" class="secondary" type="button">Restart</button>
  </div>
</header>
<div class="grid" id="grid"></div>
<footer>
  Canonical <code>walk_1..8.png</code> and <code>walk_left_1.png</code> are never modified by the extractor. This preview resolves frames exactly like the desktop app:
  canonical user frames win when present; otherwise auto-extracted fallback frames are used.
</footer>
<script>
const CLIPS = {clips_json};
let running = true, startedAt = performance.now(), origin = 0;
const cards = [];
const grid = document.getElementById('grid');
for (const clip of CLIPS) {{
  const card = document.createElement('section');
  card.className = 'card';
  const head = document.createElement('div'); head.className = 'card-head';
  const dot = document.createElement('span'); dot.className = 'dot'; dot.style.background = clip.accent;
  const h2 = document.createElement('h2'); h2.textContent = clip.displayName;
  const meta = document.createElement('span'); meta.className = 'meta';
  meta.textContent = clip.frames.length + ' frames · ' + clip.fps + ' fps · ' + (clip.loop ? 'loop' : 'once');
  head.append(dot, h2, meta);
  const stage = document.createElement('div'); stage.className = 'stage';
  const img = document.createElement('img'); img.alt = clip.displayName + ' animation frame'; img.src = clip.frames[0];
  stage.append(img);
  const foot = document.createElement('div'); foot.className = 'card-foot';
  const pill = document.createElement('span'); pill.className = 'pill' + (clip.sources.includes('fallback') ? ' fallback' : '');
  pill.textContent = clip.sources.includes('fallback') ? 'FALLBACK ACTIVE' : 'EXTRACTED';
  const src = document.createElement('span'); src.textContent = 'source: ' + clip.sourceSummary;
  foot.append(pill, src);
  card.append(head, stage, foot); grid.append(card);
  cards.push({{ clip, img, last: -1 }});
}}
function frameIndex(clip, t) {{
  const n = clip.frames.length;
  if (clip.loop) return Math.floor((t * clip.fps) % n);
  const cycle = n / clip.fps + 0.85, local = t % cycle;
  return Math.min(n - 1, Math.floor(local * clip.fps));
}}
function render(now) {{
  const t = running ? (now - startedAt) / 1000 + origin : origin;
  for (const item of cards) {{
    const idx = frameIndex(item.clip, t);
    if (idx !== item.last) {{ item.img.src = item.clip.frames[idx]; item.last = idx; item.img.dataset.frame = idx + 1; }}
  }}
  if (running) requestAnimationFrame(render);
}}
document.getElementById('toggle').addEventListener('click', (ev) => {{
  if (running) {{ origin = (performance.now() - startedAt) / 1000 + origin; running = false; ev.target.textContent = 'Resume'; }}
  else {{ startedAt = performance.now(); running = true; ev.target.textContent = 'Pause'; requestAnimationFrame(render); }}
}});
document.getElementById('restart').addEventListener('click', () => {{
  origin = 0; startedAt = performance.now(); running = true;
  document.getElementById('toggle').textContent = 'Pause';
  for (const item of cards) item.last = -1;
  requestAnimationFrame(render);
}});
requestAnimationFrame(render);
</script>
</body>
</html>
"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html_text, encoding="utf-8")
    return out_path


# --------------------------------------------------------------------------- orchestration
def build_all_previews(library: AssetLibrary | None = None, images_dir: Path | str | None = None) -> dict[str, Path]:
    """Create every preview file and return a mapping of label -> path."""
    if library is None:
        library = load_library(images_dir)
    frames = _load_frame_images(library)
    out_dir = library.previews_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    outputs: dict[str, Path] = {}
    outputs["contact_sheet"] = build_contact_sheet(library, frames, out_dir / "preview_all.png")
    outputs["animated_grid"] = build_animated_grid(library, frames, out_dir / "preview_all.gif")
    for name in ANIMATION_ORDER:
        outputs[f"gif_{name}"] = build_clip_gif(library, frames, name, out_dir / f"{name}.gif")
    outputs["html"] = build_html_preview(library, out_dir / "preview.html")
    return outputs


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate preview images/GIFs for GrayDesktopCat animations")
    parser.add_argument("--images-dir", default=None, help="assets/images directory (default: project assets/images)")
    args = parser.parse_args(list(argv) if argv is not None else None)

    library = load_library(args.images_dir)
    outputs = build_all_previews(library)
    print("Previews generated:")
    for label, path in outputs.items():
        print(f"  {label:<22} {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
