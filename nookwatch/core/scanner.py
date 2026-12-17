"""ARP sweep of the local subnet using SendARP in a thread pool, merged with the ARP table."""

from __future__ import annotations

import ipaddress
import logging
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone

from nookwatch.core.network import NetworkInfo
from nookwatch.core.win32 import NLNS_DELAY, NLNS_PERMANENT, NLNS_PROBE, NLNS_REACHABLE, ArpEntry

log = logging.getLogger(__name__)

# SendARP blocks for ~3 s on silence, so a /24 needs roughly one round of parallel calls
# to finish in a few seconds. Threads only live for the duration of the sweep.
DEFAULT_WORKERS = 256

# ARP table states we trust as "currently present" (Stale entries can be hours old).
FRESH_STATES = {NLNS_REACHABLE, NLNS_DELAY, NLNS_PROBE, NLNS_PERMANENT}


@dataclass(frozen=True)
class Sighting:
    ip: str
    mac: str
    seen_at: datetime
    source: str  # "arp" (SendARP reply), "table" (ARP cache) or "self"


@dataclass
class ScanResult:
    network: str
    started_at: datetime
    finished_at: datetime
    hosts_scanned: int
    sightings: list[Sighting] = field(default_factory=list)
    cancelled: bool = False

    @property
    def duration(self) -> float:
        return (self.finished_at - self.started_at).total_seconds()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def is_valid_unicast_mac(mac: str) -> bool:
    if not mac or mac in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"):
        return False
    first_octet = int(mac[0:2], 16)
    return not first_octet & 0x01  # multicast/group bit


def hosts_to_scan(network: ipaddress.IPv4Network) -> list[str]:
    """Every host address, skipping the network and broadcast addresses."""
    if network.prefixlen >= 31:  # /31 and /32 have no network/broadcast addresses
        return [str(ip) for ip in network]
    return [str(ip) for ip in network.hosts()]


def scan(
    info: NetworkInfo,
    *,
    send_arp: Callable[[str], str | None] | None = None,
    read_arp_table: Callable[[], Iterable[ArpEntry]] | None = None,
    workers: int = DEFAULT_WORKERS,
    stop: threading.Event | None = None,
    clock: Callable[[], datetime] = _now,
) -> ScanResult:
    """Sweep `info.network` and return one sighting per MAC."""
    if send_arp is None:
        from nookwatch.core.win32 import send_arp
    if read_arp_table is None:
        from nookwatch.core.win32 import read_arp_table

    stop = stop or threading.Event()
    network = info.network
    targets = hosts_to_scan(network)
    started = clock()
    found: dict[str, Sighting] = {}  # by MAC
    lock = threading.Lock()

    def probe(ip: str) -> None:
        if stop.is_set():
            return
        try:
            mac = send_arp(ip)
        except OSError as exc:
            log.debug("SendARP %s failed: %s", ip, exc)
            return
        if mac and is_valid_unicast_mac(mac):
            with lock:
                found.setdefault(mac, Sighting(ip, mac, clock(), "arp"))

    if targets:
        with ThreadPoolExecutor(max_workers=max(1, min(workers, len(targets))), thread_name_prefix="arp") as pool:
            # list() so any unexpected exception from a worker surfaces here.
            list(pool.map(probe, targets))

    # Merge in what the OS ARP cache knows (devices that answered too slowly, etc.).
    if not stop.is_set():
        try:
            table = list(read_arp_table())
        except OSError as exc:
            log.warning("Reading the ARP table failed: %s", exc)
            table = []
        broadcast = network.broadcast_address if network.prefixlen < 31 else None
        for entry in table:
            if entry.state not in FRESH_STATES or not is_valid_unicast_mac(entry.mac):
                continue
            if info.if_index and entry.if_index and entry.if_index != info.if_index:
                continue
            addr = ipaddress.IPv4Address(entry.ip)
            if addr not in network or addr == broadcast or (network.prefixlen < 31 and addr == network.network_address):
                continue
            found.setdefault(entry.mac, Sighting(entry.ip, entry.mac, clock(), "table"))

    # This machine never appears in its own ARP cache; add it (and its other adapters on this
    # network) from the adapter details, so it shows up even when SendARP says nothing.
    for ip, mac in ((info.ip, info.mac), *info.local):
        if ip and mac and is_valid_unicast_mac(mac) and ipaddress.IPv4Address(ip) in network:
            found.setdefault(mac, Sighting(ip, mac, clock(), "self"))

    return ScanResult(
        network=str(network),
        started_at=started,
        finished_at=clock(),
        hosts_scanned=len(targets),
        sightings=sorted(found.values(), key=lambda s: ipaddress.IPv4Address(s.ip)),
        cancelled=stop.is_set(),
    )
