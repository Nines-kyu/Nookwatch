from datetime import datetime, timedelta, timezone

import pytest

from nookwatch.core import merge, names
from nookwatch.core.storage import Store
from tests.test_storage import LAPTOP, PHONE, ROUTER, FakeLookup, T0, result

OLD_PHONE = "da:aa:aa:00:00:01"  # private MACs
NEW_PHONE = "da:bb:bb:00:00:02"


@pytest.fixture
def store():
    s = Store()
    lookup = FakeLookup()
    s.apply_scan(result(("192.168.1.10", OLD_PHONE), ("192.168.1.1", ROUTER), ("192.168.1.5", LAPTOP), at=T0),
                 lookup=lookup)
    yield s
    s.close()


def scan_at(store, minutes, *pairs):
    return store.apply_scan(result(*pairs, at=T0 + timedelta(minutes=minutes)), lookup=FakeLookup(), offline_after=1)


def test_merge_keeps_target_labels_and_aliases_the_source(store):
    store.update_device(OLD_PHONE, name="Navi's phone", owner="Navi", notes="blue case", known=True)
    scan_at(store, 10, ("192.168.1.1", ROUTER), ("192.168.1.5", LAPTOP), ("192.168.1.77", NEW_PHONE))
    store.update_device(NEW_PHONE, name="temp", notes="new one")
    store.merge_devices(NEW_PHONE, OLD_PHONE)

    assert store.device(NEW_PHONE) is None
    d = store.device(OLD_PHONE)
    assert (d.name, d.owner, d.notes, d.known) == ("Navi's phone", "Navi", "blue case", True)  # target's labels
    assert (d.last_ip, d.online, d.last_seen) == ("192.168.1.77", True, T0 + timedelta(minutes=10))  # fresher MAC
    assert [a.alias_mac for a in store.aliases_of(OLD_PHONE)] == [NEW_PHONE]
    assert store.aliases() == {NEW_PHONE: OLD_PHONE} and store.canonical(NEW_PHONE) == OLD_PHONE
    assert store.canonical(LAPTOP) == LAPTOP


def test_sightings_of_either_mac_update_the_same_device(store):
    scan_at(store, 10, ("192.168.1.77", NEW_PHONE))
    store.merge_devices(NEW_PHONE, OLD_PHONE)
    out = scan_at(store, 20, ("192.168.1.78", NEW_PHONE))  # alias seen
    assert out.new_devices == [] and [d.mac for d in store.devices()].count(NEW_PHONE) == 0
    d = store.device(OLD_PHONE)
    assert (d.last_ip, d.online) == ("192.168.1.78", True)
    assert store.aliases_of(OLD_PHONE)[0].last_ip == "192.168.1.78"

    scan_at(store, 30, ("192.168.1.10", OLD_PHONE), ("192.168.1.78", NEW_PHONE))  # both at once: own MAC's IP wins
    assert store.device(OLD_PHONE).last_ip == "192.168.1.10"

    out = scan_at(store, 40)  # neither: one miss is enough (offline_after=1)
    assert out.went_offline.count(OLD_PHONE) == 1 and not store.device(OLD_PHONE).online
    out = scan_at(store, 50, ("192.168.1.79", NEW_PHONE))
    assert out.came_online == [OLD_PHONE] and store.device(OLD_PHONE).online
    assert store.device(OLD_PHONE).missed_scans == 0


def test_a_device_that_only_answers_through_its_alias_is_not_marked_missing(store):
    scan_at(store, 10, ("192.168.1.77", NEW_PHONE))
    store.merge_devices(NEW_PHONE, OLD_PHONE)
    for minute in (20, 30, 40):
        out = scan_at(store, minute, ("192.168.1.77", NEW_PHONE))
        assert out.went_offline == []
    assert store.device(OLD_PHONE).online


def test_merge_validation(store):
    with pytest.raises(ValueError):
        store.merge_devices(OLD_PHONE, OLD_PHONE)
    with pytest.raises(ValueError):
        store.merge_devices(OLD_PHONE, "ff:ff:ff:ff:ff:01")
    with pytest.raises(ValueError):
        store.unmerge(OLD_PHONE)


def test_chained_merge_moves_existing_aliases(store):
    scan_at(store, 10, ("192.168.1.77", NEW_PHONE))
    store.merge_devices(NEW_PHONE, OLD_PHONE)
    store.merge_devices(OLD_PHONE, LAPTOP)  # the target of the first merge is itself merged away
    assert store.aliases() == {OLD_PHONE: LAPTOP, NEW_PHONE: LAPTOP}
    assert sorted(a.alias_mac for a in store.aliases_of(LAPTOP)) == sorted([OLD_PHONE, NEW_PHONE])


def test_unmerge_restores_the_original_device(store):
    store.update_device(OLD_PHONE, name="Old", known=True)
    scan_at(store, 10, ("192.168.1.77", NEW_PHONE))
    store.update_device(NEW_PHONE, name="New one", owner="Sam", notes="n", type="Phone")
    first_seen = store.device(NEW_PHONE).first_seen
    store.merge_devices(NEW_PHONE, OLD_PHONE)
    scan_at(store, 20, ("192.168.1.80", NEW_PHONE))

    restored = store.unmerge(NEW_PHONE)
    assert (restored.name, restored.owner, restored.notes, restored.type) == ("New one", "Sam", "n", "Phone")
    assert (restored.first_seen, restored.last_ip, restored.known, restored.private_mac) == (
        first_seen, "192.168.1.80", False, True)
    assert store.aliases() == {} and store.canonical(NEW_PHONE) == NEW_PHONE
    assert store.device(OLD_PHONE).name == "Old"
    out = scan_at(store, 30, ("192.168.1.80", NEW_PHONE))  # a normal device again
    assert out.new_devices == [] and store.device(NEW_PHONE).online


def test_forgetting_the_device_forgets_its_aliases(store):
    scan_at(store, 10, ("192.168.1.77", NEW_PHONE))
    store.merge_devices(NEW_PHONE, OLD_PHONE)
    store.delete_device(OLD_PHONE)
    assert store.aliases() == {}
    out = scan_at(store, 20, ("192.168.1.77", NEW_PHONE))
    assert out.new_devices == [NEW_PHONE]


def test_names_follow_aliases(store):
    scan_at(store, 10, ("192.168.1.77", NEW_PHONE))
    store.merge_devices(NEW_PHONE, OLD_PHONE)
    assert store.set_auto_name(NEW_PHONE, "Navis-iPhone", names.MDNS)  # a hit found under the alias MAC
    assert store.device(OLD_PHONE).auto_name == "Navis-iPhone"
    assert NEW_PHONE in store.named_macs() and OLD_PHONE in store.named_macs()  # no NetBIOS query for it


def test_v2_database_migrates_to_aliases(tmp_path):
    from nookwatch.core import storage
    import sqlite3

    path = tmp_path / "v2.db"
    conn = sqlite3.connect(path)
    conn.executescript("".join(storage.MIGRATIONS[:2]) + "PRAGMA user_version = 2;")
    conn.close()
    with Store(path) as s:
        assert s.schema_version == len(storage.MIGRATIONS) and s.aliases() == {}


# ---------------------------------------------------------------- suggestions

def dev(store, mac, **changes):
    store.update_device(mac, **changes)
    return store.device(mac)


def test_suggests_same_name_across_private_macs(store):
    store.update_device(OLD_PHONE, name="Navi's iPhone")
    scan_at(store, 10, ("192.168.1.1", ROUTER), ("192.168.1.5", LAPTOP), ("192.168.1.77", NEW_PHONE))
    store.set_auto_name(NEW_PHONE, "Navis-iPhone", names.MDNS)
    devices = store.devices()
    by_mac = {d.mac: d for d in devices}
    assert [d.mac for d in merge.suggest(by_mac[NEW_PHONE], devices)] == [OLD_PHONE]
    assert [d.mac for d in merge.suggest(by_mac[OLD_PHONE], devices)] == [NEW_PHONE]
    assert set(merge.suggestions(devices)) == {OLD_PHONE, NEW_PHONE}


def test_no_suggestion_when_both_online_names_short_or_not_private(store):
    store.update_device(OLD_PHONE, name="Navi's iPhone")
    store.update_device(LAPTOP, name="Navis iPhone")  # same name; OLD_PHONE is private, LAPTOP is not
    scan_at(store, 10, ("192.168.1.10", OLD_PHONE), ("192.168.1.5", LAPTOP))
    devices = store.devices()
    by_mac = {d.mac: d for d in devices}
    assert merge.suggest(by_mac[OLD_PHONE], devices) == []  # both online at once
    store.update_device(ROUTER, name="TV")
    store.update_device(LAPTOP, name="TV")
    devices = store.devices()
    assert merge.suggest({d.mac: d for d in devices}[ROUTER], devices) == []  # too short, and no private MAC


def test_this_pc_names_never_hint(store):
    store.set_auto_name(OLD_PHONE, "This PC (NAVI)", names.THIS_PC)
    store.set_auto_name(LAPTOP, "This PC (NAVI)", names.THIS_PC)
    assert merge.suggestions(store.devices()) == {}
