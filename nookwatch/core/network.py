"""Work out which network to watch."""

from __future__ import annotations

import ipaddress
import logging
from collections.abc import Callable
from dataclasses import dataclass

from nookwatch.core.settings import Settings
from nookwatch.core.win32 import IF_TYPE_SOFTWARE_LOOPBACK, IF_TYPE_TUNNEL, AdapterInfo

log = logging.getLogger(__name__)

# A sweep of anything bigger than this is narrowed to the /24 around our own address.
MAX_SWEEP_PREFIX = 22


class NetworkError(RuntimeError):
    pass


@dataclass(frozen=True)
class NetworkInfo:
    adapter_name: str
    adapter_description: str
    if_index: int
    mac: str
    ip: str
    gateway: str
    network: ipaddress.IPv4Network  # the subnet to sweep
    overridden: bool = False
    # (ip, mac) of every active adapter of this computer, so all of them are recognised as "This PC".
    local: tuple[tuple[str, str], ...] = ()

    @property
    def cidr(self) -> str:
        return str(self.network)


def _usable(a: AdapterInfo) -> bool:
    return a.is_up and a.if_type not in (IF_TYPE_SOFTWARE_LOOPBACK, IF_TYPE_TUNNEL) and bool(a.ip)


def choose_adapter(adapters: list[AdapterInfo], preferred: str = "") -> AdapterInfo | None:
    """Pick the adapter to watch.

    A non-empty `preferred` matches the friendly name or description (case-insensitive).
    Otherwise: up, not loopback/tunnel, with a default gateway preferred, then lowest metric.
    """
    usable = [a for a in adapters if _usable(a)]
    if preferred:
        wanted = preferred.casefold()
        for a in usable:
            if wanted in (a.name.casefold(), a.description.casefold()):
                return a
        log.warning("Adapter override %r not found among active adapters; auto-detecting", preferred)
    if not usable:
        return None
    return min(usable, key=lambda a: (a.gateway == "", a.metric, a.index))


def sweep_network(ip: str, prefix_len: int) -> ipaddress.IPv4Network:
    """The subnet to sweep for an address; huge subnets are narrowed to the local /24."""
    prefix = 24 if prefix_len < MAX_SWEEP_PREFIX else prefix_len
    return ipaddress.IPv4Interface(f"{ip}/{prefix}").network


def detect(settings: Settings | None = None, list_adapters: Callable[[], list[AdapterInfo]] | None = None) -> NetworkInfo:
    """Find the network to watch, honouring the adapter/subnet overrides in settings."""
    settings = settings or Settings()
    if list_adapters is None:
        from nookwatch.core.win32 import list_adapters

    adapters = list_adapters()
    adapter = choose_adapter(adapters, settings.adapter_override)

    subnet: ipaddress.IPv4Network | None = None
    if settings.subnet_override:
        try:
            subnet = ipaddress.IPv4Network(settings.subnet_override, strict=False)
        except ValueError as exc:
            raise NetworkError(f"Invalid subnet override {settings.subnet_override!r}: {exc}") from exc
        # With a subnet override, prefer the adapter that actually lives in it.
        inside = [a for a in adapters if _usable(a) and ipaddress.IPv4Address(a.ip) in subnet]
        if inside and (adapter is None or ipaddress.IPv4Address(adapter.ip) not in subnet):
            adapter = choose_adapter(inside)

    if adapter is None:
        if subnet is None:
            raise NetworkError("No active IPv4 network adapter found")
        return NetworkInfo("", "", 0, "", "", "", subnet, overridden=True)

    if subnet is None:
        network = sweep_network(adapter.ip, adapter.prefix_len)
        if network.prefixlen != adapter.prefix_len:
            log.info("Subnet /%d is large; sweeping %s only", adapter.prefix_len, network)
    else:
        network = subnet

    return NetworkInfo(
        adapter_name=adapter.name,
        adapter_description=adapter.description,
        if_index=adapter.index,
        mac=adapter.mac,
        ip=adapter.ip,
        gateway=adapter.gateway,
        network=network,
        overridden=bool(settings.subnet_override or settings.adapter_override),
        local=tuple((a.ip, a.mac) for a in adapters if _usable(a) and a.mac),
    )
