"""Frameless, translucent desktop window that renders the cat and handles input."""

from __future__ import annotations

from typing import Callable

from PyQt6.QtCore import QElapsedTimer, QPoint, QTimer, Qt
from PyQt6.QtGui import QGuiApplication, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication, QWidget

from src.core.movement import ScreenBounds
from src.core.pet import Pet
from src.ui.context_menu import build_context_menu

DRAG_THRESHOLD_PX = 6
MAX_TICK_MS = 120.0


class DesktopPetWindow(QWidget):
    """Visible desktop pet.

    The window is always exactly the size of the current scaled frame.  The
    pet's anchor (``pet.x``, ``pet.y``) is the horizontal centre and foot
    baseline, so the cat stays planted on its ground line while it animates,
    resizes or wanders.
    """

    def __init__(
        self,
        pet: Pet,
        config,
        open_settings_cb: Callable[[], None],
        open_preview_cb: Callable[[], None],
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.pet = pet
        self.config = config
        self._open_settings_cb = open_settings_cb
        self._open_preview_cb = open_preview_cb

        self._scale = float(config.get("pet.scale", 1.0))
        self._source_pixmap = QPixmap()
        self._scaled_pixmap = QPixmap()
        self._pixmap_key: tuple[str, int] | None = None

        self._press_global = QPoint()
        self._press_window = QPoint()
        self._pressed = False
        self._dragging = False
        self._screen_geo = None

        # Window shell
        self._apply_window_flags()
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAutoFillBackground(False)
        self.setWindowTitle("GrayDesktopCat")
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("GrayDesktopCat\nLeft-click: play  ·  Drag: move  ·  Right-click: menu")

        # Animation / behavior clock
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(33)  # ~30 Hz
        self._timer.timeout.connect(self._on_tick)
        self._clock = QElapsedTimer()

        self.pet.frameChanged.connect(self._on_frame_changed)
        self.pet.positionChanged.connect(self._on_position_changed)

        self._connect_screen()
        self._refresh_bounds()
        self._restore_position()
        self.sync_from_pet()

    # ------------------------------------------------------------------ window setup
    def _apply_window_flags(self) -> None:
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        if bool(self.config.get("pet.always_on_top", True)):
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)

    def is_always_on_top(self) -> bool:
        return bool(self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)

    def _screen(self):
        return QGuiApplication.primaryScreen()

    def _connect_screen(self) -> None:
        screen = self._screen()
        if screen is None:
            return
        signal = getattr(screen, "availableGeometryChanged", None)
        if signal is not None:
            try:
                signal.connect(self._on_screen_changed)
            except (RuntimeError, TypeError):  # pragma: no cover - platform dependent
                pass

    def _refresh_bounds(self) -> None:
        screen = self._screen()
        if screen is None:
            self._screen_geo = None
            return
        geo = screen.availableGeometry()
        self._screen_geo = geo
        self.pet.set_bounds(
            ScreenBounds(
                float(geo.left()),
                float(geo.right() + 1),
                float(geo.top()),
                float(geo.bottom() + 1),
            )
        )

    def _on_screen_changed(self, *_args) -> None:
        self._refresh_bounds()

    def _restore_position(self) -> None:
        saved = self.config.get("pet.position")
        if (
            isinstance(saved, dict)
            and isinstance(saved.get("x"), (int, float))
            and isinstance(saved.get("y"), (int, float))
        ):
            self.pet.set_position(float(saved["x"]), float(saved["y"]))
            return
        geo = self._screen_geo
        if geo is None:
            self.pet.set_position(self.pet.half_width, self.pet.display_height)
            return
        # First launch: near the right side, feet resting on the bottom of the work area.
        right_edge = float(geo.right() + 1)
        default_x = right_edge - self.pet.half_width - geo.width() * 0.08
        self.pet.set_position(default_x, float(geo.bottom() + 1))

    def _save_position(self) -> None:
        self.config.set("pet.position", {"x": round(self.pet.x, 1), "y": round(self.pet.y, 1)}, save=False)
        try:
            self.config.save()
        except OSError:  # pragma: no cover - read-only config location
            pass

    # ------------------------------------------------------------------ rendering
    def sync_from_pet(self) -> None:
        """Force the widget to mirror the pet's current frame and position."""
        self._load_frame(self.pet.clip_name, self.pet.frame_index, force=True)
        self._reposition()

    def _on_frame_changed(self, clip_name: str, frame_index: int) -> None:
        self._load_frame(clip_name, frame_index)

    def _on_position_changed(self, *_args) -> None:
        self._reposition()

    def _load_frame(self, clip_name: str, frame_index: int, *, force: bool = False) -> None:
        key = (clip_name, frame_index)
        if not force and key == self._pixmap_key:
            return
        try:
            ref = self.pet.library.clip(clip_name).frame(frame_index)
        except Exception:  # pragma: no cover - defensive; signals come from the pet
            return
        pixmap = QPixmap(str(ref.path))
        if pixmap.isNull():
            return
        self._pixmap_key = key
        self._source_pixmap = pixmap
        self._rescale_source()

    def _rescale_source(self) -> None:
        if self._source_pixmap.isNull():
            return
        target_w = max(1, int(round(self._source_pixmap.width() * self._scale)))
        target_h = max(1, int(round(self._source_pixmap.height() * self._scale)))
        self._scaled_pixmap = self._source_pixmap.scaled(
            target_w,
            target_h,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.setFixedSize(self._scaled_pixmap.size())
        self._reposition()
        self.update()

    def _reposition(self) -> None:
        if self._scaled_pixmap.isNull():
            return
        width, height = self.width(), self.height()
        left = int(round(self.pet.x - width / 2.0))
        top = int(round(self.pet.y - height))
        target = QPoint(left, top)
        if self.pos() != target:
            self.move(target)

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        if not self._scaled_pixmap.isNull():
            painter.drawPixmap(0, 0, self._scaled_pixmap)
        painter.end()

    # ------------------------------------------------------------------ clock
    def start(self) -> None:
        self._clock.start()
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def _on_tick(self) -> None:
        if not self._clock.isValid():
            self._clock.start()
            return
        dt_ms = float(self._clock.restart())
        if dt_ms <= 0:
            return
        self.pet.tick(min(dt_ms, MAX_TICK_MS))

    # ------------------------------------------------------------------ mouse input
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self._dragging = False
            self._press_global = event.globalPosition().toPoint()
            self._press_window = self.pos()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if not self._pressed:
            super().mouseMoveEvent(event)
            return
        delta = event.globalPosition().toPoint() - self._press_global
        if not self._dragging and delta.manhattanLength() >= DRAG_THRESHOLD_PX:
            self._dragging = True
            self.pet.begin_drag()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        if self._dragging:
            target = self._press_window + delta
            width, height = self.width(), self.height()
            # Pet.set_position clamps to the available screen area and emits positionChanged.
            self.pet.set_position(target.x() + width / 2.0, target.y() + height)
        event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._pressed:
            was_dragging = self._dragging
            self._pressed = False
            self._dragging = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            if was_dragging:
                self.pet.end_drag()
                self._save_position()
            else:
                self.pet.poke()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        menu = build_context_menu(
            self,
            self.pet,
            self._open_preview_cb,
            self._open_settings_cb,
            self.quit_app,
        )
        menu.exec(event.globalPos())
        event.accept()

    # ------------------------------------------------------------------ settings / lifecycle
    def apply_settings(self) -> None:
        """Apply values from ``config`` live (called after the settings dialog saves)."""
        scale = float(self.config.get("pet.scale", 1.0))
        if abs(scale - self._scale) > 1e-9:
            self._scale = scale
            self.pet.set_scale(scale)
            self._rescale_source()

        self.pet.set_fps_scale(float(self.config.get("behavior.fps_scale", 1.0)))
        self.pet.set_walk_speed(float(self.config.get("behavior.walk_speed", 60)))
        self.pet.set_sleep_after(float(self.config.get("behavior.sleep_after_seconds", 45)))
        self.pet.set_auto_wander(bool(self.config.get("behavior.auto_wander", True)))

        want_on_top = bool(self.config.get("pet.always_on_top", True))
        if want_on_top != self.is_always_on_top():
            was_visible = self.isVisible()
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, want_on_top)
            if was_visible:
                self.show()
                self.raise_()
        self._reposition()
        self.update()

    def show_pet(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()
        self._reposition()
        if not self._timer.isActive():
            self.start()

    def hide_pet(self) -> None:
        self.hide()

    def quit_app(self) -> None:
        self.stop()
        self._save_position()
        app = QApplication.instance()
        if app is not None:
            app.quit()
