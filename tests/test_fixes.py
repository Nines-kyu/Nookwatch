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


def test_active_mac_is_the_one_that_answered_last():
    with Store() as s:
        record(s, ("192.168.1.10", OLD))
        record(s, ("192.168.1.77", NEW), minutes=5)
        s.merge_devices(NEW, OLD)
        d = s.device(OLD)
        assert merge.active_mac(d, s.aliases_of(OLD)) == NEW  # the merged MAC is the fresher one
        record(s, ("192.168.1.10", OLD), minutes=10)
        d = s.device(OLD)
        assert merge.active_mac(d, s.aliases_of(OLD)) == OLD
        record(s, ("192.168.1.10", OLD), ("192.168.1.78", NEW), minutes=15)  # both: own MAC wins
        assert merge.active_mac(s.device(OLD), s.aliases_of(OLD)) == OLD
        record(s, ("192.168.1.78", NEW), minutes=20)
        assert merge.active_mac(s.device(OLD), s.aliases_of(OLD)) == NEW


def test_timeline_slices_keep_the_spans_for_hover_hints():
    now = T0 + timedelta(hours=10)
    item = history.Interval(T0 + timedelta(hours=1), T0 + timedelta(hours=2))
    day = history.daily_slices([item], 1, now, tz=T0.tzinfo)[0]
    assert day.spans == (item,) and len(day.segments) == 1


def test_device_type_presets():
    assert DEVICE_TYPES[0] == ""
    assert DEVICE_TYPES[1:] == ["Phone", "Laptop", "PC", "Tablet", "TV", "Camera", "Console", "Router",
                                "Smart device", "Printer", "Other"]
