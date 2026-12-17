"""One full scan cycle: detect network, sweep, look up vendors, store. Shared by CLI, UI and headless use."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from datetime import timedelta

from nookwatch.core import mdns, names, netbios, network, scanner, thispc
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
    named_macs: Collection[str] = (),
    mdns_browse: Callable[..., dict[str, str]] | None = None,
    netbios_lookup: Callable[..., dict[str, str]] | None = None,
    already: Collection[names.NameHit] = (),
) -> list[names.NameHit]:
    """Names for the sightings: mDNS for everyone, then NetBIOS for devices that still have no name.

    Network I/O, but touches no storage (`named_macs` is a snapshot the caller took).
    """
    hits: list[names.NameHit] = []
    if not result.sightings or stop.is_set():
        return hits
    by_ip = {s.ip: s.mac for s in result.sightings}
    if settings.mdns_enabled:
        found = (mdns_browse or mdns.browse)(info.ip, stop=stop)
        hits += [names.NameHit(by_ip[ip], name, names.MDNS) for ip, name in found.items() if ip in by_ip]
    if settings.netbios_enabled and not stop.is_set():
        have = set(named_macs) | {h.mac for h in hits} | {h.mac for h in already}
        todo = [s.ip for s in result.sightings if s.mac not in have]
        found = (netbios_lookup or netbios.lookup)(todo, stop=stop) if todo else {}
        hits += [names.NameHit(by_ip[ip], name, names.NETBIOS) for ip, name in found.items() if ip in by_ip]
    return hits


def gateway_hits(info: NetworkInfo, result: ScanResult) -> list[names.NameHit]:
    """The default gateway is the router: name it "Router (<IP>)" (weaker than mDNS or an import)."""
    if not info.gateway:
        return []
    return [names.NameHit(s.mac, f"Router ({info.gateway})", names.GATEWAY)
            for s in result.sightings if s.ip == info.gateway]


def sweep(
    settings: Settings,
    stop: threading.Event | None = None,
    *,
    named_macs: Collection[str] = (),
    mdns_browse=None,
    netbios_lookup=None,
    **scan_kwargs,
) -> ScanCycle:
    """Detect the network, sweep it and look up names. Touches no storage, so it is safe on a worker thread."""
    stop = stop or threading.Event()
    info = network.detect(settings)
    result = scanner.scan(info, stop=stop, **scan_kwargs)
    log.info("Scanned %s: %d devices in %.1fs", result.network, len(result.sightings), result.duration)
    hits = thispc.name_hits(info)
    hits += gateway_hits(info, result)
    hits += lookup_names(settings, info, result, stop, named_macs, mdns_browse, netbios_lookup, already=hits)
    return ScanCycle(info, result, hits)


def record(store: Store, cycle: ScanCycle, settings: Settings) -> ApplyOutcome:
    # Longer than this without a sighting means Nookwatch wasn't watching (asleep, closed), not that it stayed online.
    gap = timedelta(minutes=max(15, (settings.offline_after_missed + 1) * settings.scan_interval_minutes + 5))
    outcome = store.apply_scan(cycle.result, offline_after=settings.offline_after_missed, session_gap=gap)
    for hit in cycle.names:
        store.set_auto_name(hit.mac, hit.name, hit.source)
    store.apply_imported_names()  # names imported earlier for devices that only showed up now
    store.prune(settings.history_retention_days)
    return outcome


def run_once(store: Store, settings: Settings, sweep_fn: Callable[..., ScanCycle] = sweep) -> tuple[ScanCycle, ApplyOutcome]:
    """Sweep and record; a failure is stored as a failed scan run and re-raised."""
    started = utcnow()
    try:
        cycle = sweep_fn(settings, named_macs=store.named_macs())
    except Exception as exc:
        store.record_failed_scan(started, str(exc) or type(exc).__name__)
        raise
    return cycle, record(store, cycle, settings)
