"""The desktop pet controller.

``Pet`` binds together the asset library, the animation player, the behavior
state machine and movement.  It emits Qt signals whenever the visible frame,
clip, state or position changes; UI widgets only render what the pet reports.
"""

from __future__ import annotations

import random

from PyQt6.QtCore import QObject, pyqtSignal

from src.core.animation import AnimationPlayer, ClipSpec
from src.core.behavior import BehaviorController, BehaviorParams, Decision, State
from src.core.movement import ScreenBounds, clamp_anchor, horizontal_step
from src.utils.assets_loader import AnimationClip, AssetLibrary, FrameRef


class Pet(QObject):
    #: (clip name, zero-based frame index)
    frameChanged = pyqtSignal(str, int)
    #: clip name (walk_right, walk_left, idle, sleep, jump, sit_look_up)
    clipChanged = pyqtSignal(str)
    #: behavior state value (idle, walk, sleep, jump, sit_look_up)
    stateChanged = pyqtSignal(str)
    #: sprite horizontal centre x, foot baseline y (in screen pixels)
    positionChanged = pyqtSignal(float, float)

    def __init__(
        self,
        library: AssetLibrary,
        config,
        *,
        rng: random.Random | None = None,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self.library = library
        self.config = config
        self.scale = float(config.get("pet.scale", 1.0))
        self.speed = float(config.get("behavior.walk_speed", 60.0))

        canvas = library.canvas
        self.nominal_width = int(canvas.get("width", 240))
        self.nominal_height = int(canvas.get("height", 280))

        specs = {
            name: ClipSpec(name, clip.frame_count, clip.fps, clip.loop)
            for name, clip in library.clips.items()
        }
        self.player = AnimationPlayer(specs, fps_scale=float(config.get("behavior.fps_scale", 1.0)))
        params = BehaviorParams(
            auto_wander=bool(config.get("behavior.auto_wander", True)),
            sleep_after_seconds=float(config.get("behavior.sleep_after_seconds", 45.0)),
        )
        self.behavior = BehaviorController(rng=rng, params=params)

        # Position is stored as (horizontal centre, foot baseline).
        self.x: float = 0.0
        self.y: float = 0.0
        self.bounds = ScreenBounds(0.0, 1920.0, 0.0, 1080.0)
        self._suspended = False

        self._decision: Decision = self.behavior.decision
        self._last_decision_ref: Decision | None = None
        self._apply_decision(self._decision, emit=False)
        self._applied_state: str = self._decision.state.value
        self._applied_clip: str = self.clip_name
        self._last_emitted_frame: tuple[str, int] | None = (self.clip_name, self.frame_index)

    # ------------------------------------------------------------------ geometry
    @property
    def half_width(self) -> float:
        return self.nominal_width * self.scale / 2.0

    @property
    def display_height(self) -> float:
        return self.nominal_height * self.scale

    @property
    def display_size(self) -> tuple[int, int]:
        return (round(self.nominal_width * self.scale), round(self.nominal_height * self.scale))

    # ------------------------------------------------------------------ state queries
    @property
    def state(self) -> State:
        # While dragged the pet is shown in a calm idle pose; mirror that in the
        # public state so menus/queries never see the interrupted behavior state.
        return State.IDLE if self._suspended else self.behavior.state

    @property
    def decision(self) -> Decision:
        return self._decision

    @property
    def clip_name(self) -> str:
        return self.player.clip_name or "idle"

    @property
    def frame_index(self) -> int:
        return self.player.frame_index

    @property
    def suspended(self) -> bool:
        return self._suspended

    def current_clip(self) -> AnimationClip:
        return self.library.clip(self.clip_name)

    def current_frame(self) -> FrameRef:
        return self.current_clip().frame(self.frame_index)

    def frame_ref(self, clip_name: str, zero_based_index: int) -> FrameRef:
        clip = self.library.clip(clip_name)
        return clip.frame(zero_based_index % clip.frame_count)

    # ------------------------------------------------------------------ internal sync
    def _apply_decision(self, decision: Decision, *, emit: bool = True) -> None:
        previous_clip = self.player.clip_name
        # ``restart`` may only replay a clip when the behavior machine has just issued a
        # brand-new decision.  Ongoing ticks return the same cached decision object, so
        # looping clips keep advancing instead of snapping back to frame 0 every tick.
        is_fresh_decision = decision is not self._last_decision_ref
        if previous_clip is None or previous_clip != decision.animation or (decision.restart and is_fresh_decision):
            self.player.play(decision.animation, loop=decision.loop, restart=True)
        self._last_decision_ref = decision
        self._decision = decision
        if not emit:
            return
        if decision.state.value != self._applied_state:
            self._applied_state = decision.state.value
            self.stateChanged.emit(self._applied_state)
        if self.clip_name != self._applied_clip:
            self._applied_clip = self.clip_name
            self.clipChanged.emit(self._applied_clip)

    def _emit_frame_if_changed(self) -> None:
        key = (self.clip_name, self.frame_index)
        if key != self._last_emitted_frame:
            self._last_emitted_frame = key
            self.frameChanged.emit(key[0], key[1])

    def _clamp_to_bounds(self) -> bool:
        new_x, new_y = clamp_anchor(self.x, self.y, self.bounds, self.half_width, self.display_height)
        if (new_x, new_y) != (self.x, self.y):
            self.x, self.y = new_x, new_y
            self.positionChanged.emit(self.x, self.y)
            return True
        return False

    # ------------------------------------------------------------------ simulation tick
    def tick(self, dt_ms: float) -> None:
        """Advance animation and behavior by ``dt_ms`` milliseconds."""
        if dt_ms <= 0:
            return

        if self._suspended:
            # Being dragged: hold behavior, keep breathing through the idle clip.
            self.player.advance(dt_ms)
            self._emit_frame_if_changed()
            return

        dt_seconds = dt_ms / 1000.0
        decision = self.behavior.update(dt_seconds)
        self._apply_decision(decision)

        self.player.advance(dt_ms)

        # One-shot clips (Jump / Play) hand control back to the behavior machine.
        if self.player.current is not None and not self.player.current.loop and self.player.finished:
            decision = self.behavior.notify_animation_finished()
            self._apply_decision(decision)
        elif self._decision.moving:
            new_x, hit_edge = horizontal_step(
                self.x, self._decision.direction, self.speed, dt_seconds, self.bounds, self.half_width
            )
            if new_x != self.x:
                self.x = new_x
                self.positionChanged.emit(self.x, self.y)
            if hit_edge:
                self._apply_decision(self.behavior.turn_around())

        self._emit_frame_if_changed()

    # ------------------------------------------------------------------ user actions
    def poke(self) -> None:
        """Left-click / Play: jump once, then return to normal behavior."""
        self.behavior.register_interaction()
        if self._suspended:
            return
        self._apply_decision(self.behavior.trigger(State.JUMP))
        self._emit_frame_if_changed()

    def sit_and_look_up(self) -> None:
        self.behavior.register_interaction()
        if self._suspended:
            return
        self._apply_decision(self.behavior.trigger(State.SIT_LOOK_UP))
        self._emit_frame_if_changed()

    def take_nap(self) -> None:
        self.behavior.register_interaction()
        if self._suspended:
            return
        self._apply_decision(self.behavior.trigger(State.SLEEP))
        self._emit_frame_if_changed()

    def wake_up(self) -> None:
        self.behavior.register_interaction()
        if self._suspended:
            return
        self._apply_decision(self.behavior.wake())
        self._emit_frame_if_changed()

    def request_walk(self, direction: int | None = None) -> None:
        self.behavior.register_interaction()
        if self._suspended:
            return
        self._apply_decision(self.behavior.request_walk(direction))
        self._emit_frame_if_changed()

    def begin_drag(self) -> None:
        """Pause wandering and show a calm idle pose while the mouse carries the pet."""
        if self._suspended:
            return
        self._suspended = True
        self.behavior.register_interaction()
        self.player.play("idle", loop=True, restart=True)
        if self._applied_state != State.IDLE.value:
            self._applied_state = State.IDLE.value
            self.stateChanged.emit(self._applied_state)
        if self._applied_clip != "idle":
            self._applied_clip = "idle"
            self.clipChanged.emit(self._applied_clip)
        self._emit_frame_if_changed()

    def end_drag(self) -> None:
        if not self._suspended:
            return
        self._suspended = False
        self._apply_decision(self.behavior.trigger(State.IDLE))
        self._emit_frame_if_changed()

    # ------------------------------------------------------------------ live settings
    def set_position(self, x: float, y: float) -> None:
        new_x, new_y = clamp_anchor(float(x), float(y), self.bounds, self.half_width, self.display_height)
        if (new_x, new_y) != (self.x, self.y):
            self.x, self.y = new_x, new_y
            self.positionChanged.emit(self.x, self.y)

    def set_bounds(self, bounds: ScreenBounds) -> None:
        self.bounds = bounds
        self._clamp_to_bounds()

    def set_scale(self, scale: float) -> None:
        self.scale = max(0.25, min(4.0, float(scale)))
        self._clamp_to_bounds()

    def set_fps_scale(self, scale: float) -> None:
        self.player.set_fps_scale(scale)

    def set_walk_speed(self, pixels_per_second: float) -> None:
        self.speed = max(1.0, float(pixels_per_second))

    def set_sleep_after(self, seconds: float) -> None:
        self.behavior.set_sleep_after(seconds)

    def set_auto_wander(self, enabled: bool) -> None:
        decision = self.behavior.set_auto_wander(enabled)
        if not self._suspended:
            self._apply_decision(decision)
            self._emit_frame_if_changed()
