"""Frame-based animation player (pure Python, no Qt)."""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class ClipSpec:
    """Minimal playback description of one animation clip."""

    name: str
    frame_count: int
    fps: float
    loop: bool

    def __post_init__(self) -> None:
        if self.frame_count < 1:
            raise ValueError(f"{self.name}: frame_count must be >= 1")
        if self.fps <= 0:
            raise ValueError(f"{self.name}: fps must be > 0")


class AnimationPlayer:
    """Advances the current clip over time.

    The player is deliberately independent of Qt and of the file system so the
    timing rules can be unit-tested.  Time is expressed in milliseconds.
    """

    def __init__(self, clips: dict[str, ClipSpec] | list[ClipSpec] | tuple[ClipSpec, ...], fps_scale: float = 1.0):
        if isinstance(clips, dict):
            self._clips: dict[str, ClipSpec] = dict(clips)
        else:
            self._clips = {clip.name: clip for clip in clips}
        self.fps_scale = _positive(fps_scale, 1.0)
        self.current: ClipSpec | None = None
        self.frame_index: int = 0
        self.finished: bool = False
        self._position_ms: float = 0.0  # time elapsed since the current clip started

    # ------------------------------------------------------------------ queries
    @property
    def clip_names(self) -> tuple[str, ...]:
        return tuple(self._clips.keys())

    @property
    def frame_count(self) -> int:
        return self.current.frame_count if self.current else 0

    @property
    def clip_name(self) -> str | None:
        return self.current.name if self.current else None

    @property
    def loop(self) -> bool:
        return self.current.loop if self.current else False

    def step_ms(self, clip: ClipSpec | None = None) -> float:
        target = clip or self.current
        if target is None:
            return 0.0
        return 1000.0 / (target.fps * self.fps_scale)

    def total_duration_ms(self, clip: ClipSpec | None = None) -> float:
        target = clip or self.current
        if target is None:
            return 0.0
        return target.frame_count * self.step_ms(target)

    # ------------------------------------------------------------------ control
    def set_fps_scale(self, fps_scale: float) -> None:
        """Change playback speed; invalid values (<= 0, NaN, non-numeric) are ignored."""
        try:
            number = float(fps_scale)
        except (TypeError, ValueError):
            return
        if not math.isfinite(number) or number <= 0:
            return
        self.fps_scale = number
        # Keep the same normalised progress when the speed changes on a looping clip.
        if self.current and self.current.loop:
            cycle = self.total_duration_ms()
            if cycle > 0:
                self._position_ms %= cycle

    def play(self, name: str, *, loop: bool | None = None, restart: bool = True) -> None:
        """Switch to (or restart) a clip.

        ``loop`` may override the clip's default for this playback.  Calling
        ``play`` for the clip that is already running with ``restart=False`` is a
        no-op, which lets callers mirror a decision object every tick.
        """
        try:
            spec = self._clips[name]
        except KeyError as exc:
            raise KeyError(f"Unknown animation clip: {name!r}") from exc
        if loop is not None and loop != spec.loop:
            spec = ClipSpec(spec.name, spec.frame_count, spec.fps, loop)
        if not restart and self.current == spec:
            return
        self.current = spec
        self.frame_index = 0
        self.finished = False
        self._position_ms = 0.0

    # ------------------------------------------------------------------ advance
    def advance(self, dt_ms: float) -> bool:
        """Advance by ``dt_ms``.  Returns True when the visible frame changed."""
        if self.current is None or dt_ms <= 0:
            return False
        if self.finished:
            return False

        spec = self.current
        step = self.step_ms(spec)
        cycle = spec.frame_count * step
        if step <= 0 or not math.isfinite(cycle) or cycle <= 0:
            return False

        previous = self.frame_index
        self._position_ms += dt_ms

        if spec.loop:
            self._position_ms %= cycle
            self.frame_index = min(spec.frame_count - 1, int(self._position_ms // step))
        else:
            if self._position_ms >= cycle:
                self._position_ms = cycle
                self.finished = True
                self.frame_index = spec.frame_count - 1
            else:
                self.frame_index = min(spec.frame_count - 1, int(self._position_ms // step))
        return self.frame_index != previous


def _positive(value: float, fallback: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return fallback
    if not math.isfinite(number) or number <= 0:
        return fallback
    return number
