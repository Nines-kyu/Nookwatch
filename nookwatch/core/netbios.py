"""NetBIOS node-status (NBSTAT) lookup over UDP 137, standard library only.

One small query per device that has no name yet, sent only while a scan runs, with a short timeout.
Many devices (phones, TVs, newer Windows setups) don't answer; that is silently fine.
"""

from __future__ import annotations

import logging
import os
import socket
import struct
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor

log = logging.getLogger(__name__)

PORT = 137
TIMEOUT = 0.8
MAX_WORKERS = 32
_FLAG_GROUP = 0x8000

# (ip, packet, timeout) -> response bytes, or None when nothing came back
Sender = Callable[[str, bytes, float], "bytes | None"]


def encode_name(name: bytes) -> bytes:
    """First-level encoding of a 16 byte NetBIOS name: each nibble becomes a letter 'A'..'P'."""
    return b"".join(bytes((0x41 + (b >> 4), 0x41 + (b & 0x0F))) for b in name)


def build_query(txid: int | None = None) -> bytes:
    """Node status request for the wildcard name `*`."""
    txid = int.from_bytes(os.urandom(2), "big") if txid is None else txid
    header = struct.pack(">HHHHHH", txid, 0x0000, 1, 0, 0, 0)
    question = b"\x20" + encode_name(b"*" + b"\x00" * 15) + b"\x00" + struct.pack(">HH", 0x0021, 0x0001)
    return header + question


def _skip_name(data: bytes, pos: int) -> int:
    while True:
        length = data[pos]
        if length == 0:
            return pos + 1
        if length & 0xC0 == 0xC0:  # compression pointer
            return pos + 2
        pos += 1 + length


def parse_response(data: bytes, txid: int | None = None) -> str:
    """The computer name from a node status response, or '' if the packet has none."""
    try:
        rid, flags, qd, an = struct.unpack(">HHHH", data[:8])
        if (txid is not None and rid != txid) or not flags & 0x8000 or an < 1:
            return ""
        pos = 12
        for _ in range(qd):
            pos = _skip_name(data, pos) + 4
        pos = _skip_name(data, pos)
        rtype, _cls, _ttl, rdlen = struct.unpack(">HHIH", data[pos:pos + 10])
        pos += 10
        if rtype != 0x0021 or rdlen < 1:
            return ""
        count = data[pos]
        pos += 1
        entries = []
        for _ in range(count):
            raw = data[pos:pos + 18]
            if len(raw) < 18:
                break
            entries.append((raw[:15], raw[15], struct.unpack(">H", raw[16:18])[0]))
            pos += 18
    except (IndexError, struct.error):
        return ""
    # Prefer the unique workstation name (suffix 00), then the file server name (suffix 20).
    for suffix in (0x00, 0x20):
        for raw, entry_suffix, name_flags in entries:
            if entry_suffix == suffix and not name_flags & _FLAG_GROUP:
                name = raw.decode("ascii", "ignore").strip(" \x00")
                if name and name.isprintable() and not name.startswith("__"):
                    return name
    return ""


def udp_sender(ip: str, packet: bytes, timeout: float) -> bytes | None:
    """Send one datagram to ip:137 and wait for the answer. Always closes its socket."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        try:
            sock.sendto(packet, (ip, PORT))
            while True:
                data, addr = sock.recvfrom(1024)
                if addr[0] == ip:
                    return data
        except OSError:  # timeout, ICMP port unreachable (ConnectionReset), no route...
            return None


def lookup(
    ips: Iterable[str],
    timeout: float = TIMEOUT,
    sender: Sender | None = None,
    stop: threading.Event | None = None,
) -> dict[str, str]:
    """NetBIOS computer names by IP address. Silent for hosts that don't answer."""
    sender = sender or udp_sender
    stop = stop or threading.Event()
    targets = list(dict.fromkeys(ips))

    def one(ip: str) -> tuple[str, str]:
        if stop.is_set():
            return ip, ""
        txid = int.from_bytes(os.urandom(2), "big")
        try:
            data = sender(ip, build_query(txid), timeout)
        except Exception as exc:  # one odd host must not lose the others
            log.debug("NetBIOS query to %s failed: %s", ip, exc)
            return ip, ""
        return ip, parse_response(data, txid) if data else ""

    if not targets:
        return {}
    with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(targets)), thread_name_prefix="nbstat") as pool:
        found = {ip: name for ip, name in pool.map(one, targets) if name}
    log.info("NetBIOS: asked %d hosts, %d answered", len(targets), len(found))
    return found
