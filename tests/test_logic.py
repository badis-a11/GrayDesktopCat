"""Qt-free unit tests: config, animation player, behavior state machine, movement."""

from __future__ import annotations

import json
import math
import random
from pathlib import Path

import pytest

from src.core.animation import AnimationPlayer, ClipSpec
from src.core.behavior import BehaviorController, BehaviorParams, State
from src.core.movement import ScreenBounds, clamp, clamp_anchor, horizontal_step
from src.utils.config import DEFAULT_SETTINGS, Config

ROOT = Path(__file__).resolve().parents[1]


# =========================================================================== Config
def test_config_defaults_when_file_missing(tmp_path):
    cfg = Config(tmp_path / "missing.json")
    assert cfg.load_error is None
    assert cfg.as_dict() == DEFAULT_SETTINGS
    assert cfg.get("pet.position") is None
    assert cfg.get("does.not.exist", "fallback") == "fallback"
    assert not (tmp_path / "missing.json").exists()


def test_shipped_settings_file_is_clean_defaults():
    cfg = Config(ROOT / "config" / "settings.json")
    assert cfg.load_error is None
    assert cfg.as_dict() == DEFAULT_SETTINGS


def test_config_invalid_and_empty_files_fall_back_to_defaults(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("", encoding="utf-8")
    cfg = Config(path)
    assert cfg.load_error is None and cfg.as_dict() == DEFAULT_SETTINGS

    path.write_text("{not valid json", encoding="utf-8")
    cfg = Config(path)
    assert cfg.load_error and "Ignoring invalid settings JSON" in cfg.load_error
    assert cfg.as_dict() == DEFAULT_SETTINGS

    path.write_text("[1, 2, 3]", encoding="utf-8")
    cfg = Config(path)
    assert cfg.load_error and "top-level" in cfg.load_error
    assert cfg.as_dict() == DEFAULT_SETTINGS

    # Partial files are deep-merged over defaults.
    path.write_text(json.dumps({"pet": {"scale": 1.5}}), encoding="utf-8")
    cfg = Config(path)
    assert cfg.load_error is None
    assert cfg.get("pet.scale") == 1.5
    assert cfg.get("pet.always_on_top") is True
    assert cfg.get("behavior.walk_speed") == 60
    assert cfg.get("ui.show_tray_icon") is True


def test_config_sanitizes_hand_edited_values(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps(
            {
                "pet": {
                    "scale": 9.9,
                    "always_on_top": 0,
                    "position": {"x": "abc", "y": 3},
                },
                "behavior": {
                    "auto_wander": 0,
                    "walk_speed": 5000,
                    "sleep_after_seconds": -5,
                    "fps_scale": 100,
                },
                "ui": {"show_tray_icon": 0},
            }
        ),
        encoding="utf-8",
    )
    cfg = Config(path)
    assert cfg.load_error is None
    assert cfg.get("pet.scale") == 2.0
    assert cfg.get("pet.always_on_top") is False
    assert cfg.get("pet.position") is None
    assert cfg.get("behavior.auto_wander") is False
    assert cfg.get("behavior.walk_speed") == 240
    assert cfg.get("behavior.sleep_after_seconds") == 10
    assert cfg.get("behavior.fps_scale") == 3.0
    assert cfg.get("ui.show_tray_icon") is False

    path.write_text(
        json.dumps(
            {
                "pet": {"scale": 0.01, "position": {"x": 10, "y": 20.5}},
                "behavior": {"walk_speed": "fast", "fps_scale": 0, "sleep_after_seconds": 0},
            }
        ),
        encoding="utf-8",
    )
    cfg = Config(path)
    assert cfg.get("pet.scale") == 0.5
    assert cfg.get("pet.position") == {"x": 10.0, "y": 20.5}
    assert cfg.get("behavior.walk_speed") == 60  # invalid -> default
    assert cfg.get("behavior.fps_scale") == 0.25
    assert cfg.get("behavior.sleep_after_seconds") == 10

    # Booleans are not accepted as numbers for numeric fields.
    path.write_text(json.dumps({"pet": {"scale": True}, "behavior": {"fps_scale": False}}), encoding="utf-8")
    cfg = Config(path)
    assert cfg.get("pet.scale") == 1.0
    assert cfg.get("behavior.fps_scale") == 1.0


def test_config_dotted_set_update_save_reset_roundtrip(tmp_path):
    path = tmp_path / "nested" / "settings.json"
    cfg = Config(path)
    cfg.set("pet.scale", 1.25, save=True)
    cfg.set("pet.position", {"x": 10.5, "y": 20.25}, save=True)
    cfg.set("behavior.walk_speed", 75, save=True)
    assert path.is_file()
    assert list(path.parent.glob("*.tmp")) == []

    reloaded = Config(path)
    assert reloaded.load_error is None
    assert reloaded.get("pet.scale") == 1.25
    assert reloaded.get("pet.position") == {"x": 10.5, "y": 20.25}
    assert reloaded.get("behavior.walk_speed") == 75

    reloaded.update({"pet": {"scale": 99}, "behavior": {"fps_scale": 0}}, save=True)
    again = Config(path)
    assert again.get("pet.scale") == 2.0
    assert again.get("behavior.fps_scale") == 0.25
    assert again.get("pet.always_on_top") is True  # untouched keys preserved

    again.reset()
    final = Config(path)
    assert final.as_dict() == DEFAULT_SETTINGS
    assert list(path.parent.glob("*.tmp")) == []


# =========================================================================== AnimationPlayer
WALK = ClipSpec("walk", 8, 10.0, True)
JUMP = ClipSpec("jump", 6, 8.0, False)


def test_clip_spec_validation():
    assert WALK.frame_count == 8 and WALK.fps == 10.0 and WALK.loop is True
    with pytest.raises(ValueError, match="frame_count"):
        ClipSpec("bad", 0, 10.0, True)
    with pytest.raises(ValueError, match="fps"):
        ClipSpec("bad", 3, 0.0, True)
    with pytest.raises(ValueError, match="fps"):
        ClipSpec("bad", 3, -1.0, True)


def test_player_looping_step_and_wrap():
    player = AnimationPlayer([WALK, JUMP])
    assert player.clip_names == ("walk", "jump")
    assert player.clip_name is None and player.frame_count == 0
    assert player.step_ms() == 0.0 and player.total_duration_ms() == 0.0
    assert player.advance(100) is False

    player.play("walk")
    assert player.clip_name == "walk" and player.frame_index == 0 and player.finished is False
    assert player.step_ms() == pytest.approx(100.0)
    assert player.total_duration_ms() == pytest.approx(800.0)
    assert player.advance(99) is False and player.frame_index == 0
    assert player.advance(1) is True and player.frame_index == 1
    assert player.advance(100) is True and player.frame_index == 2
    assert player.advance(500) is True and player.frame_index == 7
    # Wraps to the first frame after one full cycle.
    assert player.advance(100) is True and player.frame_index == 0
    assert player.finished is False
    # Small dt that stays inside one frame does not flip the frame.
    assert player.advance(10) is False and player.frame_index == 0
    assert player.advance(0) is False and player.advance(-5) is False


def test_player_non_looping_finishes_and_holds_last_frame():
    player = AnimationPlayer({"jump": JUMP})
    player.play("jump")
    assert player.step_ms() == pytest.approx(125.0)
    assert player.total_duration_ms() == pytest.approx(750.0)
    assert player.advance(124) is False and player.frame_index == 0
    assert player.advance(1) is True and player.frame_index == 1
    assert player.advance(625) is True
    assert player.frame_index == 5 and player.finished is True
    # Holding after the end is a no-op.
    assert player.advance(500) is False and player.frame_index == 5 and player.finished is True

    # Replaying restarts from frame 0.
    player.play("jump")
    assert player.frame_index == 0 and player.finished is False


def test_player_play_restart_and_loop_override_semantics():
    player = AnimationPlayer([WALK, JUMP])
    player.play("jump")
    player.advance(300)
    assert player.frame_index == 2
    # Same clip with restart=False is a no-op (mirrors unchanged Decision objects).
    player.play("jump", restart=False)
    assert player.frame_index == 2 and player.finished is False
    player.play("jump", restart=True)
    assert player.frame_index == 0 and player.finished is False

    # Per-playback loop override: a one-shot clip forced to loop.
    player.play("jump", loop=True)
    assert player.current.loop is True
    player.advance(1000)  # 1000 % 750 = 250 -> frame 2, still running
    assert player.finished is False and player.frame_index == 2

    with pytest.raises(KeyError, match="Unknown animation clip"):
        player.play("nope")

    # A looping clip can also be played as one-shot.
    player.play("walk", loop=False)
    player.advance(800)
    assert player.finished is True and player.frame_index == 7


def test_player_fps_scale():
    player = AnimationPlayer([WALK], fps_scale=2.0)
    player.play("walk")
    assert player.step_ms() == pytest.approx(50.0)
    assert player.total_duration_ms() == pytest.approx(400.0)
    assert player.advance(100) is True and player.frame_index == 2
    player.set_fps_scale(0.5)
    assert player.fps_scale == 0.5
    assert player.step_ms() == pytest.approx(200.0)
    assert player.total_duration_ms() == pytest.approx(1600.0)
    player.advance(100)  # position 100 -> 200 -> frame 1 at the slower rate
    assert player.frame_index == 1
    # Invalid values are ignored.
    player.set_fps_scale(0)
    player.set_fps_scale("fast")  # type: ignore[arg-type]
    player.set_fps_scale(float("nan"))
    player.set_fps_scale(-3)
    assert player.fps_scale == 0.5
    assert AnimationPlayer([WALK], fps_scale=0.0).fps_scale == 1.0
    assert AnimationPlayer([WALK], fps_scale=math.inf).fps_scale == 1.0


# =========================================================================== Behavior
def _det_params(**overrides) -> BehaviorParams:
    base = dict(
        idle_min=1.0,
        idle_max=1.0,
        walk_min=2.0,
        walk_max=2.0,
        sit_min=3.0,
        sit_max=3.0,
        sleep_min=2.0,
        sleep_max=2.0,
        sleep_after_seconds=0.0,
        auto_wander=True,
        p_walk=1.0,
        p_sit=0.0,
        p_sit_after_walk=0.0,
    )
    base.update(overrides)
    return BehaviorParams(**base)


def test_behavior_idle_to_walk_to_idle():
    c = BehaviorController(rng=random.Random(1), params=_det_params())
    assert c.state == State.IDLE
    first = c.decision
    assert (first.state, first.animation, first.direction) == (State.IDLE, "idle", 0)
    assert first.loop is True and first.moving is False and first.restart is True
    assert c.time_left == 1.0 and c.inactive_seconds == 0.0

    # Before the timer expires the cached Decision object is returned unchanged.
    assert c.update(0.5) is first
    assert c.update(0) is first and c.update(-1) is first
    assert c.time_left == pytest.approx(0.5)

    second = c.update(0.6)
    assert second is not first
    assert second.state == State.WALK
    assert second.direction in (-1, 1)
    assert second.animation == ("walk_right" if second.direction > 0 else "walk_left")
    assert second.loop is True and second.moving is True and second.restart is True
    assert c.time_left == pytest.approx(2.0) and c.inactive_seconds == pytest.approx(1.1)

    assert c.update(1.0) is second
    third = c.update(1.1)
    assert third is not second
    assert third.state == State.IDLE and third.animation == "idle"
    assert third.restart is True and third.moving is False
    assert c.time_left == pytest.approx(1.0)


def test_behavior_sit_look_up_and_auto_wander_flag():
    c = BehaviorController(rng=random.Random(2), params=_det_params(auto_wander=False, p_walk=0.0, p_sit=1.0))
    c.update(1.1)
    sit = c.decision
    assert sit.state == State.SIT_LOOK_UP and sit.animation == "sit_look_up"
    assert sit.direction == 0 and sit.moving is False and sit.loop is True and sit.restart is True
    assert c.time_left == pytest.approx(3.0)
    assert c.update(2.0) is sit
    back = c.update(1.1)
    assert back.state == State.IDLE and back.animation == "idle" and back.restart is True

    # With auto_wander disabled and no sit chance, the pet re-idles without restarting.
    c = BehaviorController(rng=random.Random(3), params=_det_params(auto_wander=False, p_walk=0.0, p_sit=0.0))
    sleep_disabled = c.decision
    for _ in range(200):
        d = c.update(0.5)
        assert d.state == State.IDLE and d.animation == "idle" and d.moving is False
    assert d is not sleep_disabled
    assert d.restart is False  # re-enter idle keeps the animation looping calmly
    assert c.state == State.IDLE

    # auto_wander=True + p_walk=1 forces walking on every idle expiry, with random direction.
    c2 = BehaviorController(rng=random.Random(4), params=_det_params(auto_wander=True, p_walk=1.0))
    seen_dirs = set()
    for _ in range(30):
        c2.update(1.1)
        assert c2.state == State.WALK
        seen_dirs.add(c2.direction)
        c2.update(2.1)
        assert c2.state == State.IDLE
    assert seen_dirs == {-1, 1}


def test_behavior_sleep_after_inactivity_and_wake():
    params = _det_params(sleep_after_seconds=5.0, p_walk=0.0, p_sit=0.0, auto_wander=False)
    c = BehaviorController(rng=random.Random(5), params=params)
    assert c.update(1.1).state == State.IDLE
    assert c.inactive_seconds == pytest.approx(1.1)
    sleeping = c.update(4.0)
    assert sleeping.state == State.SLEEP and sleeping.animation == "sleep"
    assert sleeping.loop is True and sleeping.moving is False and sleeping.direction == 0 and sleeping.restart is True
    assert c.time_left == pytest.approx(2.0)
    assert c.update(1.0) is sleeping
    woke = c.update(1.1)
    assert woke.state == State.IDLE and woke.animation == "idle" and woke.restart is True
    assert c.inactive_seconds == 0.0  # fresh activity window after a natural nap
    assert c.time_left == pytest.approx(1.0)

    # Manual nap / wake via trigger() and wake().
    c.register_interaction()
    c.inactive_seconds = 50.0
    c.register_interaction()
    assert c.inactive_seconds == 0.0
    nap = c.trigger(State.SLEEP)
    assert nap.state == State.SLEEP and nap.animation == "sleep"
    awake = c.wake()
    assert awake.state == State.IDLE and awake.restart is True
    assert c.wake() is c.decision  # no-op when already awake
    # A nap triggered while walking works too.
    c.request_walk(1)
    assert c.state == State.WALK
    assert c.trigger(State.SLEEP).state == State.SLEEP


def test_behavior_jump_trigger_finish_and_safety_timeout():
    c = BehaviorController(rng=random.Random(6), params=_det_params())
    jump = c.trigger(State.JUMP)
    assert jump.state == State.JUMP and jump.animation == "jump"
    assert jump.loop is False and jump.moving is False and jump.direction == 0 and jump.restart is True
    assert c.time_left == pytest.approx(c.params.jump_safety_timeout)
    done = c.notify_animation_finished()
    assert done.state == State.IDLE and done.restart is True
    assert c.notify_animation_finished() is c.decision  # only JUMP reacts

    c.trigger(State.JUMP)
    assert c.update(1.0).state == State.JUMP
    assert c.update(0.3).state == State.IDLE  # safety timeout fallback

    # Jump from walking also returns to idle when finished.
    c.request_walk(-1)
    assert c.trigger(State.JUMP).state == State.JUMP
    assert c.notify_animation_finished().state == State.IDLE
    # Re-triggering jump produces a fresh Decision object so the player restarts.
    j1 = c.trigger(State.JUMP)
    j2 = c.trigger(State.JUMP)
    assert j2 is not j1 and j2.restart is True


def test_behavior_walk_requests_turn_around_and_auto_wander_toggle():
    c = BehaviorController(rng=random.Random(7), params=_det_params())

    right = c.request_walk(1)
    assert right.state == State.WALK and right.animation == "walk_right" and right.direction == 1
    assert c.direction == 1
    # Fresh controller for precise assertions:
    c = BehaviorController(rng=random.Random(8), params=_det_params())
    c.request_walk(1)
    left = c.turn_around()
    assert left.state == State.WALK and left.animation == "walk_left" and left.direction == -1 and left.restart is True
    back = c.turn_around()
    assert back.animation == "walk_right" and back.direction == 1 and back.restart is True

    # turn_around outside WALK is a no-op returning the cached decision.
    c.trigger(State.IDLE)
    idle_decision = c.decision
    assert c.turn_around() is idle_decision

    # request_walk with no direction picks a random direction consistently.
    for _ in range(20):
        d = c.request_walk(None)
        assert d.direction in (-1, 1)
        assert d.animation == ("walk_right" if d.direction > 0 else "walk_left")

    # Disabling auto_wander while walking immediately returns to idle.
    c.request_walk(-1)
    assert c.state == State.WALK
    off = c.set_auto_wander(False)
    assert off.state == State.IDLE and off.animation == "idle" and c.params.auto_wander is False
    assert c.set_auto_wander(False) is c.decision
    assert c.set_auto_wander(True) is c.decision
    assert c.params.auto_wander is True

    c.set_sleep_after(-5)
    assert c.params.sleep_after_seconds == 0.0
    c.set_sleep_after(12.5)
    assert c.params.sleep_after_seconds == 12.5


def test_behavior_long_simulation_invariants_and_coverage():
    params = BehaviorParams(
        idle_min=1.0, idle_max=2.0, walk_min=1.5, walk_max=2.5, sit_min=1.0, sit_max=2.0,
        sleep_min=3.0, sleep_max=5.0, sleep_after_seconds=10.0, auto_wander=True,
        p_walk=0.58, p_sit=0.20, p_sit_after_walk=0.18,
    )
    c = BehaviorController(rng=random.Random(12345), params=params)
    seen_states: set[State] = set()
    seen_animations: set[str] = set()
    seen_directions: set[int] = set()
    for _ in range(6000):  # 600 seconds at 100 ms steps
        d = c.update(0.1)
        seen_states.add(d.state)
        seen_animations.add(d.animation)
        if d.state == State.WALK:
            seen_directions.add(d.direction)
            assert d.animation == ("walk_right" if d.direction > 0 else "walk_left")
            assert d.moving is True and d.loop is True and d.restart is True
        else:
            assert d.moving is False and d.direction == 0
            if d.state == State.IDLE:
                assert d.animation == "idle" and d.loop is True
            elif d.state == State.SLEEP:
                assert d.animation == "sleep" and d.loop is True
            elif d.state == State.SIT_LOOK_UP:
                assert d.animation == "sit_look_up" and d.loop is True and d.restart is True
            else:  # pragma: no cover
                pytest.fail(f"unexpected state in autonomous simulation: {d}")
    assert seen_states == {State.IDLE, State.WALK, State.SLEEP, State.SIT_LOOK_UP}
    assert seen_animations == {"idle", "walk_right", "walk_left", "sleep", "sit_look_up"}
    assert seen_directions == {-1, 1}

    # With auto_wander off the cat never walks on its own, but can still sit and nap.
    params_off = BehaviorParams(
        idle_min=1.0, idle_max=2.0, sit_min=1.0, sit_max=2.0, sleep_min=2.0, sleep_max=3.0,
        sleep_after_seconds=8.0, auto_wander=False, p_walk=0.58, p_sit=0.30,
    )
    c_off = BehaviorController(rng=random.Random(99), params=params_off)
    states_off = set()
    for _ in range(3000):
        d = c_off.update(0.1)
        states_off.add(d.state)
        assert d.state != State.WALK
        assert "walk" not in d.animation
    assert states_off <= {State.IDLE, State.SIT_LOOK_UP, State.SLEEP}
    assert State.SIT_LOOK_UP in states_off and State.SLEEP in states_off


# =========================================================================== Movement
def test_clamp_and_clamp_anchor():
    assert clamp(5, 0, 10) == 5
    assert clamp(-5, 0, 10) == 0
    assert clamp(50, 0, 10) == 10
    assert clamp(1, 10, 0) == 10  # degenerate range returns low

    bounds = ScreenBounds(0, 1920, 0, 1080)
    assert clamp_anchor(960, 1080, bounds, 120, 280) == (960, 1080)
    assert clamp_anchor(-100, 1080, bounds, 120, 280) == (120, 1080)
    assert clamp_anchor(5000, 1080, bounds, 120, 280) == (1800, 1080)
    assert clamp_anchor(960, 0, bounds, 120, 280) == (960, 280)
    assert clamp_anchor(960, 5000, bounds, 120, 280) == (960, 1080)
    # Sprite wider/taller than the screen: centre horizontally, feet on the bottom.
    assert clamp_anchor(100, 100, bounds, 1000, 2000) == (960, 1080)
    # Zero height is allowed (clamped to bottom).
    assert clamp_anchor(10, 0, bounds, 120, 0) == (120, 0)


def test_horizontal_step():
    bounds = ScreenBounds(0, 1920, 0, 1080)
    assert horizontal_step(500, 1, 60, 1.0, bounds, 120) == (560, False)
    assert horizontal_step(500, -1, 60, 1.0, bounds, 120) == (440, False)
    assert horizontal_step(500, 1, 30, 0.5, bounds, 120) == (515, False)

    # Edge hits report the direction that hit the wall and clamp to the edge.
    assert horizontal_step(1790, 1, 60, 1.0, bounds, 120) == (1800, True)
    assert horizontal_step(1740, 1, 60, 1.0, bounds, 120) == (1800, True)
    assert horizontal_step(130, -1, 60, 1.0, bounds, 120) == (120, True)
    assert horizontal_step(180, -1, 60, 1.0, bounds, 120) == (120, True)

    # Stationary / degenerate inputs never move and never hit an edge.
    assert horizontal_step(500, 0, 60, 1.0, bounds, 120) == (500, False)
    assert horizontal_step(500, 1, 60, 0.0, bounds, 120) == (500, False)
    assert horizontal_step(500, 1, 0, 1.0, bounds, 120) == (500, False)
    assert horizontal_step(500, 1, 60, -1.0, bounds, 120) == (500, False)

    # Sprite wider than the screen: centred, treated as hitting the edge.
    narrow = ScreenBounds(0, 100, 0, 100)
    assert horizontal_step(30, 1, 60, 0.1, narrow, 100) == (50.0, True)
    assert horizontal_step(30, -1, 60, 0.1, narrow, 100) == (50.0, True)
