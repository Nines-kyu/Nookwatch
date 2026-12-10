"""Where Nookwatch keeps its data: %APPDATA%\\Nookwatch (overridable for tests)."""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "Nookwatch"


def data_dir() -> Path:
    """Return the data directory, creating it if needed.

    NOOKWATCH_DATA_DIR overrides the location (used by tests and for portable runs).
    """
    override = os.environ.get("NOOKWATCH_DATA_DIR")
    if override:
        path = Path(override)
    else:
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        path = Path(base) / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path() -> Path:
    return data_dir() / "nookwatch.db"


def settings_path() -> Path:
    return data_dir() / "settings.json"
