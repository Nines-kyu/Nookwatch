"""Hints about devices that may be one device seen under two MACs (e.g. a phone with a private MAC).

These are suggestions only. Nothing is ever merged without the user choosing it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone

from nookwatch.core import names
from nookwatch.core.storage import Alias, Device

MIN_NAME_LENGTH = 4  # "tv" or "pc" would match far too much


@dataclass(frozen=True)
class MacInfo:
    """One of a device's MACs with the address and time it was last seen under."""

    mac: str
    ip: str
    seen: datetime | None
    primary: bool


def mac_infos(device: Device, aliases: Iterable[Alias]) -> list[MacInfo]:
    """The primary MAC first, then each merged MAC, every one with its own last address and time."""
    aliases = list(aliases)
    if device.own_seen is None and not aliases:  # a plain device: its address is its own
        primary = MacInfo(device.mac, device.last_ip, device.last_seen, True)
    else:
        primary = MacInfo(device.mac, device.own_ip, device.own_seen, True)
    return [primary] + [MacInfo(a.alias_mac, a.last_ip, a.last_seen, False) for a in aliases]


def active(device: Device, aliases: Iterable[Alias]) -> MacInfo:
    """The MAC that answered last, paired with that MAC's own address (the primary wins a tie)."""
    floor = datetime.min.replace(tzinfo=timezone.utc)
    return max(mac_infos(device, aliases), key=lambda i: (i.seen or floor, i.primary))


def _key(name: str) -> str:
    """Names compare equal ignoring case and punctuation: "Alex's iPhone" == "Alexs-iPhone"."""
    return re.sub(r"[\W_]+", "", name.casefold())


def _name_keys(d: Device) -> set[str]:
    out = {_key(d.name)}
    if d.auto_source != names.THIS_PC:  # "This PC (X)" says nothing about identity
        out.add(_key(d.auto_name))
    return {k for k in out if len(k) >= MIN_NAME_LENGTH}


def suggest(source: Device, others: Iterable[Device]) -> list[Device]:
    """Devices that probably are `source` under another MAC: same name, one of them on a private MAC,
    and not both online at once (a device doesn't use two MACs at the same time)."""
    keys = _name_keys(source)
    if not keys:
        return []
    found = [
        o for o in others
        if o.mac != source.mac
        and (source.private_mac or o.private_mac)
        and not (source.online and o.online)
        and keys & _name_keys(o)
    ]
    return sorted(found, key=lambda d: (d.online, -d.last_seen.timestamp()))


def suggestions(devices: list[Device]) -> dict[str, list[Device]]:
    """For every device, the devices it may be a duplicate of (only entries with at least one hint)."""
    result = {d.mac: suggest(d, devices) for d in devices}
    return {mac: found for mac, found in result.items() if found}


def _identifying_name(d: Device) -> str:
    """The name used to group duplicates; the computer's own and the gateway's generated names don't identify."""
    if d.name_is_auto and d.auto_source in (names.THIS_PC, names.GATEWAY):
        return ""
    return d.display_name


def name_groups(devices: Iterable[Device]) -> list[list[Device]]:
    """Sets of devices that share one name (e.g. the same phone on three private MACs, one per SSID).

    A group needs at least two devices and at least one private MAC. Suggestions only: the user decides.
    """
    by_key: dict[str, list[Device]] = {}
    for d in devices:
        key = _key(_identifying_name(d))
        if len(key) >= MIN_NAME_LENGTH:
            by_key.setdefault(key, []).append(d)
    groups = [g for g in by_key.values() if len(g) >= 2 and any(d.private_mac for d in g)]
    return sorted(groups, key=lambda g: (-len(g), _key(g[0].display_name)))


def group_of(device: Device, devices: Iterable[Device]) -> list[Device]:
    return next((g for g in name_groups(devices) if any(d.mac == device.mac for d in g)), [])


def choose_main(group: Iterable[Device]) -> Device:
    """The device to keep as the main one: the one with the most the user has invested in it
    (known, named, owner/notes), then the oldest."""
    return max(group, key=lambda d: (d.known, bool(d.name), bool(d.owner or d.notes), -d.first_seen.timestamp()))
