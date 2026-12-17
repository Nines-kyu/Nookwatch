import ipaddress
from datetime import timedelta

from nookwatch.core import history, importer, merge, names, service
from nookwatch.core.importer import ImportEntry
from nookwatch.core.network import NetworkInfo
from nookwatch.core.scanner import scan
from nookwatch.core.service import ScanCycle
from nookwatch.core.settings import Settings
from nookwatch.core.storage import DEVICE_TYPES, Store
from tests.test_storage import LAPTOP, PHONE, ROUTER, FakeLookup, T0, result
from tests.test_thispc import silent_arp

NET = ipaddress.IPv4Network("192.168.1.0/24")
INFO = NetworkInfo("Wi-Fi", "", 1, "aa:aa:aa:00:00:01", "192.168.1.50", "192.168.1.1", NET)
OLD, NEW = "da:aa:aa:00:00:01", "da:bb:bb:00:00:02"


def record(store, *pairs, minutes=0):
    cycle = ScanCycle(INFO, result(*pairs, at=T0 + timedelta(minutes=minutes)),
                      service.gateway_hits(INFO, result(*pairs, at=T0)))
    return service.record(store, cycle, Settings())


def test_gateway_is_named_router_with_priority_between_mdns_and_netbios():
    assert names.rank(names.MDNS) > names.rank(names.GATEWAY) > names.rank(names.NETBIOS)
    with Store() as s:
        record(s, ("192.168.1.1", ROUTER), ("192.168.1.20", PHONE))
        d = s.device(ROUTER)
        assert (d.auto_name, d.auto_source) == ("Router (192.168.1.1)", names.GATEWAY)
        assert s.device(PHONE).auto_name == ""
        assert not s.set_auto_name(ROUTER, "nb", names.NETBIOS)
        assert s.set_auto_name(ROUTER, "ZTE-F670L", names.MDNS)
        record(s, ("192.168.1.1", ROUTER), minutes=5)  # a later scan doesn't take the better name away
        assert s.device(ROUTER).auto_name == "ZTE-F670L"


def test_gateway_hits_need_a_gateway_that_answered():
    r = result(("192.168.1.20", PHONE))
    assert service.gateway_hits(INFO, r) == []
    assert service.gateway_hits(NetworkInfo("", "", 0, "", "", "", NET), result(("192.168.1.1", ROUTER))) == []


def test_imported_names_are_applied_to_devices_that_join_later():
    with Store() as s:
        record(s, ("192.168.1.1", ROUTER))
        entries = [ImportEntry("Navis-iPhone", "192.168.1.20", PHONE, 1), ImportEntry("Laptop-X", "", LAPTOP, 2),
                   ImportEntry("no-mac", "192.168.1.9", "", 3)]
        rows = importer.preview(entries, s.devices())
        assert importer.apply(s, rows) == 0  # nobody matched yet
        assert s.imported_names() == {PHONE: "Navis-iPhone", LAPTOP: "Laptop-X"}  # IP-only lines can't be kept
        record(s, ("192.168.1.1", ROUTER), ("192.168.1.20", PHONE), minutes=5)
        d = s.device(PHONE)
        assert (d.auto_name, d.auto_source) == ("Navis-iPhone", names.IMPORT)
        assert s.device(LAPTOP) is None


def test_remembered_import_beats_mdns_and_reimport_updates_it():
    with Store() as s:
        s.remember_imports([(PHONE, "Old name")])
        s.remember_imports([(PHONE, "New  name")])
        assert s.imported_names() == {PHONE: "New name"}
        record(s, ("192.168.1.20", PHONE))
        s.set_auto_name(PHONE, "mdns-name", names.MDNS)
        assert s.device(PHONE).auto_name == "New name"


def test_remembered_import_follows_a_merged_mac():
    with Store() as s:
        record(s, ("192.168.1.10", OLD), ("192.168.1.77", NEW))
        s.merge_devices(NEW, OLD)
        s.remember_imports([(NEW, "Navis-iPhone")])
        assert s.apply_imported_names() == 1 and s.device(OLD).auto_name == "Navis-iPhone"
        assert s.apply_imported_names() == 0


def who(s, mac):
    i = merge.active(s.device(mac), s.aliases_of(mac))
    return i.mac, i.ip


def test_active_mac_is_the_one_that_answered_last_with_its_own_address():
    with Store() as s:
        record(s, ("192.168.1.10", OLD))
        record(s, ("192.168.1.77", NEW), minutes=5)
        s.merge_devices(NEW, OLD)
        assert who(s, OLD) == (NEW, "192.168.1.77")  # the merged MAC is the fresher one
        record(s, ("192.168.1.10", OLD), minutes=10)
        assert who(s, OLD) == (OLD, "192.168.1.10")
        record(s, ("192.168.1.10", OLD), ("192.168.1.78", NEW), minutes=15)  # both: own MAC wins
        assert who(s, OLD) == (OLD, "192.168.1.10")
        record(s, ("192.168.1.78", NEW), minutes=20)
        assert who(s, OLD) == (NEW, "192.168.1.78")


def test_every_mac_keeps_its_own_last_address_and_time():
    """The primary was last at .166, the merged MAC at .103, later: neither address leaks to the other."""
    with Store() as s:
        record(s, ("192.168.1.166", OLD))
        record(s, ("192.168.1.103", NEW), minutes=5)
        s.merge_devices(NEW, OLD)
        record(s, ("192.168.1.166", OLD), minutes=10)
        record(s, ("192.168.1.103", NEW), minutes=15)
        infos = {i.mac: i for i in merge.mac_infos(s.device(OLD), s.aliases_of(OLD))}
        assert (infos[OLD].ip, infos[OLD].seen) == ("192.168.1.166", T0 + timedelta(minutes=10))
        assert (infos[NEW].ip, infos[NEW].seen) == ("192.168.1.103", T0 + timedelta(minutes=15))
        assert infos[OLD].primary and not infos[NEW].primary
        assert who(s, OLD) == (NEW, "192.168.1.103")  # the header pairs the MAC with *its* address
        record(s, ("192.168.1.166", OLD), minutes=20)
        assert who(s, OLD) == (OLD, "192.168.1.166")
        assert s.aliases_of(OLD)[0].last_ip == "192.168.1.103"


def test_merging_pins_the_primary_address_before_the_fresher_alias_takes_over_the_device_level_one():
    with Store() as s:
        record(s, ("192.168.1.166", OLD))
        record(s, ("192.168.1.103", NEW), minutes=5)
        s.merge_devices(NEW, OLD)
        d = s.device(OLD)
        assert (d.last_ip, d.own_ip, d.own_seen) == ("192.168.1.103", "192.168.1.166", T0)
        s.unmerge(NEW)  # unmerging hands each MAC its own address back
        assert (s.device(NEW).last_ip, s.device(NEW).own_ip) == ("192.168.1.103", "192.168.1.103")


def test_chained_merge_keeps_the_sources_own_address_in_its_alias():
    with Store() as s:
        record(s, ("192.168.1.166", OLD), ("192.168.1.5", LAPTOP))
        record(s, ("192.168.1.103", NEW), minutes=5)
        s.merge_devices(NEW, OLD)
        record(s, ("192.168.1.166", OLD), minutes=10)
        s.merge_devices(OLD, LAPTOP)
        infos = {i.mac: (i.ip) for i in merge.mac_infos(s.device(LAPTOP), s.aliases_of(LAPTOP))}
        assert infos[OLD] == "192.168.1.166" and infos[NEW] == "192.168.1.103"


def test_v5_database_backfills_own_addresses_and_remembers_old_imports(tmp_path):
    import sqlite3

    from nookwatch.core import storage

    path = tmp_path / "v5.db"
    conn = sqlite3.connect(path)
    conn.executescript("".join(storage.MIGRATIONS[:5]) + "PRAGMA user_version = 5;")
    t = "2026-12-02T10:00:00+00:00"
    for mac, ip, src in ((OLD, "192.168.1.9", ""), (NEW, "192.168.1.8", "import"), (LAPTOP, "192.168.1.5", "")):
        conn.execute("INSERT INTO devices (mac, last_ip, first_seen, last_seen, auto_name, auto_source)"
                     " VALUES (?, ?, ?, ?, ?, ?)", (mac, ip, t, t, "imp" if src else "", src))
    conn.execute("INSERT INTO device_aliases (alias_mac, mac, merged_at, last_ip, last_seen) VALUES (?, ?, ?, ?, ?)",
                 ("da:cc:cc:00:00:03", LAPTOP, t, "192.168.1.7", t))
    conn.execute("INSERT INTO sessions (mac, started_at, ended_at) VALUES (?, ?, ?)",
                 (LAPTOP, "2026-12-01T10:00:00+00:00", "2026-12-01T12:00:00+00:00"))
    conn.commit()
    conn.close()
    with Store(path) as s:
        assert (s.device(OLD).own_ip, s.device(NEW).own_ip) == ("192.168.1.9", "192.168.1.8")
        merged = s.device(LAPTOP)  # merged before: address unknown, time = end of its last session
        assert (merged.own_ip, merged.own_seen.isoformat()) == ("", "2026-12-01T12:00:00+00:00")
        assert s.imported_names() == {NEW: "imp"}


def test_timeline_slices_keep_the_spans_for_hover_hints():
    now = T0 + timedelta(hours=10)
    item = history.Interval(T0 + timedelta(hours=1), T0 + timedelta(hours=2))
    day = history.daily_slices([item], 1, now, tz=T0.tzinfo)[0]
    assert day.spans == (item,) and len(day.segments) == 1


def test_device_type_presets():
    assert DEVICE_TYPES[0] == ""
    assert DEVICE_TYPES[1:] == ["Phone", "Laptop", "PC", "Tablet", "TV", "Camera", "Console", "Router",
                                "Smart device", "Printer", "Other"]


def test_remembered_names_reach_existing_unnamed_devices_on_the_next_scan():
    """A device that is already in the list without a name (e.g. 7a:80:... in a real database) gets the
    remembered import name too, not only devices created after the import."""
    with Store() as s:
        record(s, ("192.168.1.117", PHONE), ("192.168.1.1", ROUTER))
        assert s.device(PHONE).auto_name == "" and s.device(PHONE).online
        s.remember_imports([(PHONE, "realme-5-Pro")])  # e.g. restored/backfilled pairs
        record(s, ("192.168.1.117", PHONE), ("192.168.1.1", ROUTER), minutes=5)
        d = s.device(PHONE)
        assert (d.auto_name, d.auto_source) == ("realme-5-Pro", names.IMPORT)


def test_import_apply_names_existing_devices_even_when_the_preview_skipped_them():
    with Store() as s:
        record(s, ("192.168.1.117", PHONE))
        s.set_auto_name(PHONE, "mdns-name", names.MDNS)
        rows = importer.preview([ImportEntry("realme-5-Pro", "", PHONE, 1)], s.devices())
        assert importer.apply(s, rows) == 1
        assert s.device(PHONE).auto_name == "realme-5-Pro"
        # IP-only lines still name the device they match today
        rows = importer.preview([ImportEntry("by-ip", "192.168.1.117", "", 2)], s.devices())
        assert importer.apply(s, rows) == 1 and s.device(PHONE).auto_name == "by-ip"
