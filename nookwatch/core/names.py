"""Where a device's automatic name came from, and which source wins.

A device has two separate names: the one the user typed (`Device.name`, always wins) and an
automatic one (`Device.auto_name`) together with its source. A source never overwrites a
higher-ranked one, so a router import isn't silently replaced by every mDNS browse.
"""

from __future__ import annotations

from dataclasses import dataclass

THIS_PC = "this_pc"
IMPORT = "import"
MDNS = "mdns"
GATEWAY = "gateway"
NETBIOS = "netbios"

# Higher wins.
PRIORITY = {THIS_PC: 40, IMPORT: 30, MDNS: 20, GATEWAY: 15, NETBIOS: 10}

LABELS = {
    THIS_PC: "this computer",
    IMPORT: "router list import",
    MDNS: "mDNS (Bonjour)",
    GATEWAY: "the default gateway",
    NETBIOS: "NetBIOS",
}


@dataclass(frozen=True)
class NameHit:
    """An automatic name found for a device (by MAC), not stored yet."""

    mac: str
    name: str
    source: str


def rank(source: str) -> int:
    return PRIORITY.get(source, 0)


def label(source: str) -> str:
    return LABELS.get(source, source)


def may_replace(current_source: str, new_source: str) -> bool:
    """True when `new_source` is allowed to overwrite a name that came from `current_source`."""
    return rank(new_source) >= rank(current_source)
