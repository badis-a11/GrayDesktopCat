"""Right-click context menu for the desktop pet."""

from __future__ import annotations

from typing import Callable

from PyQt6.QtWidgets import QMenu, QWidget

from src.core.behavior import State
from src.core.pet import Pet


def build_context_menu(
    parent: QWidget,
    pet: Pet,
    open_preview: Callable[[], None],
    open_settings: Callable[[], None],
    quit_app: Callable[[], None],
) -> QMenu:
    """Create a fresh, state-aware menu every time it is opened."""
    menu = QMenu(parent)

    title = menu.addAction("GrayDesktopCat")
    title.setEnabled(False)
    menu.addSeparator()

    if pet.state == State.SLEEP:
        wake = menu.addAction("Wake Up")
        wake.triggered.connect(lambda _checked=False: pet.wake_up())
    else:
        nap = menu.addAction("Take a Nap")
        nap.triggered.connect(lambda _checked=False: pet.take_nap())

    play = menu.addAction("Play (Jump)")
    play.setToolTip("Left-clicking the cat does the same")
    play.triggered.connect(lambda _checked=False: pet.poke())

    sit = menu.addAction("Sit && Look Up")
    sit.triggered.connect(lambda _checked=False: pet.sit_and_look_up())

    menu.addSeparator()

    walk_left = menu.addAction("Walk Left")
    walk_left.triggered.connect(lambda _checked=False: pet.request_walk(-1))

    walk_right = menu.addAction("Walk Right")
    walk_right.triggered.connect(lambda _checked=False: pet.request_walk(1))

    menu.addSeparator()

    preview = menu.addAction("Preview Animations…")
    preview.triggered.connect(lambda _checked=False: open_preview())

    settings = menu.addAction("Settings…")
    settings.triggered.connect(lambda _checked=False: open_settings())

    menu.addSeparator()

    quit_action = menu.addAction("Quit")
    quit_action.triggered.connect(lambda _checked=False: quit_app())

    return menu
