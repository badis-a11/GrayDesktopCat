"""In-app animation gallery: every extracted clip playing side by side."""

from __future__ import annotations

from PyQt6.QtCore import QElapsedTimer, Qt, QTimer, QUrl
from PyQt6.QtGui import QDesktopServices, QPixmap
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from src.utils.assets_loader import ANIMATION_ORDER, AnimationClip, AssetLibrary

JUMP_PAUSE_SECONDS = 0.85

_STYLESHEET = """
QDialog { background: #111827; }
QLabel#previewTitle { color: #f8fafc; font-size: 22px; font-weight: 700; }
QLabel#previewSubtitle { color: #9fb0c8; font-size: 13px; }
QFrame#clipCard { background: #1b2537; border: 1px solid #2e3b52; border-radius: 14px; }
QLabel#clipTitle { color: #f1f5f9; font-size: 16px; font-weight: 700; }
QLabel#clipMeta { color: #9fb0c8; font-size: 12px; }
QLabel#clipFooter { color: #8ea0b9; font-size: 12px; }
QLabel#clipStage {
    background-color: #cdc5dc;
    border: 1px solid #3a4860;
    border-radius: 10px;
}
QLabel#previewFooter { color: #7f91aa; font-size: 12px; }
QPushButton {
    background: #24334a; color: #e2e8f0; border: 1px solid #3a4c68;
    border-radius: 8px; padding: 7px 14px; font-weight: 600;
}
QPushButton:hover { background: #2d405c; }
"""


class _AnimatedCard(QFrame):
    """One animation card with cached, smoothly scaled frames."""

    def __init__(self, clip: AnimationClip, display_size: tuple[int, int] = (172, 200), parent=None):
        super().__init__(parent)
        self.setObjectName("clipCard")
        self.clip = clip
        self._display_size = display_size
        self._frames = [QPixmap(str(frame.path)) for frame in clip.frames]
        self._cache: dict[int, QPixmap] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        head = QHBoxLayout()
        title = QLabel(clip.display_name)
        title.setObjectName("clipTitle")
        self.meta = QLabel("")
        self.meta.setObjectName("clipMeta")
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.meta)
        layout.addLayout(head)

        self.stage = QLabel()
        self.stage.setObjectName("clipStage")
        self.stage.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.stage.setFixedSize(display_size[0] + 16, display_size[1] + 16)
        layout.addWidget(self.stage, 0, Qt.AlignmentFlag.AlignHCenter)

        footer = QLabel(
            f"{clip.frame_count} frames · {clip.fps:g} fps · "
            f"{'loop' if clip.loop else 'plays once, then pauses'} · {clip.sources_summary}"
        )
        footer.setObjectName("clipFooter")
        footer.setWordWrap(True)
        layout.addWidget(footer)
        self._last_index = -1

    def pixmap_for(self, zero_based_index: int) -> QPixmap:
        index = zero_based_index % self.clip.frame_count
        cached = self._cache.get(index)
        if cached is not None:
            return cached
        source = self._frames[index]
        if source.isNull():
            return QPixmap()
        scale = min(self._display_size[0] / max(1, source.width()), self._display_size[1] / max(1, source.height()))
        target_w = max(1, int(round(source.width() * scale)))
        target_h = max(1, int(round(source.height() * scale)))
        scaled = source.scaled(
            target_w,
            target_h,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._cache[index] = scaled
        return scaled

    def show_frame(self, zero_based_index: int) -> None:
        if zero_based_index == self._last_index:
            return
        self._last_index = zero_based_index
        self.stage.setPixmap(self.pixmap_for(zero_based_index))
        self.meta.setText(f"frame {zero_based_index + 1}/{self.clip.frame_count}")


class PreviewDialog(QDialog):
    """Non-modal gallery that plays all clips concurrently."""

    def __init__(self, library: AssetLibrary, parent=None):
        super().__init__(parent)
        self.library = library
        self.setWindowTitle("Animation Preview — GrayDesktopCat")
        self.setModal(False)
        self.setMinimumWidth(980)
        self.setStyleSheet(_STYLESHEET)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(10)

        title = QLabel("Animation Preview")
        title.setObjectName("previewTitle")
        subtitle = QLabel(
            "All six clips resolved through the same loader as the desktop pet. "
            "Canonical walk frames win whenever they exist on disk; auto-extracted fallback frames fill gaps. "
            "Static and animated preview files live in assets/images/previews/."
        )
        subtitle.setObjectName("previewSubtitle")
        subtitle.setWordWrap(True)
        root.addWidget(title)
        root.addWidget(subtitle)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        self._cards: list[_AnimatedCard] = []
        for order, name in enumerate(ANIMATION_ORDER):
            card = _AnimatedCard(library.clip(name))
            grid.addWidget(card, order // 3, order % 3)
            self._cards.append(card)
        root.addLayout(grid)

        bottom = QHBoxLayout()
        self._status = QLabel("Previews: assets/images/previews/preview_all.png · preview_all.gif · preview.html")
        self._status.setObjectName("previewFooter")
        self._toggle_button = QPushButton("Pause")
        self._toggle_button.clicked.connect(self._toggle_running)
        open_button = QPushButton("Open Previews Folder")
        open_button.clicked.connect(self._open_previews_folder)
        bottom.addWidget(self._status, 1)
        bottom.addWidget(open_button)
        bottom.addWidget(self._toggle_button)
        root.addLayout(bottom)

        self._running = True
        self._elapsed_base_ms = 0.0
        self._clock = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._on_tick)

    # ------------------------------------------------------------------ playback
    def _elapsed_ms(self) -> float:
        return self._elapsed_base_ms + (self._clock.elapsed() if self._clock.isValid() else 0.0)

    def _on_tick(self) -> None:
        time_s = self._elapsed_ms() / 1000.0
        for card in self._cards:
            clip = card.clip
            if clip.loop:
                index = int((time_s * clip.fps) % clip.frame_count)
            else:
                cycle = clip.frame_count / clip.fps + JUMP_PAUSE_SECONDS
                local = time_s % cycle
                index = min(clip.frame_count - 1, int(local * clip.fps))
            card.show_frame(index)

    def _toggle_running(self) -> None:
        if self._running:
            self._elapsed_base_ms = self._elapsed_ms()
            self._timer.stop()
            self._clock.invalidate()
            self._running = False
            self._toggle_button.setText("Resume")
        else:
            self._clock.start()
            self._timer.start()
            self._running = True
            self._toggle_button.setText("Pause")

    def _restart(self) -> None:
        self._elapsed_base_ms = 0.0
        self._clock.start()
        if self._running:
            self._timer.start()
        self._on_tick()

    def _open_previews_folder(self) -> None:
        folder = self.library.previews_dir
        if folder.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # ------------------------------------------------------------------ show/hide lifecycle
    def showEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        super().showEvent(event)
        if not self._timer.isActive():
            self._clock.start()
        if self._running:
            self._timer.start()
        self._on_tick()

    def hideEvent(self, event) -> None:  # noqa: N802
        if self._running and self._timer.isActive():
            self._elapsed_base_ms = self._elapsed_ms()
            self._clock.invalidate()
        self._timer.stop()
        super().hideEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        super().closeEvent(event)
