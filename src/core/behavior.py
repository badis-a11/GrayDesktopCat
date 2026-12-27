"""Autonomous behavior state machine for the GrayDesktopCat pet.

Pure Python (no Qt) so transitions can be tested deterministically with a
seeded ``random.Random`` instance.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from enum import Enum


class State(str, Enum):
    IDLE = "idle"
    WALK = "walk"
    SLEEP = "sleep"
    JUMP = "jump"
    SIT_LOOK_UP = "sit_look_up"


ANIMATION_FOR_STATE: dict[State, str] = {
    State.IDLE: "idle",
    State.SLEEP: "sleep",
    State.JUMP: "jump",
    State.SIT_LOOK_UP: "sit_look_up",
}


@dataclass(frozen=True)
class BehaviorParams:
    """Tunable durations (seconds) and transition probabilities."""

    idle_min: float = 2.5
    idle_max: float = 6.0
    walk_min: float = 2.5
    walk_max: float = 5.5
    sit_min: float = 3.5
    sit_max: float = 6.0
    sleep_min: float = 16.0
    sleep_max: float = 30.0
    jump_safety_timeout: float = 1.2  # seconds; normally the clip's end drives this
    sleep_after_seconds: float = 45.0  # inactivity before an idle cat lies down
    auto_wander: bool = True
    p_walk: float = 0.58
    p_sit: float = 0.20
    p_sit_after_walk: float = 0.18


@dataclass(frozen=True)
class Decision:
    """What the pet should be doing right now."""

    state: State
    animation: str  # walk_right | walk_left | idle | sleep | jump | sit_look_up
    direction: int  # +1 right, -1 left, 0 stationary
    loop: bool
    moving: bool
    restart: bool = False  # True when the animation must restart even if unchanged


def _walk_animation(direction: int) -> str:
    return "walk_right" if direction >= 0 else "walk_left"


class BehaviorController:
    """Chooses idle / walk / nap / play / sit-and-look-up behavior."""

    def __init__(
        self,
        rng: random.Random | None = None,
        params: BehaviorParams | None = None,
        *,
        start_state: State = State.IDLE,
    ):
        self.rng = rng if rng is not None else random.Random()
        self.params = params if params is not None else BehaviorParams()
        self.inactive_seconds: float = 0.0
        self.time_left: float = 0.0
        self.direction: int = 1
        self._decision: Decision = Decision(State.IDLE, "idle", 0, True, False, True)
        self._enter(start_state, restart=True)

    # ------------------------------------------------------------------ queries
    @property
    def decision(self) -> Decision:
        return self._decision

    @property
    def state(self) -> State:
        return self._decision.state

    # ------------------------------------------------------------------ internals
    def _duration_for(self, state: State) -> float:
        p = self.params
        if state == State.IDLE:
            return self.rng.uniform(p.idle_min, p.idle_max)
        if state == State.WALK:
            return self.rng.uniform(p.walk_min, p.walk_max)
        if state == State.SIT_LOOK_UP:
            return self.rng.uniform(p.sit_min, p.sit_max)
        if state == State.SLEEP:
            return self.rng.uniform(p.sleep_min, p.sleep_max)
        if state == State.JUMP:
            return p.jump_safety_timeout
        return 1.0

    def _make_decision(self, state: State, direction: int, restart: bool) -> Decision:
        if state == State.WALK:
            direction = 1 if direction >= 0 else -1
            return Decision(state, _walk_animation(direction), direction, True, True, restart)
        if state == State.IDLE:
            return Decision(state, "idle", 0, True, False, restart)
        if state == State.SLEEP:
            return Decision(state, "sleep", 0, True, False, restart)
        if state == State.JUMP:
            return Decision(state, "jump", 0, False, False, True)
        if state == State.SIT_LOOK_UP:
            return Decision(state, "sit_look_up", 0, True, False, restart)
        raise ValueError(f"Unhandled state: {state!r}")  # pragma: no cover

    def _enter(self, state: State, *, direction: int | None = None, restart: bool = True) -> Decision:
        if state == State.WALK:
            if direction is None:
                direction = self.rng.choice((-1, 1))
            self.direction = 1 if direction >= 0 else -1
        elif direction is not None:
            self.direction = 1 if direction >= 0 else -1
        self.time_left = self._duration_for(state)
        self._decision = self._make_decision(state, self.direction, restart)
        return self._decision

    # ------------------------------------------------------------------ update loop
    def update(self, dt_seconds: float) -> Decision:
        """Advance timers by ``dt_seconds`` and return the current decision."""
        if dt_seconds <= 0:
            return self._decision
        p = self.params
        self.inactive_seconds += dt_seconds
        self.time_left -= dt_seconds
        state = self.state

        # A long-idle cat falls asleep unless it is already napping/playing.
        if state == State.IDLE and p.sleep_after_seconds > 0 and self.inactive_seconds >= p.sleep_after_seconds:
            return self._enter(State.SLEEP, restart=True)

        if self.time_left > 0:
            return self._decision

        if state == State.IDLE:
            roll = self.rng.random()
            if p.auto_wander and roll < p.p_walk:
                return self._enter(State.WALK)
            if roll < p.p_walk + p.p_sit:
                return self._enter(State.SIT_LOOK_UP)
            # Stay idle for another little while without restarting the animation.
            return self._enter(State.IDLE, restart=False)

        if state == State.WALK:
            if self.rng.random() < p.p_sit_after_walk:
                return self._enter(State.SIT_LOOK_UP)
            return self._enter(State.IDLE)

        if state == State.SIT_LOOK_UP:
            return self._enter(State.IDLE)

        if state == State.SLEEP:
            # Natural end of a nap: wake up and give the cat a fresh activity window.
            self.inactive_seconds = 0.0
            return self._enter(State.IDLE)

        if state == State.JUMP:
            # Safety fallback; normally notify_animation_finished() fires first.
            return self._enter(State.IDLE)

        return self._enter(State.IDLE)  # pragma: no cover

    # ------------------------------------------------------------------ events
    def register_interaction(self) -> None:
        """Reset the inactivity counter (click, drag, menu action, ...)."""
        self.inactive_seconds = 0.0

    def notify_animation_finished(self) -> Decision:
        """Called when a non-looping clip (Jump / Play) reaches its last frame."""
        if self.state == State.JUMP:
            return self._enter(State.IDLE)
        return self._decision

    def trigger(self, state: State, direction: int | None = None) -> Decision:
        """Explicit request from the user (menu, click, drag release, ...)."""
        self.register_interaction()
        return self._enter(state, direction=direction)

    def wake(self) -> Decision:
        """Wake from a nap (no-op when already awake)."""
        self.register_interaction()
        if self.state == State.SLEEP:
            return self._enter(State.IDLE)
        return self._decision

    def request_walk(self, direction: int | None = None) -> Decision:
        self.register_interaction()
        return self._enter(State.WALK, direction=direction)

    def turn_around(self) -> Decision:
        """Flip walking direction in place (used at screen edges)."""
        if self.state != State.WALK:
            return self._decision
        self.direction = -1 if self.direction >= 0 else 1
        self._decision = self._make_decision(State.WALK, self.direction, restart=True)
        return self._decision

    def set_auto_wander(self, enabled: bool) -> Decision:
        self.params = replace(self.params, auto_wander=bool(enabled))
        if not enabled and self.state == State.WALK:
            return self._enter(State.IDLE)
        return self._decision

    def set_sleep_after(self, seconds: float) -> None:
        self.params = replace(self.params, sleep_after_seconds=max(0.0, float(seconds)))
