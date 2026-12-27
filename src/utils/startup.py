"""Launch-at-Windows-login integration for GrayDesktopCat.

The application and the Inno Setup installer share one per-user registry value
under ``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run``.  Writing to
``HKEY_CURRENT_USER`` needs no administrator rights, works for both per-user
(``%LOCALAPPDATA%\\Programs``) and per-machine (``Program Files``) installs and
is undone by the uninstaller.

Everything here is a safe no-op on non-Windows platforms so the Linux/macOS
source workflow keeps working unchanged.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

#: Registry key (relative to HKEY_CURRENT_USER) used by Windows for logon programs.
RUN_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
#: Name of the value; keep in sync with packaging/windows/GrayDesktopCat.iss.
RUN_VALUE_NAME = "GrayDesktopCat"


@dataclass(frozen=True)
class StartupStatus:
    """Current state of the Windows logon startup entry."""

    supported: bool
    enabled: bool
    command: str | None = None
    error: str | None = None


def is_supported() -> bool:
    """Return True when launch-at-login can be managed on this platform."""
    return sys.platform == "win32"


def _winreg():
    """Import ``winreg`` lazily so the module imports cleanly on Linux/macOS."""
    import winreg

    return winreg


def startup_command() -> str:
    """Return the command line stored in the Run registry value.

    A frozen (PyInstaller/installed) build registers its own executable.  When
    running from source on Windows, ``pythonw.exe`` is preferred so no console
    window appears at sign-in.
    """
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}"'
    launcher = Path(sys.executable)
    pythonw = launcher.with_name("pythonw.exe")
    if pythonw.is_file():
        launcher = pythonw
    entry_point = Path(__file__).resolve().parents[2] / "src" / "main.py"
    return f'"{launcher}" "{entry_point}"'


def get_status() -> StartupStatus:
    """Read the current startup registration. Never raises on Windows."""
    if not is_supported():
        return StartupStatus(supported=False, enabled=False)
    try:
        winreg = _winreg()
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_SUBKEY, 0, winreg.KEY_READ) as key:
                value, _value_type = winreg.QueryValueEx(key, RUN_VALUE_NAME)
        except FileNotFoundError:
            return StartupStatus(supported=True, enabled=False)
        return StartupStatus(supported=True, enabled=True, command=str(value))
    except OSError as exc:  # pragma: no cover - depends on a damaged registry
        return StartupStatus(supported=True, enabled=False, error=str(exc))


def is_enabled() -> bool:
    """Return True when GrayDesktopCat is registered to start at sign-in."""
    return get_status().enabled


def set_enabled(enabled: bool) -> tuple[bool, str | None]:
    """Enable or disable launch at sign-in.

    Returns ``(ok, error_message)``.  On non-Windows platforms this reports
    ``(False, "...")`` without touching anything.
    """
    if not is_supported():
        return False, "Launch at Windows startup is only available on Windows."
    try:
        winreg = _winreg()
        if enabled:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_SUBKEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, RUN_VALUE_NAME, 0, winreg.REG_SZ, startup_command())
        else:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_SUBKEY, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.DeleteValue(key, RUN_VALUE_NAME)
            except FileNotFoundError:
                pass  # already disabled
        return True, None
    except OSError as exc:  # pragma: no cover - depends on a restricted registry
        return False, str(exc)
