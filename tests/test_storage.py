from datetime import datetime, timedelta, timezone

import pytest

from nookwatch.core import storage
from nookwatch.core.scanner import ScanResult, Sighting
from nookwatch.core.storage import Store
from nookwatch.core.vendor import PRIVATE_MAC

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
ROUTER = "00:11:22:33:44:01"
PHONE = "da:11:22:33:44:02"  # private MAC
LAPTOP = "3c:22:fb:00:00:03"


def result(*pairs, at=T0, cancelled=False):
    return ScanResult(
        network="192.168.1.0/24", started_at=at, finished_at=at + timedelta(seconds=3), hosts_scanned=254,
        sightings=[Sighting(ip, mac, at, "arp") for ip, mac in pairs], cancelled=cancelled,
    )


class FakeLookup:
    def __init__(self):
        self.calls = []

    def __call__(self, macs):
        macs = list(macs)
        self.calls.append(macs)
        names = {ROUTER: "Acme Networks", LAPTOP: "Apple, Inc."}
        return {m: (PRIVATE_MAC if m == PHONE else names.get(m, "")) for m in macs}


@pytest.fixture
def store():
    s = Store()
    yield s
    s.close()


def test_migrations_and_default_location(store, isolated_data_dir):
    assert store.schema_version == len(storage.MIGRATIONS)
    assert (isolated_data_dir / "nookwatch.db").exists()
    store.migrate()  # idempotent
    assert store.schema_version == len(storage.MIGRATIONS)


def test_newer_schema_is_refused(tmp_path):
    path = tmp_path / "x.db"
    s = Store(path)
    s.conn.execute("PRAGMA user_version = 99")
    s.close()
    with pytest.raises(RuntimeError, match="newer"):
        Store(path)


def test_first_scan_inserts_devices_with_vendor(store):
    lookup = FakeLookup()
    outcome = store.apply_scan(result(("192.168.1.1", ROUTER), ("192.168.1.20", PHONE)), lookup=lookup)
    assert sorted(outcome.new_devices) == sorted([ROUTER, PHONE])
    router = store.device(ROUTER)
    assert router.vendor == "Acme Networks" and router.maker == "Acme Networks"
    assert router.last_ip == "192.168.1.1" and router.online and router.first_seen == T0
    phone = store.device(PHONE)
    assert phone.private_mac and phone.maker == PRIVATE_MAC
    assert store.last_scan().devices_found == 2 and store.last_scan().new_devices == 2


def test_vendor_looked_up_only_once(store):
    lookup = FakeLookup()
    store.apply_scan(result(("192.168.1.1", ROUTER)), lookup=lookup)
    store.apply_scan(result(("192.168.1.1", ROUTER), at=T0 + timedelta(minutes=5)), lookup=lookup)
    assert lookup.calls == [[ROUTER]]


def test_rescan_updates_ip_and_last_seen_but_not_first_seen(store):
    store.apply_scan(result(("192.168.1.1", ROUTER)), lookup=FakeLookup())
    later = T0 + timedelta(minutes=5)
    outcome = store.apply_scan(result(("192.168.1.9", ROUTER), at=later), lookup=FakeLookup())
    assert outcome.new_devices == []
    d = store.device(ROUTER)
    assert d.last_ip == "192.168.1.9" and d.last_seen == later and d.first_seen == T0


def test_offline_only_after_n_missed_scans(store):
    store.apply_scan(result(("192.168.1.1", ROUTER), ("192.168.1.20", PHONE)), lookup=FakeLookup())
    for i in range(1, 3):
        outcome = store.apply_scan(result(("192.168.1.1", ROUTER), at=T0 + timedelta(minutes=5 * i)),
                                   offline_after=3, lookup=FakeLookup())
        assert outcome.went_offline == []
        assert store.device(PHONE).online and store.device(PHONE).missed_scans == i
    outcome = store.apply_scan(result(("192.168.1.1", ROUTER), at=T0 + timedelta(minutes=15)),
                               offline_after=3, lookup=FakeLookup())
    assert outcome.went_offline == [PHONE]
    assert not store.device(PHONE).online

    outcome = store.apply_scan(result(("192.168.1.20", PHONE), at=T0 + timedelta(minutes=20)), lookup=FakeLookup())
    assert outcome.came_online == [PHONE]
    phone = store.device(PHONE)
    assert phone.online and phone.missed_scans == 0


def test_sighting_resets_missed_count(store):
    store.apply_scan(result(("192.168.1.20", PHONE)), lookup=FakeLookup())
    store.apply_scan(result(), lookup=FakeLookup())
    store.apply_scan(result(), lookup=FakeLookup())
    store.apply_scan(result(("192.168.1.20", PHONE)), lookup=FakeLookup())
    store.apply_scan(result(), lookup=FakeLookup())
    assert store.device(PHONE).online and store.device(PHONE).missed_scans == 1


def test_cancelled_scan_does_not_count_misses(store):
    store.apply_scan(result(("192.168.1.20", PHONE)), lookup=FakeLookup())
    store.apply_scan(result(cancelled=True), offline_after=1, lookup=FakeLookup())
    assert store.device(PHONE).online and store.device(PHONE).missed_scans == 0
    assert store.last_scan().error == "cancelled"


def test_editing(store):
    store.apply_scan(result(("192.168.1.30", LAPTOP)), lookup=FakeLookup())
    store.update_device(LAPTOP, name="Navi's laptop", owner="Navi", type="Laptop", notes="work")
    d = store.device(LAPTOP)
    assert (d.name, d.owner, d.type, d.notes, d.known) == ("Navi's laptop", "Navi", "Laptop", "work", False)
    store.update_device(LAPTOP, known=True)
    d = store.device(LAPTOP)
    assert d.known and d.acknowledged and not d.is_new
    with pytest.raises(ValueError):
        store.update_device(LAPTOP, first_seen="x")


def test_alerts_once_per_device_until_acknowledged(store):
    store.apply_scan(result(("192.168.1.1", ROUTER), ("192.168.1.30", LAPTOP)), lookup=FakeLookup())
    store.update_device(ROUTER, known=True)
    alerts = store.claim_alerts(now=T0)
    assert [d.mac for d in alerts] == [LAPTOP]
    assert store.claim_alerts() == []  # not again

    # Goes away and comes back: still not alerted again.
    for i in range(3):
        store.apply_scan(result(("192.168.1.1", ROUTER)), offline_after=3, lookup=FakeLookup())
    store.apply_scan(result(("192.168.1.30", LAPTOP)), lookup=FakeLookup())
    assert store.claim_alerts() == []
    assert store.device(LAPTOP).is_new  # still flagged until acknowledged
    store.acknowledge([LAPTOP])
    assert not store.device(LAPTOP).is_new


def test_offline_devices_are_not_alerted(store):
    store.apply_scan(result(("192.168.1.30", LAPTOP)), lookup=FakeLookup())
    store.apply_scan(result(), offline_after=1, lookup=FakeLookup())
    assert store.claim_alerts() == []


def test_failed_scan_is_recorded(store):
    run_id = store.record_failed_scan(T0, "No active IPv4 network adapter found")
    last = store.last_scan()
    assert last.id == run_id and "adapter" in last.error


def test_delete_device(store):
    store.apply_scan(result(("192.168.1.30", LAPTOP)), lookup=FakeLookup())
    store.delete_device(LAPTOP)
    assert store.device(LAPTOP) is None


def test_data_survives_reopen(tmp_path):
    path = tmp_path / "persist.db"
    with Store(path) as s:
        s.apply_scan(result(("192.168.1.30", LAPTOP)), lookup=FakeLookup())
        s.update_device(LAPTOP, name="Laptop")
    with Store(path) as s:
        assert s.device(LAPTOP).name == "Laptop"
