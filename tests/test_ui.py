"""Headless Qt tests: Pet controller, pet window, context menu, settings, preview gallery."""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

pytest.importorskip("PyQt6")

from PIL import Image
from PyQt6.QtCore import QEvent, QPoint, QPointF, QSize, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication, QDialog, QLabel

from src.core.behavior import State
from src.core.movement import ScreenBounds
from src.core.pet import Pet
from src.ui.context_menu import build_context_menu
from src.ui.desktop_widget import DesktopPetWindow
from src.ui.preview_dialog import JUMP_PAUSE_SECONDS, PreviewDialog
from src.ui.settings import SettingsDialog
from src.utils.assets_loader import ANIMATION_ORDER, DISPLAY_NAMES
from src.utils.config import DEFAULT_SETTINGS, Config

BOUNDS = ScreenBounds(0.0, 1920.0, 0.0, 1080.0)


# =========================================================================== fixtures/helpers
@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app
    app.processEvents()


def _make_pet(library, tmp_path: Path, *, seed: int = 7, settings: dict | None = None) -> Pet:
    cfg_path = tmp_path / "settings.json"
    if settings is not None:
        cfg_path.write_text(json.dumps(settings), encoding="utf-8")
    cfg = Config(cfg_path)
    return Pet(library=library, config=cfg, rng=random.Random(seed))


@pytest.fixture()
def simple_pet(qapp, library, tmp_path):
    return _make_pet(library, tmp_path)


@pytest.fixture()
def bundle(qapp, library, tmp_path):
    cfg = Config(tmp_path / "settings.json")
    pet = Pet(library=library, config=cfg, rng=random.Random(7))
    events = {"settings": 0, "preview": 0}
    win = DesktopPetWindow(
        pet,
        cfg,
        open_settings_cb=lambda: events.__setitem__("settings", events["settings"] + 1),
        open_preview_cb=lambda: events.__setitem__("preview", events["preview"] + 1),
    )
    yield pet, win, cfg, events
    win.stop()
    win.close()
    qapp.processEvents()


def _send_mouse(qapp, widget, kind, local, global_pos, buttons):
    event = QMouseEvent(
        kind,
        QPointF(*local),
        QPointF(*global_pos),
        Qt.MouseButton.LeftButton,
        buttons,
        Qt.KeyboardModifier.NoModifier,
    )
    qapp.sendEvent(widget, event)
    qapp.processEvents()


# =========================================================================== Pet controller
def test_pet_initial_state(simple_pet):
    pet = simple_pet
    assert pet.clip_name == "idle"
    assert pet.state == State.IDLE
    assert pet.frame_index == 0
    assert pet.display_size == (240, 280)
    assert pet.half_width == 120.0 and pet.display_height == 280.0
    assert pet.suspended is False
    assert pet.current_clip().name == "idle"
    assert pet.current_frame().path.is_file()
    assert pet.frame_ref("idle", 7).index == 3  # wraps 5-frame clip
    assert pet.frame_ref("walk_right", 8).index == 1
    assert pet.scale == 1.0 and pet.speed == 60.0


def test_pet_walk_animates_all_frames_and_moves(simple_pet):
    pet = simple_pet
    pet.set_bounds(BOUNDS)
    pet.set_position(500, 1000)
    pet.set_sleep_after(0)
    frames: list[tuple[str, int]] = []
    clips: list[str] = []
    moves: list[tuple[float, float]] = []
    pet.frameChanged.connect(lambda c, i: frames.append((c, i)))
    pet.clipChanged.connect(clips.append)
    pet.positionChanged.connect(lambda x, y: moves.append((x, y)))

    pet.request_walk(1)
    assert pet.clip_name == "walk_right" and pet.state == State.WALK
    assert frames[-1] == ("walk_right", 0)
    moves.clear()
    for _ in range(20):
        pet.tick(50)  # 1.0 s at 10 fps
    # Regression: the looping clip must keep cycling frames, not stick on frame 0.
    assert {i for c, i in frames if c == "walk_right"} == set(range(8))
    assert pet.clip_name == "walk_right" and pet.frame_index == 2
    assert pet.x == pytest.approx(560.0)
    assert len(moves) >= 18 and all(y == 1000.0 for _, y in moves)
    assert pet.frame_index == 2

    # Invalid tick values are ignored.
    x_before = pet.x
    pet.tick(0)
    pet.tick(-50)
    assert pet.x == x_before
    assert "walk_right" in clips


def test_pet_walk_turns_around_at_screen_edges(simple_pet):
    pet = simple_pet
    pet.set_bounds(ScreenBounds(0, 1000, 0, 800))
    pet.set_position(878, 700)
    pet.set_sleep_after(0)
    pet.set_auto_wander(False)
    clips: list[str] = []
    pet.clipChanged.connect(clips.append)

    pet.request_walk(1)
    assert pet.clip_name == "walk_right" and pet.state == State.WALK
    pet.tick(100)  # 878 + 6 = 884 > 880 -> clamp to the edge and flip
    assert pet.x == pytest.approx(880.0)
    assert pet.clip_name == "walk_left" and pet.state == State.WALK
    assert pet.frame_index == 0
    assert "walk_left" in clips

    pet.tick(100)
    assert pet.x == pytest.approx(874.0)
    assert pet.clip_name == "walk_left" and pet.frame_index == 1

    # Now hit the left edge: 126 - 6 = 120 -> flip back to the right.
    pet.set_position(126, 700)
    pet.tick(100)
    assert pet.x == pytest.approx(120.0)
    assert pet.clip_name == "walk_right" and pet.state == State.WALK
    pet.tick(100)
    assert pet.x == pytest.approx(126.0)
    assert clips[-2:] == ["walk_left", "walk_right"] or "walk_right" in clips[-2:]


def test_pet_poke_jump_plays_once_and_returns_to_idle(simple_pet):
    pet = simple_pet
    pet.set_bounds(BOUNDS)
    pet.set_position(500, 1000)
    pet.set_sleep_after(0)
    pet.set_auto_wander(False)
    frames: list[tuple[str, int]] = []
    clips: list[str] = []
    states: list[str] = []
    pet.frameChanged.connect(lambda c, i: frames.append((c, i)))
    pet.clipChanged.connect(clips.append)
    pet.stateChanged.connect(states.append)

    pet.poke()
    assert pet.clip_name == "jump" and pet.state == State.JUMP and pet.frame_index == 0
    assert pet.decision.loop is False and pet.decision.moving is False
    for _ in range(40):
        pet.tick(33)  # 1.32 s
    assert pet.state == State.IDLE and pet.clip_name == "idle"
    assert pet.x == pytest.approx(500.0) and pet.y == pytest.approx(1000.0)
    assert {i for c, i in frames if c == "jump"} == set(range(6))
    assert "jump" in clips and "idle" in clips and clips[-1] == "idle"
    assert "jump" in states and states[-1] == "idle"

    # Poking again mid-jump restarts the clip from frame 0.
    pet.poke()
    pet.tick(200)
    assert pet.clip_name == "jump" and pet.frame_index == 1
    pet.poke()
    assert pet.clip_name == "jump" and pet.frame_index == 0
    pet.tick(33)


def test_pet_nap_sit_and_wake_actions(simple_pet):
    pet = simple_pet
    pet.set_bounds(BOUNDS)
    pet.set_position(500, 1000)
    clips: list[str] = []
    states: list[str] = []
    pet.clipChanged.connect(clips.append)
    pet.stateChanged.connect(states.append)

    pet.sit_and_look_up()
    assert pet.clip_name == "sit_look_up" and pet.state == State.SIT_LOOK_UP and pet.frame_index == 0
    pet.tick(400)  # 3 fps -> next frame
    assert pet.frame_index == 1

    pet.take_nap()
    assert pet.clip_name == "sleep" and pet.state == State.SLEEP and pet.frame_index == 0
    pet.tick(500)  # 2.5 fps -> next frame
    assert pet.frame_index == 1

    pet.wake_up()
    assert pet.clip_name == "idle" and pet.state == State.IDLE and pet.frame_index == 0
    pet.wake_up()  # no-op when already awake
    assert pet.state == State.IDLE

    pet.request_walk(-1)
    assert pet.clip_name == "walk_left" and pet.state == State.WALK
    pet.sit_and_look_up()
    assert pet.clip_name == "sit_look_up" and pet.state == State.SIT_LOOK_UP
    assert states == ["sit_look_up", "sleep", "idle", "walk", "sit_look_up"]
    assert clips == ["sit_look_up", "sleep", "idle", "walk_left", "sit_look_up"]


def test_pet_drag_suspends_and_resumes(simple_pet):
    pet = simple_pet
    pet.set_bounds(BOUNDS)
    pet.set_position(500, 1000)
    pet.set_sleep_after(0)
    pet.request_walk(1)
    pet.tick(50)
    assert pet.x == pytest.approx(503.0)

    pet.begin_drag()
    assert pet.suspended is True
    assert pet.clip_name == "idle" and pet.state == State.IDLE and pet.frame_index == 0
    x_held = pet.x
    # User actions are ignored while being carried.
    pet.poke()
    pet.request_walk(1)
    pet.sit_and_look_up()
    pet.take_nap()
    pet.wake_up()
    assert pet.suspended is True and pet.clip_name == "idle" and pet.state == State.IDLE
    # Ticking does not move the pet, only breathes through the idle clip.
    pet.tick(400)
    assert pet.x == x_held
    assert pet.frame_index == 1
    # Dragging physically moves the pet through set_position.
    pet.set_position(640, 900)
    assert pet.x == pytest.approx(640.0) and pet.y == pytest.approx(900.0)

    pet.end_drag()
    assert pet.suspended is False
    assert pet.state == State.IDLE and pet.clip_name == "idle" and pet.frame_index == 0
    pet.tick(50)
    assert pet.x == pytest.approx(640.0) and pet.y == pytest.approx(900.0)

    # Idempotent guards.
    pet.end_drag()
    pet.begin_drag()
    pet.begin_drag()
    assert pet.suspended is True
    pet.end_drag()
    assert pet.suspended is False


def test_pet_scale_bounds_and_live_setters(simple_pet):
    pet = simple_pet
    pet.set_bounds(BOUNDS)
    pet.set_position(500, 1000)

    pet.set_scale(1.5)
    assert pet.display_size == (360, 420)
    assert pet.half_width == 180.0 and pet.display_height == 420.0
    assert (pet.x, pet.y) == (500.0, 1000.0)

    pet.set_position(10, 50)
    assert (pet.x, pet.y) == (180.0, 420.0)
    pet.set_position(5000, 5000)
    assert (pet.x, pet.y) == (1740.0, 1080.0)

    # Shrinking the available screen clamps immediately; oversized sprites centre.
    pet.set_bounds(ScreenBounds(0, 300, 0, 500))
    assert (pet.x, pet.y) == (150.0, 500.0)

    pet.set_scale(0.5)
    assert pet.display_size == (120, 140) and pet.half_width == 60.0
    pet.set_bounds(ScreenBounds(0, 800, 0, 600))
    assert (pet.x, pet.y) == (150.0, 500.0)

    pet.set_walk_speed(120)
    assert pet.speed == 120.0
    pet.set_walk_speed(-10)
    assert pet.speed == 1.0
    pet.set_fps_scale(2.0)
    assert pet.player.fps_scale == 2.0
    pet.set_sleep_after(20)
    assert pet.behavior.params.sleep_after_seconds == 20.0

    # Disabling auto-wander stops an active walk immediately.
    pet.request_walk(1)
    assert pet.clip_name == "walk_right" and pet.state == State.WALK
    pet.set_auto_wander(False)
    assert pet.behavior.params.auto_wander is False
    assert pet.clip_name == "idle" and pet.state == State.IDLE and pet.frame_index == 0


def test_pet_autonomous_wander_moves_and_stays_on_screen(simple_pet):
    pet = simple_pet
    pet.set_bounds(BOUNDS)
    pet.set_position(500, 1000)
    pet.set_sleep_after(0)
    clips: list[str] = []
    states: list[str] = []
    pet.clipChanged.connect(clips.append)
    pet.stateChanged.connect(states.append)

    for _ in range(600):  # 60 s at 100 ms steps
        pet.tick(100)
        assert 120.0 <= pet.x <= 1800.0
        assert pet.y == pytest.approx(1000.0)
    assert "idle" in clips
    assert any(c in clips for c in ("walk_left", "walk_right"))
    assert set(states) <= {"idle", "walk", "sleep", "sit_look_up"}
    assert abs(pet.x - 500.0) > 1.0  # it actually wandered


def test_pet_auto_wander_disabled_stays_put(simple_pet):
    pet = simple_pet
    pet.set_bounds(BOUNDS)
    pet.set_position(500, 1000)
    pet.set_sleep_after(0)
    pet.set_auto_wander(False)
    clips: list[str] = []
    pet.clipChanged.connect(clips.append)
    for _ in range(200):  # 20 s
        pet.tick(100)
    assert pet.x == pytest.approx(500.0) and pet.y == pytest.approx(1000.0)
    assert "walk_left" not in clips and "walk_right" not in clips
    assert set(clips) <= {"idle", "sit_look_up"}


# =========================================================================== DesktopPetWindow
def test_window_geometry_transparency_and_initial_position(bundle, qapp, tmp_path):
    pet, win, cfg, events = bundle
    assert win.windowTitle() == "GrayDesktopCat"
    assert win.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    flags = win.windowFlags()
    assert flags & Qt.WindowType.FramelessWindowHint
    assert flags & Qt.WindowType.Tool
    assert flags & Qt.WindowType.WindowStaysOnTopHint
    assert win.is_always_on_top() is True

    win.show()
    qapp.processEvents()
    # Offscreen screen is 800x800: first launch rests on the bottom edge near the right.
    geo = win._screen_geo
    assert pet.y == pytest.approx(float(geo.bottom() + 1))
    assert pet.x == pytest.approx(float(geo.right() + 1) - 120 - geo.width() * 0.08)
    assert win.size() == QSize(240, 280)
    assert win.pos() == QPoint(round(pet.x - 120), round(pet.y - 280))

    grab_path = tmp_path / "grab.png"
    assert win.grab().save(str(grab_path))
    with Image.open(grab_path) as image:
        rgba = image.convert("RGBA")
        assert rgba.size == (240, 280)
        alpha = rgba.getchannel("A")
        assert alpha.getpixel((0, 0)) == 0
        assert alpha.getpixel((239, 0)) == 0
        # The cat is drawn on the shared baseline (row 267) and nothing below it.
        bbox = alpha.getbbox()
        assert bbox is not None
        assert bbox[3] == 268  # bottom-most opaque row is 267
        assert bbox[2] - bbox[0] > 100 and (268 - bbox[1]) > 120
        assert plus_alpha_count(alpha) > 2000

    # Window tracks pet position changes.
    pet.set_position(400, 500)
    qapp.processEvents()
    assert win.pos() == QPoint(280, 220)


def plus_alpha_count(alpha_channel) -> int:
    histogram = alpha_channel.histogram()
    return sum(histogram[1:])


def test_window_click_plays_jump_and_drag_moves_and_saves(bundle, qapp, tmp_path):
    pet, win, cfg, events = bundle
    win.show()
    qapp.processEvents()
    pet.set_sleep_after(0)
    pet.set_auto_wander(False)
    pet.set_position(400, 500)
    qapp.processEvents()
    win.sync_from_pet()
    qapp.processEvents()
    assert win.pos() == QPoint(280, 220)
    assert win.size() == QSize(240, 280)

    # --- simple left click (no movement beyond threshold) -> poke -> Jump
    origin = win.pos()
    press_local = (120, 140)
    press_global = (origin.x() + press_local[0], origin.y() + press_local[1])
    _send_mouse(qapp, win, QEvent.Type.MouseButtonPress, press_local, press_global, Qt.MouseButton.LeftButton)
    _send_mouse(qapp, win, QEvent.Type.MouseButtonRelease, press_local, press_global, Qt.MouseButton.NoButton)
    assert pet.clip_name == "jump" and pet.state == State.JUMP and pet.frame_index == 0
    assert pet.suspended is False
    assert win.pos() == origin  # a click does not move the window
    for _ in range(40):
        pet.tick(33)
    assert pet.state == State.IDLE and pet.clip_name == "idle"

    # --- drag: press, move beyond threshold, carry, release
    pet.set_position(400, 500)
    qapp.processEvents()
    assert win.pos() == QPoint(280, 220)
    origin = win.pos()
    press_local = (120, 140)
    g0 = (origin.x() + 120, origin.y() + 140)  # (400, 360)
    _send_mouse(qapp, win, QEvent.Type.MouseButtonPress, press_local, g0, Qt.MouseButton.LeftButton)
    assert pet.suspended is False

    # Small jitter below threshold (manhattan length 4) does not start a drag.
    _send_mouse(qapp, win, QEvent.Type.MouseMove, (122, 142), (g0[0] + 2, g0[1] + 2), Qt.MouseButton.LeftButton)
    assert pet.suspended is False and win.pos() == origin

    # Move by (+40, -20): drag starts, pet is carried, window follows, pet is calmed.
    _send_mouse(qapp, win, QEvent.Type.MouseMove, (160, 120), (g0[0] + 40, g0[1] - 20), Qt.MouseButton.LeftButton)
    assert pet.suspended is True
    assert pet.clip_name == "idle" and pet.state == State.IDLE
    assert win.cursor().shape() == Qt.CursorShape.ClosedHandCursor
    assert (pet.x, pet.y) == (pytest.approx(440.0), pytest.approx(480.0))
    assert win.pos() == QPoint(320, 200)

    # Second move by (+80, -40) total, relative to the press point.
    _send_mouse(qapp, win, QEvent.Type.MouseMove, (200, 100), (g0[0] + 80, g0[1] - 40), Qt.MouseButton.LeftButton)
    assert (pet.x, pet.y) == (pytest.approx(480.0), pytest.approx(460.0))
    assert win.pos() == QPoint(360, 180)

    # Release: drag ends, position is persisted to the config file.
    _send_mouse(qapp, win, QEvent.Type.MouseButtonRelease, (200, 100), (g0[0] + 80, g0[1] - 40), Qt.MouseButton.NoButton)
    assert pet.suspended is False and pet.state == State.IDLE and pet.clip_name == "idle"
    assert win.cursor().shape() == Qt.CursorShape.OpenHandCursor
    saved = json.loads(cfg.path.read_text(encoding="utf-8"))
    assert saved["pet"]["position"] == {"x": 480.0, "y": 460.0}
    assert events == {"settings": 0, "preview": 0}


def test_window_restores_saved_position(qapp, library, tmp_path):
    cfg = Config(tmp_path / "settings.json")
    cfg.set("pet.position", {"x": 300, "y": 420}, save=True)
    pet = Pet(library=library, config=cfg, rng=random.Random(1))
    win = DesktopPetWindow(pet, cfg, open_settings_cb=lambda: None, open_preview_cb=lambda: None)
    try:
        assert (pet.x, pet.y) == (300.0, 420.0)
        assert win.pos() == QPoint(300 - 120, 420 - 280)
        assert win.size() == QSize(240, 280)
    finally:
        win.stop()
        win.close()
        qapp.processEvents()


def test_window_invalid_saved_position_falls_back_to_default(qapp, library, tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"pet": {"position": {"x": "nope", "y": 5}}}), encoding="utf-8")
    cfg = Config(path)
    assert cfg.get("pet.position") is None
    pet = Pet(library=library, config=cfg, rng=random.Random(1))
    win = DesktopPetWindow(pet, cfg, open_settings_cb=lambda: None, open_preview_cb=lambda: None)
    try:
        geo = win._screen_geo
        assert pet.y == pytest.approx(float(geo.bottom() + 1))
        assert 120.0 <= pet.x <= geo.width() - 120.0
    finally:
        win.stop()
        win.close()
        qapp.processEvents()


# =========================================================================== context menu
def test_context_menu_actions_and_state_awareness(bundle):
    pet, win, cfg, events = bundle
    calls = {"preview": 0, "settings": 0, "quit": 0}
    pet.set_bounds(BOUNDS)
    pet.set_position(500, 1000)

    def actions(menu):
        return {a.text(): a for a in menu.actions() if a.text()}

    menu = build_context_menu(
        win, pet,
        lambda: calls.__setitem__("preview", calls["preview"] + 1),
        lambda: calls.__setitem__("settings", calls["settings"] + 1),
        lambda: calls.__setitem__("quit", calls["quit"] + 1),
    )
    by_text = actions(menu)
    assert set(by_text) == {
        "GrayDesktopCat", "Take a Nap", "Play (Jump)", "Sit && Look Up",
        "Walk Left", "Walk Right", "Preview Animations…", "Settings…", "Quit",
    }
    assert by_text["GrayDesktopCat"].isEnabled() is False
    assert any(a.isSeparator() for a in menu.actions())

    by_text["Play (Jump)"].trigger()
    assert pet.clip_name == "jump" and pet.state == State.JUMP
    by_text["Sit && Look Up"].trigger()
    assert pet.clip_name == "sit_look_up" and pet.state == State.SIT_LOOK_UP
    by_text["Walk Left"].trigger()
    assert pet.clip_name == "walk_left" and pet.state == State.WALK
    by_text["Walk Right"].trigger()
    assert pet.clip_name == "walk_right" and pet.state == State.WALK

    # While sleeping the menu offers Wake Up instead of Take a Nap.
    by_text["Take a Nap"].trigger()
    assert pet.clip_name == "sleep" and pet.state == State.SLEEP
    sleeping_menu = build_context_menu(win, pet, lambda: None, lambda: None, lambda: None)
    sleeping_actions = actions(sleeping_menu)
    assert "Wake Up" in sleeping_actions and "Take a Nap" not in sleeping_actions
    sleeping_actions["Wake Up"].trigger()
    assert pet.clip_name == "idle" and pet.state == State.IDLE

    by_text["Preview Animations…"].trigger()
    by_text["Settings…"].trigger()
    by_text["Quit"].trigger()
    assert calls == {"preview": 1, "settings": 1, "quit": 1}
    assert events == {"settings": 0, "preview": 0}


def test_window_context_menu_event_opens_state_aware_menu(bundle, qapp, monkeypatch):
    """The widget builds the same menu on right-click (menu.exec patched to avoid blocking)."""
    pet, win, cfg, events = bundle
    shown: list[str] = []
    triggered = {"done": False}

    from PyQt6.QtGui import QContextMenuEvent
    from PyQt6.QtWidgets import QMenu

    def fake_exec(self, *args, **kwargs):
        texts = [a.text() for a in self.actions() if a.text()]
        shown.extend(texts)
        if not triggered["done"]:
            triggered["done"] = True
            for action in self.actions():
                if action.text() in ("Preview Animations…", "Settings…"):
                    action.trigger()
        return None

    monkeypatch.setattr(QMenu, "exec", fake_exec)
    win.show()
    qapp.processEvents()
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(120, 140), QPoint(500, 500))
    qapp.sendEvent(win, event)
    qapp.processEvents()
    assert "Take a Nap" in shown and "Preview Animations…" in shown and "Settings…" in shown
    assert events == {"settings": 1, "preview": 1}

    # The widget-level menu reflects state changes (sleeping -> Wake Up).
    shown.clear()
    pet.take_nap()
    qapp.sendEvent(win, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(120, 140), QPoint(500, 500)))
    qapp.processEvents()
    assert "Wake Up" in shown and "Take a Nap" not in shown


# =========================================================================== settings dialog
def test_settings_dialog_applies_and_saves_live(bundle, qapp):
    pet, win, cfg, events = bundle
    win.show()
    qapp.processEvents()

    dlg = SettingsDialog(cfg, on_apply=win.apply_settings, parent=win)
    assert dlg.scale_spin.value() == 1.0
    assert dlg.fps_spin.value() == 1.0
    assert dlg.walk_speed_spin.value() == 60
    assert dlg.sleep_after_spin.value() == 45
    assert dlg.auto_wander_check.isChecked() is True
    assert dlg.always_on_top_check.isChecked() is True

    dlg.scale_spin.setValue(1.25)
    dlg.fps_spin.setValue(1.5)
    dlg.walk_speed_spin.setValue(90)
    dlg.sleep_after_spin.setValue(30)
    dlg.auto_wander_check.setChecked(False)
    dlg.always_on_top_check.setChecked(False)
    dlg._on_save()
    qapp.processEvents()

    assert dlg.result() == QDialog.DialogCode.Accepted
    saved = json.loads(cfg.path.read_text(encoding="utf-8"))
    assert saved["pet"]["scale"] == 1.25
    assert saved["pet"]["always_on_top"] is False
    assert saved["behavior"] == {
        "auto_wander": False,
        "walk_speed": 90,
        "sleep_after_seconds": 30,
        "fps_scale": 1.5,
    }
    assert saved["ui"] == {"show_tray_icon": True}

    # Applied live to the pet and window.
    assert win._scale == 1.25
    assert win.size() == QSize(300, 350)
    assert win.is_always_on_top() is False
    assert win.isVisible() is True
    assert pet.scale == 1.25 and pet.display_size == (300, 350)
    assert pet.player.fps_scale == 1.5
    assert pet.speed == 90.0
    assert pet.behavior.params.sleep_after_seconds == 30.0
    assert pet.behavior.params.auto_wander is False

    # Cancel leaves config and window untouched.
    cancelled = SettingsDialog(cfg, on_apply=win.apply_settings, parent=win)
    cancelled.scale_spin.setValue(2.0)
    cancelled.always_on_top_check.setChecked(True)
    cancelled.reject()
    qapp.processEvents()
    assert cfg.get("pet.scale") == 1.25
    assert cfg.get("pet.always_on_top") is False
    assert win._scale == 1.25 and win.size() == QSize(300, 350)

    # Restore Defaults + Save returns to the shipped defaults.
    restored = SettingsDialog(cfg, on_apply=win.apply_settings, parent=win)
    restored._restore_defaults()
    assert restored.scale_spin.value() == 1.0
    assert restored.fps_spin.value() == 1.0
    assert restored.walk_speed_spin.value() == 60
    assert restored.sleep_after_spin.value() == 45
    assert restored.auto_wander_check.isChecked() is True
    assert restored.always_on_top_check.isChecked() is True
    restored._on_save()
    qapp.processEvents()
    assert json.loads(cfg.path.read_text(encoding="utf-8")) == DEFAULT_SETTINGS
    assert win._scale == 1.0 and win.size() == QSize(240, 280)
    assert win.is_always_on_top() is True and win.isVisible() is True
    assert pet.scale == 1.0 and pet.speed == 60.0 and pet.player.fps_scale == 1.0
    assert pet.behavior.params.auto_wander is True
    assert pet.behavior.params.sleep_after_seconds == 45.0


# =========================================================================== preview gallery
def test_preview_dialog_gallery(qapp, library, tmp_path, monkeypatch):
    dlg = PreviewDialog(library)
    assert len(dlg._cards) == 6
    for card, name in zip(dlg._cards, ANIMATION_ORDER):
        assert card.clip.name == name
        assert card.findChild(QLabel, "clipTitle").text() == DISPLAY_NAMES[name]
        assert card.meta.text() == ""
        assert card.clip.frame_count == library.clip(name).frame_count

    dlg.show()
    qapp.processEvents()
    assert dlg._timer.isActive() and dlg._timer.interval() == 33
    assert dlg.width() >= 980
    dlg._on_tick()
    for card in dlg._cards:
        pixmap = card.stage.pixmap()
        assert pixmap is not None and not pixmap.isNull()
        assert card.meta.text().startswith("frame ")
        assert card.stage.size() == QSize(188, 216)  # 172x200 display box + 16 padding

    # Every one of the 35 frames renders at the 172x200 display box, aspect preserved.
    for card in dlg._cards:
        for index in range(card.clip.frame_count):
            pm = card.pixmap_for(index)
            assert not pm.isNull()
            assert pm.height() == 200 and 170 <= pm.width() <= 172
            card.show_frame(index)
            assert card.meta.text() == f"frame {index + 1}/{card.clip.frame_count}"
        # Out-of-range indices wrap (modulo frame count).
        assert card.pixmap_for(card.clip.frame_count + 1).cacheKey() == card.pixmap_for(1).cacheKey()

    # Deterministic timing via monkeypatched elapsed time:
    # t = 1.0 s -> walk frames 2 (zero-based) -> label 3/8; jump frame 5 -> 6/6; idle 3 -> 4/5.
    monkeypatch.setattr(dlg, "_elapsed_ms", lambda: 1000.0)
    dlg._on_tick()
    metas = {card.clip.name: card.meta.text() for card in dlg._cards}
    assert metas["walk_right"] == "frame 3/8"
    assert metas["walk_left"] == "frame 3/8"
    assert metas["idle"] == "frame 4/5"
    assert metas["sleep"] == "frame 3/4"
    assert metas["jump"] == "frame 6/6"
    assert metas["sit_look_up"] == "frame 4/4"

    # t just after 1.6 s -> jump cycle (6/8 + pause) restarts at frame 1/6.
    cycle = 6 / 8.0 + JUMP_PAUSE_SECONDS
    monkeypatch.setattr(dlg, "_elapsed_ms", lambda: (cycle + 0.01) * 1000.0)
    dlg._on_tick()
    metas = {card.clip.name: card.meta.text() for card in dlg._cards}
    assert metas["jump"] == "frame 1/6"
    assert metas["walk_right"] == "frame 1/8"  # (1.61 * 10) % 8 = 0.1 -> frame 0
    assert metas["idle"] == "frame 5/5"  # int((1.61 * 3) % 5) = 4

    # Pause / resume / hide / show lifecycle.
    dlg._toggle_running()
    assert not dlg._timer.isActive() and dlg._toggle_button.text() == "Resume"
    dlg._toggle_running()
    assert dlg._timer.isActive() and dlg._toggle_button.text() == "Pause"
    dlg.hide()
    qapp.processEvents()
    assert not dlg._timer.isActive()
    dlg.show()
    qapp.processEvents()
    assert dlg._timer.isActive()

    grab_path = tmp_path / "preview_gallery.png"
    assert dlg.grab().save(str(grab_path))
    with Image.open(grab_path) as shot:
        assert shot.width >= 980 and shot.height >= 600
    dlg.close()
    qapp.processEvents()
    assert not dlg._timer.isActive()
