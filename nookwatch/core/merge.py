"""Hints about devices that may be one device seen under two MACs (e.g. a phone with a private MAC).

These are suggestions only. Nothing is ever merged without the user choosing it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from nookwatch.core import names
from nookwatch.core.storage import Alias, Device

MIN_NAME_LENGTH = 4  # "tv" or "pc" would match far too much


def active_mac(device: Device, aliases: Iterable[Alias]) -> str:
    """The MAC the device was last seen under: a merged MAC if it answered last (same time and address)."""
    best = device.mac
    newest = None
    for a in aliases:
        if a.last_seen and a.last_seen == device.last_seen and a.last_ip == device.last_ip:
            if newest is None or a.last_seen > newest:
                best, newest = a.alias_mac, a.last_seen
    return best


def _key(name: str) -> str:
    """Names compare equal ignoring case and punctuation: "Navi's iPhone" == "Navis-iPhone"."""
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
