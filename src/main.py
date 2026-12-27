#!/usr/bin/env python3
"""GrayDesktopCat — a gray-and-white desktop pet cat.

Usage::

    python src/main.py                 # launch the desktop pet
    python src/main.py --preview       # open the animation gallery window only
    python src/main.py --check         # validate assets without opening a window
    python src/main.py --quit          # ask a running instance to exit cleanly

If the extracted animation assets are missing, run ``python scripts/extract_sprites.py``
first (it is non-destructive and never overwrites existing canonical walk frames).

Only one instance runs per desktop session: launching again brings the existing
pet to the front instead of creating a second cat.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Iterable

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

APP_VERSION = "1.0.0"
#: Windows taskbar/notification identity (must be set before QApplication exists).
APP_USER_MODEL_ID = "GrayDesktopCat.DesktopPet.1"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="GrayDesktopCat",
        description="A gray-and-white cat that lives on your desktop: wanders, naps, plays and looks up.",
    )
    parser.add_argument("--preview", action="store_true", help="open the animation preview gallery and exit when closed")
    parser.add_argument("--check", action="store_true", help="validate animation assets and print a summary, then exit")
    parser.add_argument(
        "--quit",
        action="store_true",
        help="ask a running GrayDesktopCat instance to save its position and exit (used by the installer)",
    )
    parser.add_argument("--version", action="version", version=f"GrayDesktopCat {APP_VERSION}")
    return parser


def run_check() -> int:
    """Headless asset validation (no Qt / display required)."""
    from src.utils.assets_loader import AssetError, load_library

    try:
        library = load_library()
    except AssetError as exc:
        print(f"Asset check failed: {exc}", file=sys.stderr)
        return 2
    print(library.summary())
    issues = library.validate()
    if issues:
        print("\nValidation issues:")
        for issue in issues:
            print(f"  - {issue}")
        return 1
    print("\nAll animation assets are present and valid.")
    return 0


def _set_windows_app_user_model_id() -> None:
    """Give the process a stable Windows taskbar identity (no-op elsewhere)."""
    if sys.platform != "win32":
        return
    try:  # pragma: no cover - Windows only
        import ctypes

        setter = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        setter.argtypes = [ctypes.c_wchar_p]
        setter.restype = ctypes.c_long
        setter(APP_USER_MODEL_ID)
    except Exception:
        pass


def main(argv: Iterable[str] | None = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    if args.check:
        return run_check()

    if args.quit:
        # The installer/uninstaller calls this before replacing files.  It must
        # never open a window: notify the running instance (if any) and leave.
        from PyQt6.QtCore import QCoreApplication

        from src.utils.single_instance import MESSAGE_QUIT, notify_running_instance

        _app = QCoreApplication.instance() or QCoreApplication(sys.argv[:1])
        notify_running_instance(MESSAGE_QUIT)
        return 0

    _set_windows_app_user_model_id()

    # Qt is imported lazily so --check / --version work on machines without a display.
    from PyQt6.QtGui import QIcon
    from PyQt6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

    from src.utils.assets_loader import AssetError, load_library
    from src.utils.config import Config, is_frozen, project_root
    from src.utils.single_instance import (
        MESSAGE_QUIT,
        MESSAGE_SHOW,
        SingleInstanceGuard,
        notify_running_instance,
    )

    app = QApplication(sys.argv[:1])
    app.setApplicationName("GrayDesktopCat")
    app.setApplicationDisplayName("GrayDesktopCat")
    app.setOrganizationName("GrayDesktopCat")
    app.setQuitOnLastWindowClosed(False)

    # Single instance: a second launch wakes the existing pet and exits instead
    # of placing another cat on the desktop.
    guard = SingleInstanceGuard()
    if not guard.listen():
        if notify_running_instance(MESSAGE_SHOW):
            return 0
        # No instance answered: the socket is stale (e.g. after a crash). Clear it.
        if not guard.reset_and_listen():
            print("GrayDesktopCat: single-instance guard unavailable; continuing.", file=sys.stderr)

    try:
        root = project_root()
        icon_path = root / "assets" / "icons" / "cat.ico"
        icon = QIcon(str(icon_path)) if icon_path.is_file() and icon_path.stat().st_size > 0 else QIcon()
        if not icon.isNull():
            app.setWindowIcon(icon)

        config = Config()
        if config.load_error:
            print(f"Settings warning: {config.load_error}", file=sys.stderr)

        try:
            library = load_library()
        except AssetError as exc:
            print(f"Animation assets unavailable: {exc}", file=sys.stderr)
            if is_frozen():
                hint = "The installation appears to be incomplete. Please reinstall GrayDesktopCat."
            else:
                hint = "Run:\n  python scripts/extract_sprites.py"
            QMessageBox.critical(
                None,
                "GrayDesktopCat — animation assets missing",
                f"{exc}\n\n{hint}",
            )
            return 2

        if args.preview:
            from src.ui.preview_dialog import PreviewDialog

            dialog = PreviewDialog(library)

            def on_preview_message(message: str) -> None:
                command = message.strip().upper()
                if command == MESSAGE_QUIT:
                    app.quit()
                elif command == MESSAGE_SHOW:
                    dialog.show()
                    dialog.raise_()
                    dialog.activateWindow()

            guard.messageReceived.connect(on_preview_message)
            dialog.show()
            return int(app.exec())

        from src.core.pet import Pet
        from src.ui.desktop_widget import DesktopPetWindow
        from src.ui.preview_dialog import PreviewDialog
        from src.ui.settings import SettingsDialog

        pet = Pet(library=library, config=config)
        state: dict[str, object] = {"preview": None, "window": None}

        def open_preview() -> None:
            dialog = state["preview"]
            if dialog is None:
                dialog = PreviewDialog(library, parent=state["window"])  # type: ignore[arg-type]
                state["preview"] = dialog
            dialog.show()  # type: ignore[union-attr]
            dialog.raise_()  # type: ignore[union-attr]
            dialog.activateWindow()  # type: ignore[union-attr]

        def open_settings() -> None:
            window = state["window"]
            dialog = SettingsDialog(config, on_apply=window.apply_settings, parent=window)  # type: ignore[union-attr]
            dialog.exec()

        window = DesktopPetWindow(pet, config, open_settings_cb=open_settings, open_preview_cb=open_preview)
        state["window"] = window

        def on_instance_message(message: str) -> None:
            command = message.strip().upper()
            if command == MESSAGE_QUIT:
                window.quit_app()
            elif command == MESSAGE_SHOW:
                window.show_pet()

        guard.messageReceived.connect(on_instance_message)

        window.show()
        window.start()

        tray: QSystemTrayIcon | None = None
        if bool(config.get("ui.show_tray_icon", True)) and QSystemTrayIcon.isSystemTrayAvailable():
            tray = QSystemTrayIcon(icon if not icon.isNull() else window.windowIcon(), app)
            tray.setToolTip("GrayDesktopCat — click to show or hide")
            tray_menu = QMenu()
            show_action = tray_menu.addAction("Show Pet")
            show_action.triggered.connect(lambda _checked=False: window.show_pet())
            hide_action = tray_menu.addAction("Hide Pet")
            hide_action.triggered.connect(lambda _checked=False: window.hide_pet())
            tray_menu.addSeparator()
            preview_action = tray_menu.addAction("Preview Animations…")
            preview_action.triggered.connect(lambda _checked=False: open_preview())
            settings_action = tray_menu.addAction("Settings…")
            settings_action.triggered.connect(lambda _checked=False: open_settings())
            tray_menu.addSeparator()
            quit_action = tray_menu.addAction("Quit")
            quit_action.triggered.connect(lambda _checked=False: window.quit_app())
            tray.setContextMenu(tray_menu)

            def on_tray_activated(reason: QSystemTrayIcon.ActivationReason) -> None:
                if reason == QSystemTrayIcon.ActivationReason.Trigger:
                    if window.isVisible():
                        window.hide_pet()
                    else:
                        window.show_pet()

            tray.activated.connect(on_tray_activated)
            tray.show()

        return int(app.exec())
    finally:
        guard.close()


if __name__ == "__main__":
    raise SystemExit(main())
