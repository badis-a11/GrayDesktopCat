"""Configuration management for GrayDesktopCat.

The configuration lives in ``config/settings.json`` when running from source.
When frozen by PyInstaller the bundled defaults are used as a seed and the
user's settings are stored in the platform's per-user config directory.
"""

from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path
from typing import Any

APP_NAME = "GrayDesktopCat"

DEFAULT_SETTINGS: dict[str, Any] = {
    "schema_version": 1,
    "pet": {
        "scale": 1.0,
        "always_on_top": True,
        # {"x": horizontal centre of the sprite, "y": baseline (feet) in px}
        "position": None,
    },
    "behavior": {
        "auto_wander": True,
        "walk_speed": 60,  # pixels per second
        "sleep_after_seconds": 45,  # inactivity before an idle cat naps
        "fps_scale": 1.0,  # animation speed multiplier
    },
    "ui": {
        "show_tray_icon": True,
    },
}


def is_frozen() -> bool:
    """Return True when running from a PyInstaller bundle."""
    return bool(getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"))


def project_root() -> Path:
    """Root directory containing ``assets/``, ``config/`` and ``src/``."""
    if is_frozen():
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parents[2]


def bundled_settings_path() -> Path:
    """Path of the settings template shipped with the application."""
    return project_root() / "config" / "settings.json"


def user_settings_path() -> Path:
    """Writable settings path used by the application."""
    if not is_frozen():
        return bundled_settings_path()
    if sys.platform.startswith("win"):
        base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return base / APP_NAME / "settings.json"


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge ``override`` on top of a copy of ``base``."""
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


class Config:
    """Small JSON-backed configuration store with dotted-key access."""

    def __init__(self, path: Path | str | None = None, defaults: dict[str, Any] | None = None):
        self.path = Path(path) if path is not None else user_settings_path()
        self._defaults = copy.deepcopy(defaults if defaults is not None else DEFAULT_SETTINGS)
        self._data = copy.deepcopy(self._defaults)
        self.load_error: str | None = None
        self.load()

    # ------------------------------------------------------------------ load/save
    def load(self) -> None:
        """Load settings from disk, merging over defaults. Never raises."""
        self._data = copy.deepcopy(self._defaults)
        self.load_error = None
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return
        except OSError as exc:  # pragma: no cover - environment dependent
            self.load_error = f"Could not read settings: {exc}"
            return
        if not raw.strip():
            return
        try:
            loaded = json.loads(raw)
        except json.JSONDecodeError as exc:
            self.load_error = f"Ignoring invalid settings JSON: {exc}"
            return
        if not isinstance(loaded, dict):
            self.load_error = "Ignoring settings file: top-level JSON value is not an object"
            return
        self._data = _deep_merge(self._defaults, loaded)
        self._sanitize()

    def _sanitize(self) -> None:
        """Coerce and clamp values so a hand-edited file cannot break the app."""
        pet = self._data.setdefault("pet", {})
        behavior = self._data.setdefault("behavior", {})
        ui = self._data.setdefault("ui", {})

        pet["scale"] = round(_clamp(_as_float(pet.get("scale"), 1.0), 0.5, 2.0), 2)
        pet["always_on_top"] = bool(pet.get("always_on_top", True))
        pos = pet.get("position")
        if isinstance(pos, dict) and _is_number(pos.get("x")) and _is_number(pos.get("y")):
            pet["position"] = {"x": float(pos["x"]), "y": float(pos["y"])}
        else:
            pet["position"] = None

        behavior["auto_wander"] = bool(behavior.get("auto_wander", True))
        behavior["walk_speed"] = int(round(_clamp(_as_float(behavior.get("walk_speed"), 60), 10, 240)))
        behavior["sleep_after_seconds"] = int(
            round(_clamp(_as_float(behavior.get("sleep_after_seconds"), 45), 10, 600))
        )
        behavior["fps_scale"] = round(_clamp(_as_float(behavior.get("fps_scale"), 1.0), 0.25, 3.0), 2)
        ui["show_tray_icon"] = bool(ui.get("show_tray_icon", True))

    def save(self) -> None:
        """Atomically write the current settings to disk."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self._data, indent=2, ensure_ascii=False) + "\n"
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, self.path)

    def reset(self, save: bool = True) -> None:
        self._data = copy.deepcopy(self._defaults)
        if save:
            self.save()

    # ------------------------------------------------------------------ accessors
    def get(self, dotted_key: str, default: Any = None) -> Any:
        node: Any = self._data
        for part in dotted_key.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted_key: str, value: Any, save: bool = False) -> None:
        parts = dotted_key.split(".")
        node = self._data
        for part in parts[:-1]:
            child = node.get(part)
            if not isinstance(child, dict):
                child = {}
                node[part] = child
            node = child
        node[parts[-1]] = value
        if save:
            self.save()

    def update(self, values: dict[str, Any], save: bool = True) -> None:
        self._data = _deep_merge(self._data, values)
        self._sanitize()
        if save:
            self.save()

    def as_dict(self) -> dict[str, Any]:
        return copy.deepcopy(self._data)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _as_float(value: Any, fallback: float) -> float:
    try:
        if isinstance(value, bool):
            raise TypeError
        return float(value)
    except (TypeError, ValueError):
        return fallback
