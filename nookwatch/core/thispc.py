"""This computer: its own name and the addresses it answers to on the watched network."""

from __future__ import annotations

import ipaddress
import os
import socket
from collections.abc import Callable

from nookwatch.core import names
from nookwatch.core.network import NetworkInfo
from nookwatch.core.scanner import is_valid_unicast_mac


def computer_name() -> str:
    return os.environ.get("COMPUTERNAME") or socket.gethostname() or ""


def label(computer: str) -> str:
    return f"This PC ({computer})" if computer else "This PC"


def local_macs(info: NetworkInfo) -> list[str]:
    """MACs of this computer's adapters that sit on the swept network (the chosen adapter first)."""
    macs: list[str] = []
    for ip, mac in ((info.ip, info.mac), *info.local):
        if not (ip and mac and is_valid_unicast_mac(mac)) or mac in macs:
            continue
        if ipaddress.IPv4Address(ip) in info.network:
            macs.append(mac)
    return macs


def name_hits(info: NetworkInfo, name_fn: Callable[[], str] | None = None) -> list[names.NameHit]:
    text = label((name_fn or computer_name)())
    return [names.NameHit(mac, text, names.THIS_PC) for mac in local_macs(info)]
