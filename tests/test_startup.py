"""Tests for the Windows launch-at-sign-in helper (simulated registry on any OS)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from src.utils import startup

ROOT = Path(__file__).resolve().parents[1]


class _FakeKey:
    def __init__(self, root, subkey):
        self.root = root
        self.subkey = subkey

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


class _FakeWinreg:
    HKEY_CURRENT_USER = "HKCU"
    KEY_READ = 1
    KEY_SET_VALUE = 2
    REG_SZ = 1

    def __init__(self):
        self.keys: set[tuple[str, str]] = set()
        self.values: dict[tuple[str, str, str], str] = {}

    def CreateKeyEx(self, root, subkey, reserved=0, access=0):
        self.keys.add((root, subkey))
        return _FakeKey(root, subkey)

    def OpenKey(self, root, subkey, reserved=0, access=0):
        if (root, subkey) not in self.keys:
            raise FileNotFoundError(subkey)
        return _FakeKey(root, subkey)

    def QueryValueEx(self, key, name):
        entry = (key.root, key.subkey, name)
        if entry not in self.values:
            raise FileNotFoundError(name)
        return self.values[entry], self.REG_SZ

    def SetValueEx(self, key, name, reserved, value_type, value):
        assert value_type == self.REG_SZ
        self.values[(key.root, key.subkey, name)] = value

    def DeleteValue(self, key, name):
        entry = (key.root, key.subkey, name)
        if entry not in self.values:
            raise FileNotFoundError(name)
        del self.values[entry]


def test_supported_flag_matches_platform():
    assert startup.is_supported() is (sys.platform == "win32")


def test_registry_constants_match_installer_contract():
    assert startup.RUN_SUBKEY == r"Software\Microsoft\Windows\CurrentVersion\Run"
    assert startup.RUN_VALUE_NAME == "GrayDesktopCat"


def test_non_windows_is_a_safe_noop(monkeypatch):
    monkeypatch.setattr(startup, "is_supported", lambda: False)
    assert startup.get_status() == startup.StartupStatus(supported=False, enabled=False)
    assert startup.is_enabled() is False
    ok, error = startup.set_enabled(True)
    assert ok is False and error and "Windows" in error


def test_enable_disable_roundtrip_with_simulated_registry(monkeypatch):
    fake = _FakeWinreg()
    command = '"C:\\Program Files\\GrayDesktopCat\\GrayDesktopCat.exe"'
    monkeypatch.setattr(startup, "is_supported", lambda: True)
    monkeypatch.setattr(startup, "_winreg", lambda: fake)
    monkeypatch.setattr(startup, "startup_command", lambda: command)

    assert startup.get_status() == startup.StartupStatus(supported=True, enabled=False)
    assert startup.is_enabled() is False

    assert startup.set_enabled(True) == (True, None)
    status = startup.get_status()
    assert status == startup.StartupStatus(supported=True, enabled=True, command=command)
    assert startup.is_enabled() is True
    assert fake.values[(fake.HKEY_CURRENT_USER, startup.RUN_SUBKEY, startup.RUN_VALUE_NAME)] == command

    # Enabling again simply refreshes the command (e.g. after moving the install).
    monkeypatch.setattr(startup, "startup_command", lambda: '"D:\\Apps\\GrayDesktopCat\\GrayDesktopCat.exe"')
    assert startup.set_enabled(True) == (True, None)
    assert startup.get_status().command == '"D:\\Apps\\GrayDesktopCat\\GrayDesktopCat.exe"'

    assert startup.set_enabled(False) == (True, None)
    assert startup.get_status().enabled is False
    assert startup.is_enabled() is False
    # Disabling twice is harmless.
    assert startup.set_enabled(False) == (True, None)
    assert fake.values == {}


def test_read_status_handles_missing_run_key(monkeypatch):
    fake = _FakeWinreg()  # Run key does not exist at all yet
    monkeypatch.setattr(startup, "is_supported", lambda: True)
    monkeypatch.setattr(startup, "_winreg", lambda: fake)
    assert startup.get_status() == startup.StartupStatus(supported=True, enabled=False)


def test_registry_errors_are_reported_not_raised(monkeypatch):
    class FailingWinreg(_FakeWinreg):
        def CreateKeyEx(self, root, subkey, reserved=0, access=0):
            raise PermissionError("access denied")

        def OpenKey(self, root, subkey, reserved=0, access=0):
            raise PermissionError("access denied")

    monkeypatch.setattr(startup, "is_supported", lambda: True)
    monkeypatch.setattr(startup, "_winreg", lambda: FailingWinreg())

    status = startup.get_status()
    assert status.supported is True
    assert status.enabled is False
    assert status.error == "access denied"

    ok, error = startup.set_enabled(True)
    assert ok is False and error == "access denied"


def test_startup_command_for_frozen_executable(monkeypatch, tmp_path):
    exe = tmp_path / "GrayDesktopCat.exe"
    exe.write_bytes(b"")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    assert startup.startup_command() == f'"{exe.resolve()}"'


def test_startup_command_from_source_uses_pythonw_when_present(monkeypatch, tmp_path):
    python = tmp_path / "python.exe"
    pythonw = tmp_path / "pythonw.exe"
    python.write_bytes(b"")
    pythonw.write_bytes(b"")
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.setattr(sys, "executable", str(python))

    command = startup.startup_command()
    assert command == f'"{pythonw}" "{ROOT / "src" / "main.py"}"'

    pythonw.unlink()
    command = startup.startup_command()
    assert command == f'"{python}" "{ROOT / "src" / "main.py"}"'


# =========================================================================== Settings dialog integration
@pytest.fixture
def qt_app(qt_application):
    return qt_application


def _make_settings_dialog(tmp_path, monkeypatch):
    from src.ui.settings import SettingsDialog
    from src.utils.config import Config

    applied: list[int] = []
    cfg = Config(tmp_path / "settings.json")
    dlg = SettingsDialog(cfg, on_apply=lambda: applied.append(1))
    return dlg, cfg, applied


def test_settings_startup_checkbox_hidden_and_inert_on_non_windows(tmp_path, monkeypatch, qt_app):
    calls: list[bool] = []
    monkeypatch.setattr(startup, "is_supported", lambda: False)
    monkeypatch.setattr(startup, "set_enabled", lambda enabled: (calls.append(enabled) or (True, None)))

    dlg, cfg, applied = _make_settings_dialog(tmp_path, monkeypatch)
    assert dlg.startup_check.isHidden() is True
    assert dlg.startup_check.isEnabled() is False
    assert dlg.startup_check.isChecked() is False

    # Even if the (hidden, disabled) checkbox were toggled programmatically,
    # saving must never touch the registry on non-Windows.
    dlg.startup_check.setChecked(True)
    dlg._on_save()
    assert calls == []
    assert applied == [1]
    assert json.loads(cfg.path.read_text(encoding="utf-8"))["pet"]["position"] is None


def test_settings_startup_checkbox_only_writes_when_changed(tmp_path, monkeypatch, qt_app):
    calls: list[bool] = []
    state = {"enabled": True}
    monkeypatch.setattr(startup, "is_supported", lambda: True)
    monkeypatch.setattr(
        startup,
        "get_status",
        lambda: startup.StartupStatus(supported=True, enabled=state["enabled"]),
    )

    def fake_set_enabled(enabled: bool):
        calls.append(enabled)
        state["enabled"] = enabled
        return True, None

    monkeypatch.setattr(startup, "set_enabled", fake_set_enabled)

    dlg, cfg, applied = _make_settings_dialog(tmp_path, monkeypatch)
    assert dlg.startup_check.isHidden() is False
    assert dlg.startup_check.isChecked() is True

    # Saving without touching the checkbox does not write the registry.
    dlg.scale_spin.setValue(1.25)
    dlg._on_save()
    assert calls == []
    assert applied == [1]
    from src.utils.config import Config

    assert Config(cfg.path).get("pet.scale") == 1.25

    # Unchecking writes False once.
    dlg = _make_settings_dialog(tmp_path, monkeypatch)[0]
    assert dlg.startup_check.isChecked() is True
    dlg.startup_check.setChecked(False)
    dlg._on_save()
    assert calls == [False]
    assert state["enabled"] is False

    # Re-opening shows the new state; checking writes True once.
    dlg = _make_settings_dialog(tmp_path, monkeypatch)[0]
    assert dlg.startup_check.isChecked() is False
    dlg.startup_check.setChecked(True)
    dlg._on_save()
    assert calls == [False, True]
    assert state["enabled"] is True


def test_settings_startup_failure_is_reported_without_blocking_save(tmp_path, monkeypatch, qt_app):
    warnings: list[tuple[str, str]] = []
    monkeypatch.setattr(startup, "is_supported", lambda: True)
    monkeypatch.setattr(startup, "get_status", lambda: startup.StartupStatus(supported=True, enabled=False))
    monkeypatch.setattr(startup, "set_enabled", lambda enabled: (False, "access denied"))
    from PyQt6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "warning", lambda parent, title, text, *a, **k: warnings.append((title, text)))

    dlg, cfg, applied = _make_settings_dialog(tmp_path, monkeypatch)
    dlg.startup_check.setChecked(True)
    dlg._on_save()

    assert applied == [1]
    assert len(warnings) == 1
    assert "startup" in warnings[0][1].lower() and "access denied" in warnings[0][1]
    # The config was still saved, and the failed toggle is retried on next Save.
    assert cfg.get("pet.scale") == 1.0
    dlg2, _cfg2, applied2 = _make_settings_dialog(tmp_path, monkeypatch)
    assert dlg2.startup_check.isChecked() is False  # registry truth unchanged
    assert applied2 == []
