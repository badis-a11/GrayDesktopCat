"""Horizontal wandering math for the desktop pet (pure Python)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ScreenBounds:
    """Available desktop rectangle in pixels."""

    min_x: float
    max_x: float
    top_y: float
    bottom_y: float

    @property
    def width(self) -> float:
        return self.max_x - self.min_x

    @property
    def height(self) -> float:
        return self.bottom_y - self.top_y


def clamp(value: float, low: float, high: float) -> float:
    if high < low:
        return low
    return max(low, min(high, value))


def clamp_anchor(
    center_x: float,
    baseline_y: float,
    bounds: ScreenBounds,
    half_width: float,
    height: float,
) -> tuple[float, float]:
    """Keep the whole sprite inside the screen.

    ``center_x`` is the horizontal centre of the sprite and ``baseline_y`` is
    its foot line (bottom edge).
    """
    low_x = bounds.min_x + half_width
    high_x = bounds.max_x - half_width
    if low_x > high_x:  # sprite wider than the screen: centre it
        center_x = (bounds.min_x + bounds.max_x) / 2.0
    else:
        center_x = clamp(center_x, low_x, high_x)

    low_y = bounds.top_y + height
    high_y = bounds.bottom_y
    if low_y > high_y:  # sprite taller than the screen: align its feet to the bottom
        baseline_y = bounds.bottom_y
    else:
        baseline_y = clamp(baseline_y, low_y, high_y)
    return center_x, baseline_y


def horizontal_step(
    center_x: float,
    direction: int,
    speed: float,
    dt_seconds: float,
    bounds: ScreenBounds,
    half_width: float,
) -> tuple[float, bool]:
    """Move ``center_x`` horizontally.

    Returns ``(new_center_x, hit_edge)``.  ``hit_edge`` is True only when the
    pet tried to leave the screen in its current walking direction.
    """
    if direction == 0 or dt_seconds <= 0 or speed <= 0:
        return center_x, False
    low = bounds.min_x + half_width
    high = bounds.max_x - half_width
    if low >= high:
        return (bounds.min_x + bounds.max_x) / 2.0, True
    target = center_x + (1 if direction > 0 else -1) * speed * dt_seconds
    if target <= low:
        return low, direction < 0
    if target >= high:
        return high, direction > 0
    return target, False
