"""One full scan cycle: detect network, sweep, look up vendors, store. Shared by CLI, UI and headless use."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from nookwatch.core import mdns, names, network, scanner, thispc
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


def lookup_names(
    settings: Settings,
    info: NetworkInfo,
    result: ScanResult,
    stop: threading.Event,
    mdns_browse: Callable[..., dict[str, str]] | None = None,
) -> list[names.NameHit]:
    """Names for the sightings from mDNS. Network I/O, but touches no storage."""
    hits: list[names.NameHit] = []
    if not (settings.mdns_enabled and result.sightings) or stop.is_set():
        return hits
    by_ip = {s.ip: s.mac for s in result.sightings}
    found = (mdns_browse or mdns.browse)(info.ip, stop=stop)
    hits += [names.NameHit(by_ip[ip], name, names.MDNS) for ip, name in found.items() if ip in by_ip]
    return hits


def sweep(settings: Settings, stop: threading.Event | None = None, *, mdns_browse=None, **scan_kwargs) -> ScanCycle:
    """Detect the network, sweep it and look up names. Touches no storage, so it is safe on a worker thread."""
    stop = stop or threading.Event()
    info = network.detect(settings)
    result = scanner.scan(info, stop=stop, **scan_kwargs)
    log.info("Scanned %s: %d devices in %.1fs", result.network, len(result.sightings), result.duration)
    hits = thispc.name_hits(info)
    hits += lookup_names(settings, info, result, stop, mdns_browse)
    return ScanCycle(info, result, hits)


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
