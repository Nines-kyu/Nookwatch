"""A short mDNS (Bonjour) browse that turns services on the LAN into names, keyed by IP address.

The browse runs only as part of a scan: sockets are opened, listened on for a few seconds and closed
again. Nothing stays resident. Any failure (port 5353 busy, Windows Firewall blocking the listener,
zeroconf missing) is logged and yields no names; it never stops a scan.
"""

from __future__ import annotations

import ipaddress
import logging
import re
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

BROWSE_SECONDS = 4.0
RESOLVE_GRACE = 1.5  # extra time allowed to read the details of what was found

SERVICE_TYPES = [
    "_googlecast._tcp.local.", "_airplay._tcp.local.", "_raop._tcp.local.", "_companion-link._tcp.local.",
    "_hap._tcp.local.", "_homekit._tcp.local.", "_spotify-connect._tcp.local.", "_androidtvremote2._tcp.local.",
    "_ipp._tcp.local.", "_printer._tcp.local.", "_pdl-datastream._tcp.local.", "_smb._tcp.local.",
    "_workstation._tcp.local.", "_device-info._tcp.local.", "_http._tcp.local.", "_sleep-proxy._udp.local.",
]

# How much a service's own (friendly) name is trusted; any of these beats a bare host name.
FRIENDLY_SCORE = {
    "_googlecast": 90, "_airplay": 80, "_raop": 75, "_companion-link": 70, "_homekit": 65, "_hap": 65,
    "_androidtvremote2": 60, "_spotify-connect": 55, "_ipp": 50, "_printer": 50, "_pdl-datastream": 50,
}
HOSTNAME_SCORE = 10

_ID_LIKE = re.compile(r"^[0-9a-f]{8,}(?:-[0-9a-f]{4,})*$", re.I)  # uuids and bare hex ids are not friendly
_TRAILING_TAG = re.compile(r"\s*\[[0-9A-Fa-f:]{4,}\]\s*$")


@dataclass
class RawService:
    type: str  # "_airplay._tcp.local."
    instance: str  # service name without the type, e.g. "Living Room TV"
    server: str = ""  # host name, e.g. "Living-Room.local."
    addresses: list[str] = field(default_factory=list)
    properties: dict[str, str] = field(default_factory=dict)


# (interface IP or "", service types, seconds, stop event) -> what was found
Backend = Callable[[str, list[str], float, threading.Event], list[RawService]]


def _short_type(service_type: str) -> str:
    return service_type.split(".")[0]


def clean_hostname(server: str) -> str:
    host = server.rstrip(".")
    if host.lower().endswith(".local"):
        host = host[:-6]
    host = host.strip()
    if not host or host.lower() == "localhost":
        return ""
    try:
        ipaddress.ip_address(host)
        return ""
    except ValueError:
        return host


def _friendly_instance(service: RawService) -> str:
    short = _short_type(service.type)
    text = service.instance
    if short == "_raop" and "@" in text:  # "5855CA1AE288@Living Room"
        text = text.split("@", 1)[1]
    text = _TRAILING_TAG.sub("", text).strip()
    return "" if _ID_LIKE.match(text) else text


def candidates(service: RawService) -> list[tuple[int, str]]:
    """(score, name) options one service offers; higher score is a friendlier name."""
    out: list[tuple[int, str]] = []
    short = _short_type(service.type)
    if short == "_googlecast" and service.properties.get("fn"):
        out.append((FRIENDLY_SCORE[short] + 5, service.properties["fn"].strip()))
    if short in FRIENDLY_SCORE:
        name = _friendly_instance(service)
        if name:
            out.append((FRIENDLY_SCORE[short], name))
    host = clean_hostname(service.server)
    if host:
        out.append((HOSTNAME_SCORE, host))
    return [(score, name) for score, name in out if name]


def names_by_ip(services: Iterable[RawService]) -> dict[str, str]:
    """The best name for each IPv4 address (friendly name beats host name)."""
    best: dict[str, tuple[int, str]] = {}
    for service in services:
        options = candidates(service)
        if not options:
            continue
        top = max(options, key=lambda o: o[0])
        for address in service.addresses:
            try:
                ip = ipaddress.IPv4Address(address)
            except ValueError:
                continue
            if ip.is_unspecified or ip.is_multicast:
                continue
            if str(ip) not in best or top[0] > best[str(ip)][0]:
                best[str(ip)] = top
    return {ip: name for ip, (_score, name) in best.items()}


def zeroconf_backend(interface_ip: str, types: list[str], seconds: float, stop: threading.Event) -> list[RawService]:
    """Browse with python-zeroconf. Sockets and threads are gone again when this returns."""
    from zeroconf import InterfaceChoice, IPVersion, ServiceBrowser, ServiceStateChange, Zeroconf

    logging.getLogger("zeroconf").setLevel(logging.WARNING)
    interfaces = [interface_ip] if interface_ip else InterfaceChoice.Default
    zc = Zeroconf(interfaces=interfaces, ip_version=IPVersion.V4Only)
    found: dict[tuple[str, str], None] = {}
    lock = threading.Lock()

    def on_change(zeroconf, service_type, name, state_change) -> None:  # runs on zeroconf's thread
        if state_change in (ServiceStateChange.Added, ServiceStateChange.Updated):
            with lock:
                found[(service_type, name)] = None

    browser = None
    services: list[RawService] = []
    try:
        browser = ServiceBrowser(zc, types, handlers=[on_change])
        stop.wait(seconds)
        with lock:
            seen = list(found)
        deadline = time.monotonic() + RESOLVE_GRACE
        for service_type, name in seen:
            if stop.is_set() or time.monotonic() > deadline:
                break
            try:
                info = zc.get_service_info(service_type, name, timeout=300)
            except Exception as exc:  # one odd responder must not lose the rest
                log.debug("mDNS: reading %s failed: %s", name, exc)
                continue
            if info is None:
                continue
            props = {}
            for key, value in (info.properties or {}).items():
                k = key.decode("utf-8", "replace") if isinstance(key, bytes) else str(key)
                props[k] = value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value or "")
            instance = name[: -len(service_type)].rstrip(".") if name.endswith(service_type) else name
            services.append(RawService(service_type, instance, info.server or "", info.parsed_addresses(), props))
    finally:
        try:
            if browser is not None:
                browser.cancel()
        finally:
            zc.close()
    return services


def browse(
    interface_ip: str = "",
    seconds: float = BROWSE_SECONDS,
    stop: threading.Event | None = None,
    backend: Backend | None = None,
    types: list[str] | None = None,
) -> dict[str, str]:
    """Names found by mDNS, by IPv4 address. Returns {} (after logging) if anything goes wrong."""
    backend = backend or zeroconf_backend
    try:
        services = backend(interface_ip, types or SERVICE_TYPES, seconds, stop or threading.Event())
    except Exception as exc:  # port 5353 in use, firewall, no multicast, zeroconf missing...
        log.warning("mDNS browse skipped: %s", exc)
        return {}
    names = names_by_ip(services)
    log.info("mDNS: %d services, %d named hosts", len(services), len(names))
    return names
