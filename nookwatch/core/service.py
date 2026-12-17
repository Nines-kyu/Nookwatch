"""One full scan cycle: detect network, sweep, look up vendors, store. Shared by CLI, UI and headless use."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from nookwatch.core import names, network, scanner, thispc
from nookwatch.core.network import NetworkInfo
from nookwatch.core.scanner import ScanResult
from nookwatch.core.settings import Settings
from nookwatch.core.storage import ApplyOutcome, Store, utcnow

log = logging.getLogger(__name__)


@dataclass
class ScanCycle:
    info: NetworkInfo
    result: ScanResult
    names: list[names.NameHit] = field(default_factory=list)


def sweep(settings: Settings, stop: threading.Event | None = None, **scan_kwargs) -> ScanCycle:
    """Detect the network and sweep it. Touches no storage, so it is safe on a worker thread."""
    info = network.detect(settings)
    result = scanner.scan(info, stop=stop, **scan_kwargs)
    log.info("Scanned %s: %d devices in %.1fs", result.network, len(result.sightings), result.duration)
    return ScanCycle(info, result, thispc.name_hits(info))


def record(store: Store, cycle: ScanCycle, settings: Settings) -> ApplyOutcome:
    outcome = store.apply_scan(cycle.result, offline_after=settings.offline_after_missed)
    for hit in cycle.names:
        store.set_auto_name(hit.mac, hit.name, hit.source)
    return outcome


def run_once(store: Store, settings: Settings, sweep_fn: Callable[..., ScanCycle] = sweep) -> tuple[ScanCycle, ApplyOutcome]:
    """Sweep and record; a failure is stored as a failed scan run and re-raised."""
    started = utcnow()
    try:
        cycle = sweep_fn(settings)
    except Exception as exc:
        store.record_failed_scan(started, str(exc) or type(exc).__name__)
        raise
    return cycle, record(store, cycle, settings)
