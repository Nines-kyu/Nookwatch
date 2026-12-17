"""User settings, stored as JSON next to the database."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from nookwatch.core import paths

log = logging.getLogger(__name__)


@dataclass
class Settings:
    # Watching
    scan_interval_minutes: int = 5
    offline_after_missed: int = 3
    notify_new_devices: bool = True
    # Names looked up during a scan (no listeners between scans)
    mdns_enabled: bool = True
    netbios_enabled: bool = True
    # How many days of online history (and old scan runs) to keep
    history_retention_days: int = 90
    # Network override: empty means auto-detect.
    adapter_override: str = ""  # adapter friendly name or description
    subnet_override: str = ""  # CIDR, e.g. "192.168.1.0/24"
    # Window behaviour
    minimize_to_tray: bool = True
    close_to_tray: bool = True
    start_with_windows: bool = False

    def normalised(self) -> "Settings":
        """Clamp values into sane ranges."""
        self.scan_interval_minutes = max(1, min(int(self.scan_interval_minutes), 24 * 60))
        self.offline_after_missed = max(1, min(int(self.offline_after_missed), 100))
        self.history_retention_days = max(1, min(int(self.history_retention_days), 3650))
        self.adapter_override = str(self.adapter_override).strip()
        self.subnet_override = str(self.subnet_override).strip()
        return self


def load(path: Path | None = None) -> Settings:
    path = path or paths.settings_path()
    settings = Settings()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return settings
    except (OSError, ValueError) as exc:
        log.warning("Ignoring unreadable settings file %s: %s", path, exc)
        return settings
    if not isinstance(raw, dict):
        return settings
    for f in fields(Settings):
        if f.name not in raw:
            continue
        value = raw[f.name]
        default = getattr(settings, f.name)
        # Only accept values of the same type as the default (bool is checked first,
        # because bool is a subclass of int).
        if isinstance(default, bool):
            ok = isinstance(value, bool)
        elif isinstance(default, int):
            ok = isinstance(value, int) and not isinstance(value, bool)
        else:
            ok = isinstance(value, type(default))
        if ok:
            setattr(settings, f.name, value)
    return settings.normalised()


def save(settings: Settings, path: Path | None = None) -> None:
    path = path or paths.settings_path()
    settings.normalised()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")
    tmp.replace(path)
