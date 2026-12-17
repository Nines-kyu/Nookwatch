"""SQLite storage: devices (MAC is the identity) and scan runs."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from nookwatch.core import names, paths, vendor
from nookwatch.core.scanner import ScanResult

# Each entry upgrades the schema by one version (PRAGMA user_version). Append only.
MIGRATIONS: list[str] = [
    """
    CREATE TABLE devices (
        mac           TEXT PRIMARY KEY,
        last_ip       TEXT NOT NULL DEFAULT '',
        vendor        TEXT,             -- NULL: not looked up yet; '': unknown
        private_mac   INTEGER NOT NULL DEFAULT 0,
        name          TEXT NOT NULL DEFAULT '',
        owner         TEXT NOT NULL DEFAULT '',
        type          TEXT NOT NULL DEFAULT '',
        known         INTEGER NOT NULL DEFAULT 0,
        notes         TEXT NOT NULL DEFAULT '',
        first_seen    TEXT NOT NULL,
        last_seen     TEXT NOT NULL,
        online        INTEGER NOT NULL DEFAULT 1,
        missed_scans  INTEGER NOT NULL DEFAULT 0,
        notified_at   TEXT,
        acknowledged  INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE scan_runs (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        started_at     TEXT NOT NULL,
        finished_at    TEXT NOT NULL,
        network        TEXT NOT NULL DEFAULT '',
        hosts_scanned  INTEGER NOT NULL DEFAULT 0,
        devices_found  INTEGER NOT NULL DEFAULT 0,
        new_devices    INTEGER NOT NULL DEFAULT 0,
        error          TEXT NOT NULL DEFAULT ''
    );
    """,
    # v2: automatic names (kept apart from the user's own `name`, which always wins).
    """
    ALTER TABLE devices ADD COLUMN auto_name   TEXT NOT NULL DEFAULT '';
    ALTER TABLE devices ADD COLUMN auto_source TEXT NOT NULL DEFAULT '';
    """,
    # v3: merged devices. A private-MAC device that was merged keeps its old MAC as an alias of the target.
    """
    CREATE TABLE device_aliases (
        alias_mac  TEXT PRIMARY KEY,
        mac        TEXT NOT NULL REFERENCES devices(mac) ON DELETE CASCADE,
        merged_at  TEXT NOT NULL,
        last_ip    TEXT NOT NULL DEFAULT '',
        last_seen  TEXT,
        snapshot   TEXT NOT NULL DEFAULT '{}'  -- the merged device's row, so Unmerge can restore it
    );
    CREATE INDEX idx_device_aliases_mac ON device_aliases(mac);
    """,
    # v4: online/offline sessions. `mac` is the device's MAC at the time (no foreign key: sessions recorded
    # under a merged MAC stay with that MAC, so Unmerge hands them back).
    """
    CREATE TABLE sessions (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        mac         TEXT NOT NULL,
        started_at  TEXT NOT NULL,
        ended_at    TEXT                -- NULL while the device is online
    );
    CREATE INDEX idx_sessions_mac ON sessions(mac, started_at);
    CREATE INDEX idx_sessions_ended ON sessions(ended_at);
    INSERT INTO sessions (mac, started_at) SELECT mac, last_seen FROM devices WHERE online = 1;
    """,
    # v5: MAC -> name pairs from router imports, so a device that joins later still gets its name.
    """
    CREATE TABLE imported_names (
        mac          TEXT PRIMARY KEY,
        name         TEXT NOT NULL,
        imported_at  TEXT NOT NULL
    );
    """,
    # v6: each MAC keeps its own last address. `last_ip`/`last_seen` stay the device's latest over all its
    # MACs; `own_ip`/`own_seen` are the primary MAC's own (aliases keep theirs in device_aliases).
    # Names imported before they were remembered are remembered now.
    """
    ALTER TABLE devices ADD COLUMN own_ip   TEXT NOT NULL DEFAULT '';
    ALTER TABLE devices ADD COLUMN own_seen TEXT;
    UPDATE devices SET own_ip = last_ip, own_seen = last_seen WHERE mac NOT IN (SELECT mac FROM device_aliases);
    -- Merged before this version: the primary's own address wasn't kept. Its last answer is the end of its
    -- last closed session; the address is unknown.
    UPDATE devices SET own_seen = (SELECT MAX(ended_at) FROM sessions
                                   WHERE sessions.mac = devices.mac AND ended_at IS NOT NULL)
        WHERE mac IN (SELECT mac FROM device_aliases);
    INSERT OR IGNORE INTO imported_names (mac, name, imported_at)
        SELECT mac, auto_name, datetime('now') FROM devices WHERE auto_source = 'import' AND auto_name != '';
    """,
]

EDITABLE_FIELDS = {"name", "owner", "type", "known", "notes", "acknowledged"}
DEVICE_TYPES = ["", "Phone", "Laptop", "PC", "Tablet", "TV", "Camera", "Console", "Router", "Smart device",
                "Printer", "Other"]


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def parse_time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Device:
    mac: str
    last_ip: str
    vendor: str
    private_mac: bool
    name: str
    owner: str
    type: str
    known: bool
    notes: str
    first_seen: datetime
    last_seen: datetime
    online: bool
    missed_scans: int
    notified_at: datetime | None
    acknowledged: bool
    auto_name: str = ""
    auto_source: str = ""
    own_ip: str = ""  # the primary MAC's own last address and time (last_ip/last_seen cover all its MACs)
    own_seen: datetime | None = None

    @property
    def display_name(self) -> str:
        """What the Name column shows: the user's name if there is one, else the automatic name."""
        return self.name or self.auto_name

    @property
    def name_is_auto(self) -> bool:
        return not self.name and bool(self.auto_name)

    @property
    def maker(self) -> str:
        return vendor.PRIVATE_MAC if self.private_mac else (self.vendor or "")

    @property
    def is_new(self) -> bool:
        """Not marked known and not yet acknowledged."""
        return not self.known and not self.acknowledged

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Device":
        return cls(
            mac=row["mac"], last_ip=row["last_ip"], vendor=row["vendor"] or "",
            private_mac=bool(row["private_mac"]), name=row["name"], owner=row["owner"], type=row["type"],
            known=bool(row["known"]), notes=row["notes"], first_seen=parse_time(row["first_seen"]),
            last_seen=parse_time(row["last_seen"]), online=bool(row["online"]),
            missed_scans=row["missed_scans"], notified_at=parse_time(row["notified_at"]),
            acknowledged=bool(row["acknowledged"]), auto_name=row["auto_name"], auto_source=row["auto_source"],
            own_ip=row["own_ip"], own_seen=parse_time(row["own_seen"]),
        )


@dataclass
class Alias:
    """A MAC that was merged into another device and still maps to it."""

    alias_mac: str
    mac: str  # the device it belongs to
    merged_at: datetime
    last_ip: str
    last_seen: datetime | None
    snapshot: dict


@dataclass
class Session:
    """One stretch of a device being online. `ended_at` is None while it still is."""

    mac: str
    started_at: datetime
    ended_at: datetime | None


@dataclass
class ScanRun:
    id: int
    started_at: datetime
    finished_at: datetime
    network: str
    hosts_scanned: int
    devices_found: int
    new_devices: int
    error: str


@dataclass
class ApplyOutcome:
    run_id: int
    new_devices: list[str] = field(default_factory=list)  # MACs seen for the first time
    came_online: list[str] = field(default_factory=list)  # known-before MACs back online
    went_offline: list[str] = field(default_factory=list)


class Store:
    def __init__(self, path: Path | str | None = None):
        self.path = str(path or paths.db_path())
        self.conn = sqlite3.connect(self.path, timeout=10)
        try:
            self.conn.row_factory = sqlite3.Row
            if self.path != ":memory:":
                self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.migrate()
        except Exception:
            self.conn.close()
            raise

    # -------------------------------------------------------------- lifecycle

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    @property
    def schema_version(self) -> int:
        return self.conn.execute("PRAGMA user_version").fetchone()[0]

    def migrate(self) -> None:
        current = self.schema_version
        if current > len(MIGRATIONS):
            raise RuntimeError(f"Database schema v{current} is newer than this Nookwatch (v{len(MIGRATIONS)})")
        for version, script in enumerate(MIGRATIONS[current:], start=current + 1):
            # One transaction per migration, so a failure leaves the previous version intact.
            self.conn.executescript(f"BEGIN;\n{script}\nPRAGMA user_version = {version};\nCOMMIT;")

    # -------------------------------------------------------------- devices

    def devices(self) -> list[Device]:
        rows = self.conn.execute("SELECT * FROM devices ORDER BY online DESC, last_seen DESC")
        return [Device.from_row(r) for r in rows]

    def device(self, mac: str) -> Device | None:
        row = self.conn.execute("SELECT * FROM devices WHERE mac = ?", (mac,)).fetchone()
        return Device.from_row(row) if row else None

    def update_device(self, mac: str, **changes) -> None:
        unknown = set(changes) - EDITABLE_FIELDS
        if unknown:
            raise ValueError(f"Not editable: {', '.join(sorted(unknown))}")
        if changes.get("known"):
            changes["acknowledged"] = True  # marking a device known also acknowledges it
        values = {k: (int(v) if isinstance(v, bool) else v) for k, v in changes.items()}
        if not values:
            return
        assignments = ", ".join(f"{k} = ?" for k in values)
        with self.conn:
            self.conn.execute(f"UPDATE devices SET {assignments} WHERE mac = ?", (*values.values(), mac))

    def set_auto_name(self, mac: str, name: str, source: str) -> bool:
        """Store an automatic name. Returns True if it changed anything.

        A lower-ranked source never replaces a higher-ranked one (see `names.PRIORITY`).
        """
        name = " ".join(name.split())
        if not name:
            return False
        mac = self.canonical(mac)
        row = self.conn.execute("SELECT auto_name, auto_source FROM devices WHERE mac = ?", (mac,)).fetchone()
        if row is None or (row["auto_name"] and not names.may_replace(row["auto_source"], source)):
            return False
        if (row["auto_name"], row["auto_source"]) == (name, source):
            return False
        with self.conn:
            self.conn.execute("UPDATE devices SET auto_name = ?, auto_source = ? WHERE mac = ?", (name, source, mac))
        return True

    def named_macs(self) -> set[str]:
        """Devices that already have a custom or an automatic name."""
        rows = self.conn.execute(
            "SELECT mac FROM devices WHERE name != '' OR auto_name != ''"
            " UNION SELECT a.alias_mac FROM device_aliases a JOIN devices d ON d.mac = a.mac"
            " WHERE d.name != '' OR d.auto_name != ''"
        )
        return {r[0] for r in rows}

    # -------------------------------------------------------------- merging

    def aliases(self) -> dict[str, str]:
        """Every merged MAC mapped to the MAC of the device it belongs to."""
        return {r["alias_mac"]: r["mac"] for r in self.conn.execute("SELECT alias_mac, mac FROM device_aliases")}

    def canonical(self, mac: str) -> str:
        row = self.conn.execute("SELECT mac FROM device_aliases WHERE alias_mac = ?", (mac,)).fetchone()
        return row["mac"] if row else mac

    def aliases_of(self, mac: str) -> list[Alias]:
        rows = self.conn.execute("SELECT * FROM device_aliases WHERE mac = ? ORDER BY merged_at, alias_mac", (mac,))
        return [
            Alias(r["alias_mac"], r["mac"], parse_time(r["merged_at"]), r["last_ip"], parse_time(r["last_seen"]),
                  json.loads(r["snapshot"] or "{}"))
            for r in rows
        ]

    def merge_devices(self, source_mac: str, target_mac: str, now: datetime | None = None) -> None:
        """Fold `source` into `target`: the target keeps its labels, known flag, notes and history.

        The source's MAC becomes an alias of the target, so later sightings of either MAC update the
        same device. The source's own row is kept in the alias (as a snapshot) so it can be unmerged.
        """
        if source_mac == target_mac:
            raise ValueError("Can't merge a device into itself")
        source, target = self.device(source_mac), self.device(target_mac)
        if source is None or target is None:
            raise ValueError("Both devices must exist to merge them")
        row = dict(self.conn.execute("SELECT * FROM devices WHERE mac = ?", (source_mac,)).fetchone())
        # Each MAC keeps its own last address: the source's own goes to its alias row, and the target's own
        # is pinned before the device-level address may be replaced by the fresher source's.
        src_seen = source.own_seen or source.last_seen
        src_ip = source.own_ip if source.own_seen else source.last_ip
        with self.conn:
            self.conn.execute(
                "UPDATE devices SET own_ip = last_ip, own_seen = last_seen WHERE mac = ? AND own_seen IS NULL"
                " AND NOT EXISTS (SELECT 1 FROM device_aliases WHERE mac = devices.mac)", (target_mac,))
            self.conn.execute(
                "INSERT INTO device_aliases (alias_mac, mac, merged_at, last_ip, last_seen, snapshot)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (source_mac, target_mac, _iso(now or utcnow()), src_ip, _iso(src_seen), json.dumps(row)),
            )
            # Aliases the source already had now point at the target.
            self.conn.execute("UPDATE device_aliases SET mac = ? WHERE mac = ? AND alias_mac != ?",
                              (target_mac, source_mac, source_mac))
            self.conn.execute("DELETE FROM devices WHERE mac = ?", (source_mac,))  # (no alias rows point here now)
            # The device was around since the earlier first sighting; if the merged MAC is the
            # fresher one, its address and presence describe the device now.
            self.conn.execute("UPDATE devices SET first_seen = ? WHERE mac = ?",
                              (_iso(min(source.first_seen, target.first_seen)), target_mac))
            if source.last_seen > target.last_seen:
                self.conn.execute(
                    "UPDATE devices SET last_ip = ?, last_seen = ?, online = ?, missed_scans = ? WHERE mac = ?",
                    (source.last_ip, _iso(source.last_seen), int(source.online), source.missed_scans, target_mac),
                )
            # Sessions recorded under the source's MAC stay with that MAC (Unmerge returns them). An open one
            # is closed; the device itself carries on under the target's MAC if it is online.
            self._close_session(source_mac, _iso(source.last_seen))
            merged = self.conn.execute("SELECT online, last_seen FROM devices WHERE mac = ?", (target_mac,)).fetchone()
            has_open = self.conn.execute(
                "SELECT 1 FROM sessions WHERE mac = ? AND ended_at IS NULL", (target_mac,)).fetchone() is not None
            if merged["online"] and not has_open:
                self._open_session(target_mac, _iso(source.last_seen if source.online else target.last_seen))
            elif not merged["online"] and has_open:
                self._close_session(target_mac, merged["last_seen"])

    # -------------------------------------------------------------- imported names

    def remember_imports(self, pairs: Iterable[tuple[str, str]], now: datetime | None = None) -> int:
        """Remember (MAC, name) pairs from a router import; the newest import of a MAC wins."""
        ts = _iso(now or utcnow())
        rows = [(mac, " ".join(name.split()), ts) for mac, name in pairs if mac and " ".join(name.split())]
        with self.conn:
            self.conn.executemany(
                "INSERT INTO imported_names (mac, name, imported_at) VALUES (?, ?, ?)"
                " ON CONFLICT(mac) DO UPDATE SET name = excluded.name, imported_at = excluded.imported_at", rows)
        return len(rows)

    def imported_names(self) -> dict[str, str]:
        return {r["mac"]: r["name"] for r in self.conn.execute("SELECT mac, name FROM imported_names")}

    def apply_imported_names(self) -> int:
        """Give remembered import names to devices (or their merged MACs) that don't have them yet."""
        remembered = self.imported_names()
        if not remembered:
            return 0
        count = 0
        macs = {r["mac"]: r["mac"] for r in self.conn.execute("SELECT mac FROM devices")}
        macs.update(self.aliases())  # a merged MAC maps to its device
        for mac, device_mac in macs.items():
            name = remembered.get(mac)
            if name:
                count += self.set_auto_name(device_mac, name, names.IMPORT)
        return count

    def merge_many(self, target_mac: str, source_macs: Iterable[str]) -> int:
        """Merge several devices into one. Returns how many were merged."""
        count = 0
        for mac in source_macs:
            if mac != target_mac and self.device(mac) is not None:
                self.merge_devices(mac, target_mac)
                count += 1
        return count

    def unmerge(self, alias_mac: str) -> Device:
        """Split an alias back out into its own device, as it was when it was merged."""
        row = self.conn.execute("SELECT * FROM device_aliases WHERE alias_mac = ?", (alias_mac,)).fetchone()
        if row is None:
            raise ValueError(f"{alias_mac} is not a merged MAC")
        snap = json.loads(row["snapshot"] or "{}")
        now = _iso(utcnow())
        values = {
            "mac": alias_mac, "last_ip": row["last_ip"] or snap.get("last_ip", ""), "vendor": snap.get("vendor"),
            "private_mac": snap.get("private_mac", int(vendor.is_private_mac(alias_mac))),
            "name": snap.get("name", ""), "owner": snap.get("owner", ""), "type": snap.get("type", ""),
            "known": snap.get("known", 0), "notes": snap.get("notes", ""),
            "first_seen": snap.get("first_seen") or now, "last_seen": row["last_seen"] or snap.get("last_seen") or now,
            "online": 0, "missed_scans": 0, "notified_at": snap.get("notified_at"),
            "acknowledged": snap.get("acknowledged", 1), "auto_name": snap.get("auto_name", ""),
            "auto_source": snap.get("auto_source", ""),
        }
        values["own_ip"], values["own_seen"] = values["last_ip"], values["last_seen"]
        with self.conn:
            self.conn.execute("DELETE FROM device_aliases WHERE alias_mac = ?", (alias_mac,))
            self.conn.execute(
                f"INSERT INTO devices ({', '.join(values)}) VALUES ({', '.join('?' for _ in values)})",
                tuple(values.values()),
            )
        return self.device(alias_mac)

    def acknowledge(self, macs: Iterable[str]) -> None:
        with self.conn:
            self.conn.executemany("UPDATE devices SET acknowledged = 1 WHERE mac = ?", [(m,) for m in macs])

    def delete_device(self, mac: str) -> None:
        macs = [mac, *(a.alias_mac for a in self.aliases_of(mac))]
        with self.conn:
            self.conn.executemany("DELETE FROM sessions WHERE mac = ?", [(m,) for m in macs])
            self.conn.execute("DELETE FROM devices WHERE mac = ?", (mac,))

    def pending_count(self) -> int:
        """Devices not marked known and not yet acknowledged."""
        return self.conn.execute("SELECT COUNT(*) FROM devices WHERE known = 0 AND acknowledged = 0").fetchone()[0]

    def claim_alerts(self, now: datetime | None = None) -> list[Device]:
        """Online devices that are not known, not acknowledged and never alerted.

        They are marked as alerted, so each device is announced only once.
        """
        now = now or utcnow()
        rows = self.conn.execute(
            "SELECT * FROM devices WHERE online = 1 AND known = 0 AND acknowledged = 0 AND notified_at IS NULL"
            " ORDER BY first_seen"
        ).fetchall()
        devices = [Device.from_row(r) for r in rows]
        if devices:
            with self.conn:
                self.conn.executemany(
                    "UPDATE devices SET notified_at = ? WHERE mac = ?", [(_iso(now), d.mac) for d in devices]
                )
        return devices

    # -------------------------------------------------------------- scans

    def apply_scan(
        self,
        result: ScanResult,
        offline_after: int = 3,
        lookup: Callable[[Iterable[str]], dict[str, str]] = vendor.lookup_many,
        session_gap: timedelta = timedelta(minutes=30),
    ) -> ApplyOutcome:
        """Record a scan: upsert sighted devices, count misses for the rest and keep the online sessions.

        If a device last answered longer ago than `session_gap` (Nookwatch wasn't running), its old
        session is closed at that last answer instead of stretching across the gap.
        """
        offline_after = max(1, offline_after)
        existing = {r["mac"]: dict(r) for r in self.conn.execute("SELECT mac, online, vendor, last_seen FROM devices")}
        aliases = self.aliases()
        # A sighting of a merged MAC counts as a sighting of the device it was merged into.
        sightings = [(s, aliases.get(s.mac, s.mac)) for s in result.sightings]
        # The device's own MAC is applied last so its address wins if both MACs answered in one scan.
        sightings.sort(key=lambda pair: pair[0].mac == pair[1])
        need_vendor = [m for s, m in sightings if s.mac == m and (m not in existing or existing[m]["vendor"] is None)]
        vendors = lookup(need_vendor) if need_vendor else {}
        seen = {m for _s, m in sightings}
        outcome = ApplyOutcome(run_id=0)

        with self.conn:
            for s, mac in sightings:
                ts = _iso(s.seen_at)
                if s.mac != mac:  # seen under a merged MAC
                    self._seen(existing[mac], mac, s.seen_at, session_gap, outcome)
                    self.conn.execute(
                        "UPDATE devices SET last_ip = ?, last_seen = ?, online = 1, missed_scans = 0 WHERE mac = ?",
                        (s.ip, ts, mac),
                    )
                    self.conn.execute(
                        "UPDATE device_aliases SET last_ip = ?, last_seen = ? WHERE alias_mac = ?", (s.ip, ts, s.mac)
                    )
                    continue
                maker = vendors.get(mac)
                private = maker == vendor.PRIVATE_MAC or vendor.is_private_mac(mac)
                stored_vendor = "" if private else maker
                if mac not in existing:
                    self.conn.execute(
                        "INSERT INTO devices (mac, last_ip, vendor, private_mac, first_seen, last_seen, online,"
                        " own_ip, own_seen) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)",
                        (mac, s.ip, stored_vendor if stored_vendor is not None else "", int(private), ts, ts,
                         s.ip, ts),
                    )
                    outcome.new_devices.append(mac)
                    self._open_session(mac, ts)
                    existing[mac] = {"mac": mac, "online": 1, "vendor": stored_vendor, "last_seen": ts}
                else:
                    self._seen(existing[mac], mac, s.seen_at, session_gap, outcome)
                    self.conn.execute(
                        "UPDATE devices SET last_ip = ?, last_seen = ?, online = 1, missed_scans = 0,"
                        " own_ip = ?, own_seen = ?, vendor = COALESCE(vendor, ?), private_mac = ? WHERE mac = ?",
                        (s.ip, ts, s.ip, ts, stored_vendor, int(private), mac),
                    )

            if not result.cancelled:
                for mac, row in existing.items():
                    if mac in seen or not row["online"]:
                        continue
                    missed = self.conn.execute(
                        "UPDATE devices SET missed_scans = missed_scans + 1 WHERE mac = ? RETURNING missed_scans",
                        (mac,),
                    ).fetchone()[0]
                    if missed >= offline_after:
                        self.conn.execute("UPDATE devices SET online = 0 WHERE mac = ?", (mac,))
                        self._close_session(mac, row["last_seen"])  # it was last there when it last answered
                        outcome.went_offline.append(mac)

            cur = self.conn.execute(
                "INSERT INTO scan_runs (started_at, finished_at, network, hosts_scanned, devices_found, new_devices,"
                " error) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (_iso(result.started_at), _iso(result.finished_at), result.network, result.hosts_scanned,
                 len(result.sightings), len(outcome.new_devices), "cancelled" if result.cancelled else ""),
            )
            outcome.run_id = cur.lastrowid
        return outcome

    # -------------------------------------------------------------- history

    def _open_session(self, mac: str, ts: str) -> None:
        self.conn.execute("INSERT INTO sessions (mac, started_at) VALUES (?, ?)", (mac, ts))

    def _close_session(self, mac: str, ts: str) -> None:
        self.conn.execute(
            "UPDATE sessions SET ended_at = MAX(started_at, ?) WHERE mac = ? AND ended_at IS NULL", (ts, mac))

    def _seen(self, row: dict, mac: str, seen_at: datetime, gap: timedelta, outcome: ApplyOutcome) -> None:
        """A sighting of an existing device. `row` is this scan's running snapshot and is updated."""
        if not row["online"]:
            outcome.came_online.append(mac)
        self._note_presence(mac, row, seen_at, gap)
        row["online"], row["last_seen"] = 1, _iso(seen_at)

    def _note_presence(self, mac: str, before: dict, seen_at: datetime, gap: timedelta) -> None:
        """Start a session if the device wasn't online, or if it was silent for longer than `gap`."""
        ts = _iso(seen_at)
        has_open = self.conn.execute(
            "SELECT 1 FROM sessions WHERE mac = ? AND ended_at IS NULL", (mac,)).fetchone() is not None
        if before["online"] and has_open:
            if seen_at - parse_time(before["last_seen"]) <= gap:
                return
            self._close_session(mac, before["last_seen"])  # Nookwatch wasn't watching in between
        elif has_open:
            self._close_session(mac, before["last_seen"])
        self._open_session(mac, ts)

    def sessions(self, mac: str, since: datetime | None = None) -> list[Session]:
        """Sessions of a device, including those recorded under its merged MACs, oldest first.

        Sessions that ended before `since` are left out.
        """
        macs = [mac, *(a.alias_mac for a in self.aliases_of(mac))]
        marks = ", ".join("?" for _ in macs)
        query = f"SELECT mac, started_at, ended_at FROM sessions WHERE mac IN ({marks})"
        args: list = list(macs)
        if since is not None:
            query += " AND (ended_at IS NULL OR ended_at >= ?)"
            args.append(_iso(since))
        rows = self.conn.execute(query + " ORDER BY started_at, id", args)
        return [Session(r["mac"], parse_time(r["started_at"]), parse_time(r["ended_at"])) for r in rows]

    def scan_times(self, since: datetime) -> list[datetime]:
        """Start times of the successful scans since `since`, oldest first."""
        rows = self.conn.execute(
            "SELECT started_at FROM scan_runs WHERE error = '' AND started_at >= ? ORDER BY started_at", (_iso(since),))
        return [parse_time(r["started_at"]) for r in rows]

    def prune(self, retention_days: int, now: datetime | None = None) -> int:
        """Drop history older than the retention period. Returns the number of sessions removed."""
        cutoff = _iso((now or utcnow()) - timedelta(days=max(1, retention_days)))
        with self.conn:
            removed = self.conn.execute("DELETE FROM sessions WHERE ended_at IS NOT NULL AND ended_at < ?",
                                        (cutoff,)).rowcount
            self.conn.execute(
                "DELETE FROM scan_runs WHERE finished_at < ? AND id != (SELECT MAX(id) FROM scan_runs)", (cutoff,))
        return removed

    def record_failed_scan(self, started_at: datetime, error: str, network: str = "") -> int:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO scan_runs (started_at, finished_at, network, error) VALUES (?, ?, ?, ?)",
                (_iso(started_at), _iso(utcnow()), network, error or "error"),
            )
        return cur.lastrowid

    def scan_runs(self, limit: int = 50) -> list[ScanRun]:
        rows = self.conn.execute("SELECT * FROM scan_runs ORDER BY id DESC LIMIT ?", (limit,))
        return [
            ScanRun(r["id"], parse_time(r["started_at"]), parse_time(r["finished_at"]), r["network"],
                    r["hosts_scanned"], r["devices_found"], r["new_devices"], r["error"])
            for r in rows
        ]

    def last_scan(self) -> ScanRun | None:
        runs = self.scan_runs(limit=1)
        return runs[0] if runs else None
