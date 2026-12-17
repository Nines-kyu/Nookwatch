import sqlite3

import pytest

from nookwatch.core import names, storage
from nookwatch.core.storage import Store
from tests.test_storage import LAPTOP, PHONE, ROUTER, FakeLookup, result


@pytest.fixture
def store():
    s = Store()
    s.apply_scan(result(("192.168.1.1", ROUTER), ("192.168.1.20", PHONE)), lookup=FakeLookup())
    yield s
    s.close()


def test_v1_database_keeps_names_as_custom_names(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript(storage.MIGRATIONS[0] + "PRAGMA user_version = 1;")
    conn.execute(
        "INSERT INTO devices (mac, last_ip, name, owner, first_seen, last_seen) VALUES (?, ?, ?, ?, ?, ?)",
        (LAPTOP, "192.168.1.5", "Navi's laptop", "Navi", "2026-12-01T10:00:00+00:00", "2026-12-01T10:00:00+00:00"),
    )
    conn.commit()
    conn.close()

    with Store(path) as s:
        assert s.schema_version == len(storage.MIGRATIONS)
        d = s.device(LAPTOP)
        assert (d.name, d.owner, d.auto_name, d.auto_source) == ("Navi's laptop", "Navi", "", "")
        assert d.display_name == "Navi's laptop" and not d.name_is_auto


def test_custom_name_wins_over_auto_name(store):
    assert store.set_auto_name(ROUTER, "ZTE-Router", names.MDNS)
    d = store.device(ROUTER)
    assert (d.display_name, d.name_is_auto, d.auto_source) == ("ZTE-Router", True, names.MDNS)
    store.update_device(ROUTER, name="Router")
    d = store.device(ROUTER)
    assert (d.display_name, d.name_is_auto, d.auto_name) == ("Router", False, "ZTE-Router")
    store.update_device(ROUTER, name="")  # clearing the custom name falls back to the auto name
    assert store.device(ROUTER).display_name == "ZTE-Router"


def test_lower_priority_source_never_overwrites_higher(store):
    assert store.set_auto_name(PHONE, "from-netbios", names.NETBIOS)
    assert store.set_auto_name(PHONE, "from-mdns", names.MDNS)
    assert store.set_auto_name(PHONE, "from-import", names.IMPORT)
    assert not store.set_auto_name(PHONE, "late-mdns", names.MDNS)
    assert not store.set_auto_name(PHONE, "late-netbios", names.NETBIOS)
    d = store.device(PHONE)
    assert (d.auto_name, d.auto_source) == ("from-import", names.IMPORT)
    assert store.set_auto_name(PHONE, "newer-import", names.IMPORT)  # same source updates
    assert store.set_auto_name(PHONE, "This PC (X)", names.THIS_PC)  # highest rank


def test_set_auto_name_edge_cases(store):
    assert not store.set_auto_name("ff:ff:ff:ff:ff:01", "x", names.MDNS)  # unknown device
    assert not store.set_auto_name(ROUTER, "   ", names.MDNS)
    assert store.set_auto_name(ROUTER, "  Spaced   out  ", names.MDNS)
    assert store.device(ROUTER).auto_name == "Spaced out"
    assert not store.set_auto_name(ROUTER, "Spaced out", names.MDNS)  # unchanged


def test_unnamed_macs(store):
    assert store.unnamed_macs() == {ROUTER, PHONE}
    store.set_auto_name(ROUTER, "r", names.MDNS)
    store.update_device(PHONE, name="Phone")
    assert store.unnamed_macs() == set()
