"""Turn text copied from a router's DHCP client list into device names.

The parser is deliberately forgiving: it looks for MACs (any separator or case), IPv4 addresses and a
hostname on each line, and copes with tab/comma/space separated rows as well as tables pasted with one
cell per line. Nothing here talks to the router or stores anything; the caller shows a preview first.
"""

from __future__ import annotations

import csv
import io
import ipaddress
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from nookwatch.core import names
from nookwatch.core.storage import Device, Store

# aa:bb:cc:dd:ee:ff, aa-bb-..., aa.bb..., aa bb ..., aabb.ccdd.eeff, aabbccddeeff
_MAC_RE = re.compile(
    r"(?<![0-9A-Za-z])(?:"
    r"[0-9A-Fa-f]{2}(?P<sep>[:\-_. ])(?:[0-9A-Fa-f]{2}(?P=sep)){4}[0-9A-Fa-f]{2}"
    r"|[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}"
    r"|[0-9A-Fa-f]{12}"
    r")(?![0-9A-Za-z])"
)
_IP_RE = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d]|\.\d)")
_CELL_SPLIT = re.compile(r"\t|,|;|\||\s{2,}")
_LABEL_RE = re.compile(r"^\s*(?:host\s*name|device\s*name|client\s*name|hostname|name|host)\s*[:=]\s*", re.I)
_DOMAIN_SUFFIX = re.compile(r"\.(?:lan|local|localdomain|home|home\.arpa|fritz\.box|domain)$", re.I)
_UNIT_RE = re.compile(r"^\d+(?:\.\d+)?\s*(?:ghz|mhz|g|mbps|mb/s|s|sec|secs|min|mins|h|hr|hrs|d|ms)?$", re.I)

# Words that show up in router tables but are not host names.
_NOISE = {
    "active", "inactive", "static", "dynamic", "wireless", "wired", "lan", "wlan", "wifi", "wi-fi", "ethernet",
    "dhcp", "connected", "disconnected", "online", "offline", "yes", "no", "true", "false", "n/a", "na", "unknown",
    "none", "permanent", "reserved", "leased", "expired", "enabled", "disabled", "ssid", "guest", "main",
    "hostname", "host", "name", "device", "client", "ip", "address", "mac", "lease", "time", "remaining", "status",
    "type", "interface", "connection", "expires", "expiry", "day", "days", "hour", "hours", "hr", "hrs", "min",
    "mins", "minute", "minutes", "second", "seconds", "sec", "secs", "am", "pm", "ipv4", "id", "no.", "index",
    "list", "table", "clients", "devices", "port", "band", "rssi", "signal", "speed", "left", "of",
}

_INTERFACE_RE = re.compile(r"^(?:w?lan|wl|ssid|eth|port|wifi|radio|br|lan\d*|wlan\d*)[\s_-]?\d*(?:\.\d+)?$", re.I)

_FIELDS = ("host", "ip", "mac")


@dataclass(frozen=True)
class ImportEntry:
    hostname: str
    ip: str = ""
    mac: str = ""
    line: int = 0


def normalise_mac(text: str) -> str:
    """'AA-BB-CC-DD-EE-FF', 'aabb.ccdd.eeff', 'aabbccddeeff'... -> 'aa:bb:cc:dd:ee:ff'; '' if not a MAC."""
    text = text.strip()
    if not _MAC_RE.fullmatch(text):
        return ""
    digits = re.sub(r"[^0-9A-Fa-f]", "", text)
    digits = digits.lower()
    if digits in ("0" * 12, "f" * 12):
        return ""
    return ":".join(digits[i:i + 2] for i in range(0, 12, 2))


def _clean_host(cell: str) -> str:
    cell = _LABEL_RE.sub("", cell.strip().strip("\"'`()[]<>{}").strip())
    words = [w for w in cell.split() if w.lower().strip(".:") not in _NOISE and not _UNIT_RE.match(w)]
    text = " ".join(words).strip(" :-_.*")
    if not re.search(r"[^\W\d_]", text):  # needs at least one letter
        return ""
    if text.lower() in _NOISE or _INTERFACE_RE.match(text):
        return ""
    text = _DOMAIN_SUFFIX.sub("", text)
    return text[:63]


def _parse_line(line: str) -> dict[str, str]:
    """Pull MAC, IP and hostname out of one line (any of them may be missing)."""
    found: dict[str, str] = {}
    for m in _MAC_RE.finditer(line):
        mac = normalise_mac(m.group(0))
        if mac:
            found["mac"] = mac
            break
    line = _MAC_RE.sub(" ", line)
    for m in _IP_RE.finditer(line):
        try:
            ip = ipaddress.IPv4Address(m.group(0))
        except ValueError:
            continue
        if not ip.is_unspecified:
            found["ip"] = str(ip)
            break
    line = _IP_RE.sub(" ", line)
    for cell in _CELL_SPLIT.split(line):
        host = _clean_host(cell)
        if host:
            found["host"] = host
            break
    return found


def parse_text(text: str) -> list[ImportEntry]:
    """Parse rough text from a router page. Rows need a hostname plus an IP and/or a MAC."""
    entries: list[ImportEntry] = []
    cur: dict[str, str] = {}
    cur_line = 0

    def flush() -> None:
        nonlocal cur
        if cur.get("host") and (cur.get("ip") or cur.get("mac")):
            entries.append(ImportEntry(cur["host"], cur.get("ip", ""), cur.get("mac", ""), cur_line))
        cur = {}

    for number, raw in enumerate(text.splitlines(), start=1):
        fields = _parse_line(raw)
        if not fields:
            continue
        # Fields of a row can be spread over several lines (a table pasted one cell per line), so merge
        # a line into the row being built unless it repeats a field, which starts the next row.
        if any(f in cur for f in fields):
            flush()
        if not cur:
            cur_line = number
        cur.update(fields)
        if all(f in cur for f in _FIELDS):
            flush()
    flush()
    return entries


_HEADER_WORDS = {
    "host": ("host", "name", "device", "client"),
    "ip": ("ip",),
    "mac": ("mac", "hardware", "physical"),
}


def _header_columns(row: list[str]) -> dict[str, int]:
    cols: dict[str, int] = {}
    for i, cell in enumerate(row):
        low = cell.strip().lower()
        for field, words in _HEADER_WORDS.items():
            if field not in cols and any(w in low for w in words):
                cols[field] = i
                break
    return cols


def parse_csv(text: str) -> list[ImportEntry]:
    """CSV with a recognisable header row is read by column; anything else falls back to `parse_text`."""
    text = text.lstrip("\ufeff")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        return parse_text(text)
    rows = [r for r in csv.reader(io.StringIO(text), dialect) if any(c.strip() for c in r)]
    if not rows:
        return []
    cols = _header_columns(rows[0])
    if "host" not in cols or not ({"ip", "mac"} & cols.keys()):
        return parse_text(text)
    entries = []
    for number, row in enumerate(rows[1:], start=2):
        def cell(field: str) -> str:
            i = cols.get(field)
            return row[i].strip() if i is not None and i < len(row) else ""

        host = _clean_host(cell("host"))
        mac = normalise_mac(cell("mac"))
        ip = _parse_line(cell("ip")).get("ip", "")
        if host and (mac or ip):
            entries.append(ImportEntry(host, ip, mac, number))
    return entries


def read_file(path: str | Path) -> str:
    data = Path(path).read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeError:
            continue
    return data.decode("latin-1")


def parse_file(path: str | Path) -> list[ImportEntry]:
    return parse_csv(read_file(path))


# ---------------------------------------------------------------- preview and apply

NEW, CHANGED, SKIP = "new", "changed", "skip"


@dataclass(frozen=True)
class PreviewRow:
    entry: ImportEntry
    device: Device | None
    status: str  # NEW, CHANGED or SKIP
    note: str = ""

    @property
    def applies(self) -> bool:
        return self.status in (NEW, CHANGED)


def match_device(entry: ImportEntry, devices: Iterable[Device], aliases: Mapping[str, str] | None = None) -> Device | None:
    """By MAC first (aliases of merged devices count). By IP only when the entry has no MAC to contradict it."""
    by_mac = {d.mac: d for d in devices}
    if entry.mac:
        mac = (aliases or {}).get(entry.mac, entry.mac)
        return by_mac.get(mac)
    if not entry.ip:
        return None
    same_ip = [d for d in by_mac.values() if d.last_ip == entry.ip]
    return max(same_ip, key=lambda d: (d.online, d.last_seen), default=None)


def preview(entries: Iterable[ImportEntry], devices: Iterable[Device],
            aliases: Mapping[str, str] | None = None) -> list[PreviewRow]:
    devices = list(devices)
    latest: dict[str, tuple[ImportEntry, Device | None]] = {}
    rows: list[PreviewRow] = []
    for entry in entries:
        device = match_device(entry, devices, aliases)
        if device is None:
            rows.append(PreviewRow(entry, None, SKIP, "Not in your device list"))
        else:
            latest[device.mac] = (entry, device)  # a device listed twice: the last line wins
    for entry, device in latest.values():
        if device.auto_source == names.THIS_PC and device.auto_name:
            rows.append(PreviewRow(entry, device, SKIP, "This PC keeps its own name"))
        elif device.auto_source == names.IMPORT and device.auto_name == entry.hostname:
            rows.append(PreviewRow(entry, device, SKIP, "Already imported"))
        else:
            status = CHANGED if device.auto_name else NEW
            note = f"Was: {device.auto_name}" if device.auto_name else ""
            if device.name:
                note = (note + "; " if note else "") + f"Your name '{device.name}' still shows"
            rows.append(PreviewRow(entry, device, status, note))
    order = {NEW: 0, CHANGED: 1, SKIP: 2}
    rows.sort(key=lambda r: (order[r.status], r.entry.line))
    return rows


def apply(store: Store, rows: Iterable[PreviewRow]) -> int:
    """Store the previewed names as automatic names (source: import). Returns how many were written."""
    rows = list(rows)
    # Every MAC in the list is remembered, also those not on the network now: they get named when they appear.
    store.remember_imports((r.entry.mac, r.entry.hostname) for r in rows if r.entry.mac)
    # Name every existing device (or merged MAC) with a remembered name, and those matched by IP only.
    count = store.apply_imported_names()
    for row in rows:
        if row.applies and row.device is not None and not row.entry.mac:
            count += store.set_auto_name(row.device.mac, row.entry.hostname, names.IMPORT)
    return count
