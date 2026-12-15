"""Remembers table column widths, order and sort between runs (ui_state.json, written when the window hides)."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from nookwatch.core import paths

log = logging.getLogger(__name__)


def state_path() -> Path:
    return paths.data_dir() / "ui_state.json"


def load(path: Path | None = None) -> dict:
    try:
        raw = json.loads((path or state_path()).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.warning("Ignoring unreadable UI state: %s", exc)
        return {}
    return raw if isinstance(raw, dict) else {}


def save(state: dict, path: Path | None = None) -> None:
    target = path or state_path()
    try:
        tmp = target.with_suffix(".tmp")
        tmp.write_text(json.dumps(state), encoding="utf-8")
        tmp.replace(target)
    except OSError as exc:
        log.warning("Couldn't save UI state: %s", exc)
