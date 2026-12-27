"""Shared pytest fixtures for the GrayDesktopCat test suite."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Headless Qt for all widget tests; make sure Qt never needs a real display.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if not os.environ.get("XDG_RUNTIME_DIR"):
    _xdg = Path(tempfile.mkdtemp(prefix="graydesktopcat-xdg-"))
    os.chmod(_xdg, 0o700)
    os.environ["XDG_RUNTIME_DIR"] = str(_xdg)

IMAGES_DIR = ROOT / "assets" / "images"


@pytest.fixture(scope="session")
def images_dir() -> Path:
    return IMAGES_DIR


@pytest.fixture(scope="session")
def manifest() -> dict:
    return json.loads((IMAGES_DIR / "animations" / "manifest.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def library():
    from src.utils.assets_loader import load_library

    return load_library(IMAGES_DIR)


@pytest.fixture(scope="session")
def qt_application():
    """One headless QApplication for the whole test session."""
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    yield app
    app.processEvents()
