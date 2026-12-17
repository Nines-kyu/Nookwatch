import sqlite3
from datetime import date, datetime, timedelta, timezone

import pytest

from nookwatch.core import history, service, storage
from nookwatch.core.settings import Settings
from nookwatch.core.storage import Session, Store
from tests.test_storage import LAPTOP, PHONE, ROUTER, T0, FakeLookup, result

UTC = timezone.utc
OLD_PHONE = "da:aa:aa:00:00:01"
NEW_PHONE = "da:bb:bb:00:00:02"


def at(minutes):
    return T0 + timedelta(minutes=minutes)


@pytest.fixture
def store():
    s = Store()
    yield s
    s.close()


def scan(store, minutes, *pairs, offline_after=2, gap=timedelta(minutes=30)):
    return store.apply_scan(result(*pairs, at=at(minutes)), lookup=FakeLookup(), offline_after=offline_after,
                            session_gap=gap)


def sessions(store, mac, **kw):
    return [(s.mac, s.started_at, s.ended_at) for s in store.sessions(mac, **kw)]


# ---------------------------------------------------------------- recording

def test_session_lifecycle_start_stay_end(store):
    scan(store, 0, ("192.168.1.1", ROUTER), ("192.168.1.20", PHONE))
    scan(store, 5, ("192.168.1.1", ROUTER), ("192.168.1.20", PHONE))
    assert sessions(store, PHONE) == [(PHONE, at(0), None)]  # one open session, not one per scan
    scan(store, 10, ("192.168.1.1", ROUTER))  # missed 1
    assert sessions(store, PHONE) == [(PHONE, at(0), None)]
    out = scan(store, 15, ("192.168.1.1", ROUTER))  # missed 2 -> offline, session ended at the last answer
    assert out.went_offline == [PHONE]
    assert sessions(store, PHONE) == [(PHONE, at(0), at(5))]
    scan(store, 20, ("192.168.1.1", ROUTER), ("192.168.1.20", PHONE))
    assert sessions(store, PHONE) == [(PHONE, at(0), at(5)), (PHONE, at(20), None)]
    assert sessions(store, ROUTER) == [(ROUTER, at(0), None)]


def test_a_gap_in_watching_splits_the_session(store):
    scan(store, 0, ("192.168.1.20", PHONE))
    scan(store, 5, ("192.168.1.20", PHONE))
    scan(store, 600, ("192.168.1.20", PHONE))  # Nookwatch was closed for ~10 hours
    assert sessions(store, PHONE) == [(PHONE, at(0), at(5)), (PHONE, at(600), None)]
    scan(store, 605, ("192.168.1.20", PHONE))
    assert len(sessions(store, PHONE)) == 2


def test_cancelled_scan_does_not_end_sessions(store):
    scan(store, 0, ("192.168.1.20", PHONE))
    store.apply_scan(result(at=at(5), cancelled=True), lookup=FakeLookup(), offline_after=1)
    assert sessions(store, PHONE) == [(PHONE, at(0), None)]


def test_service_record_uses_a_gap_derived_from_the_settings(monkeypatch):
    from nookwatch.core.service import ScanCycle
    from nookwatch.core.network import NetworkInfo
    import ipaddress

    info = NetworkInfo("Wi-Fi", "", 1, "aa:aa:aa:00:00:01", "192.168.1.50", "", ipaddress.IPv4Network("192.168.1.0/24"))
    settings = Settings(scan_interval_minutes=5, offline_after_missed=3)
    with Store() as s:
        service.record(s, ScanCycle(info, result(("192.168.1.20", PHONE), at=at(0))), settings)
        service.record(s, ScanCycle(info, result(("192.168.1.20", PHONE), at=at(20))), settings)  # (3+1)*5+5 = 25
        assert len(s.sessions(PHONE)) == 1
        service.record(s, ScanCycle(info, result(("192.168.1.20", PHONE), at=at(60))), settings)
        assert len(s.sessions(PHONE)) == 2


def test_forgetting_a_device_removes_its_history(store):
    scan(store, 0, ("192.168.1.20", PHONE), ("192.168.1.1", ROUTER))
    store.delete_device(PHONE)
    assert store.sessions(PHONE) == [] and len(store.sessions(ROUTER)) == 1


def test_sightings_since_filter(store):
    scan(store, 0, ("192.168.1.20", PHONE))
    scan(store, 5)
    scan(store, 10)  # offline; session 0..0
    scan(store, 100, ("192.168.1.20", PHONE))
    assert len(store.sessions(PHONE)) == 2
    assert [s.started_at for s in store.sessions(PHONE, since=at(50))] == [at(100)]


# ---------------------------------------------------------------- merge + history

def test_history_follows_merges_and_unmerges(store):
    scan(store, 0, ("192.168.1.10", OLD_PHONE))
    scan(store, 10, offline_after=1)  # old MAC gone: session 0..0
    scan(store, 20, ("192.168.1.77", NEW_PHONE), offline_after=1)
    store.merge_devices(NEW_PHONE, OLD_PHONE)
    got = sessions(store, OLD_PHONE)
    assert (OLD_PHONE, at(0), at(0)) in got and any(s[2] is None for s in got)
    assert store.device(OLD_PHONE).online
    scan(store, 30, ("192.168.1.78", NEW_PHONE), offline_after=1)  # alias seen: one device, one open session
    assert sum(1 for s in store.sessions(OLD_PHONE) if s.ended_at is None) == 1
    scan(store, 40, offline_after=1)
    assert not store.device(OLD_PHONE).online
    assert all(s.ended_at is not None for s in store.sessions(OLD_PHONE))

    store.unmerge(NEW_PHONE)  # its own sessions go with it
    assert {s.mac for s in store.sessions(NEW_PHONE)} == {NEW_PHONE}
    assert {s.mac for s in store.sessions(OLD_PHONE)} == {OLD_PHONE}


def test_merge_with_an_offline_target_keeps_one_open_session(store):
    scan(store, 0, ("192.168.1.10", OLD_PHONE), ("192.168.1.5", LAPTOP))
    scan(store, 10, ("192.168.1.5", LAPTOP), offline_after=1)
    scan(store, 20, ("192.168.1.5", LAPTOP), ("192.168.1.77", NEW_PHONE), offline_after=1)
    store.merge_devices(NEW_PHONE, OLD_PHONE)
    open_sessions = [s for s in store.sessions(OLD_PHONE) if s.ended_at is None]
    assert len(open_sessions) == 1 and open_sessions[0].mac == OLD_PHONE
    assert open_sessions[0].started_at == at(20)


# ---------------------------------------------------------------- retention

def test_prune_removes_old_sessions_and_scan_runs_but_not_open_ones(store):
    scan(store, 0, ("192.168.1.20", PHONE), ("192.168.1.1", ROUTER))
    scan(store, 5, ("192.168.1.1", ROUTER), offline_after=1)  # phone session 0..0
    later = T0 + timedelta(days=100)
    store.apply_scan(result(("192.168.1.1", ROUTER), at=later), lookup=FakeLookup(), offline_after=1,
                     session_gap=timedelta(days=365))
    assert store.prune(90, now=later + timedelta(minutes=1)) == 1  # the phone's ended long ago
    assert store.sessions(PHONE) == []
    assert [s.ended_at for s in store.sessions(ROUTER)] == [None]  # still online: kept
    assert len(store.scan_runs()) == 1  # old runs pruned, the latest kept
    assert store.prune(90, now=later) == 0


def test_record_prunes_with_the_retention_setting():
    from nookwatch.core.service import ScanCycle
    from nookwatch.core.network import NetworkInfo
    import ipaddress

    info = NetworkInfo("Wi-Fi", "", 1, "", "", "", ipaddress.IPv4Network("192.168.1.0/24"))
    old = datetime.now(UTC) - timedelta(days=40)
    with Store() as s:
        s.apply_scan(result(("192.168.1.20", PHONE), at=old), lookup=FakeLookup(), offline_after=1)
        s.apply_scan(result(at=old + timedelta(minutes=5)), lookup=FakeLookup(), offline_after=1)
        assert len(s.sessions(PHONE)) == 1
        service.record(s, ScanCycle(info, result(at=datetime.now(UTC))), Settings(history_retention_days=90))
        assert len(s.sessions(PHONE)) == 1
        service.record(s, ScanCycle(info, result(at=datetime.now(UTC))), Settings(history_retention_days=30))
        assert s.sessions(PHONE) == []


def test_retention_setting_is_clamped_and_defaults_to_90():
    assert Settings().history_retention_days == 90
    assert Settings(history_retention_days=0).normalised().history_retention_days == 1
    assert Settings(history_retention_days=10**6).normalised().history_retention_days == 3650


def test_v3_database_gets_sessions_for_devices_already_online(tmp_path):
    path = tmp_path / "v3.db"
    conn = sqlite3.connect(path)
    conn.executescript("".join(storage.MIGRATIONS[:3]) + "PRAGMA user_version = 3;")
    for mac, online in ((PHONE, 1), (ROUTER, 0)):
        conn.execute("INSERT INTO devices (mac, last_ip, first_seen, last_seen, online) VALUES (?, '', ?, ?, ?)",
                     (mac, "2026-12-01T10:00:00+00:00", "2026-12-02T10:00:00+00:00", online))
    conn.commit()
    conn.close()
    with Store(path) as s:
        assert s.schema_version == len(storage.MIGRATIONS)
        assert [(x.mac, x.ended_at) for x in s.sessions(PHONE)] == [(PHONE, None)]
        assert s.sessions(ROUTER) == []


# ---------------------------------------------------------------- history maths

def S(start, end=None):
    return Session("m", start, end)


def test_intervals_clip_and_merge_overlaps():
    now = at(1000)
    got = history.intervals([S(at(0), at(100)), S(at(50), at(200)), S(at(200), at(300)), S(at(400), None)], now)
    assert [(i.start, i.end, i.ongoing) for i in got] == [(at(0), at(300), False), (at(400), now, True)]
    clipped = history.intervals([S(at(0), at(100)), S(at(150), at(250))], now, since=at(50))
    assert [(i.start, i.end) for i in clipped] == [(at(50), at(100)), (at(150), at(250))]
    assert history.intervals([S(at(0), at(10))], now, since=at(20)) == []
    assert history.intervals([S(at(2000), None)], now) == []  # starts in the future: ignored


def test_daily_slices_split_a_session_over_midnight():
    now = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)
    item = history.Interval(datetime(2026, 12, 1, 22, 0, tzinfo=UTC), datetime(2026, 12, 2, 6, 0, tzinfo=UTC))
    days = history.daily_slices([item], 3, now, UTC)
    assert [d.day for d in days] == [date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)]
    assert days[0].segments == ((22 / 24, 1.0),) and days[0].online_seconds == 2 * 3600
    assert days[1].segments == ((0.0, 0.25),) and days[1].online_seconds == 6 * 3600
    assert days[2].segments == () and days[2].online_seconds == 0


def test_monitored_time_only_counts_stretches_with_scans():
    gap = timedelta(minutes=30)
    scans = [at(0), at(5), at(10), at(15), at(600), at(605)]  # closed between minute 15 and 600
    got = history.monitored(scans, at(608), at(-100), gap)
    assert [(i.start, i.end) for i in got] == [(at(0), at(15)), (at(600), at(608))]  # to "now": a scan was recent
    stale = history.monitored(scans, at(900), at(-100), gap)
    assert [(i.start, i.end) for i in stale] == [(at(0), at(15)), (at(600), at(605))]  # not watching now
    assert [(i.start, i.end) for i in history.monitored(scans, at(608), at(8), gap)] == [
        (at(8), at(15)), (at(600), at(608))]  # clipped to the range
    assert history.monitored([], at(10), at(0), gap) == []
    assert history.monitored([at(0)], at(100), at(0), gap) == []  # one old scan says nothing


def test_online_counts_only_inside_monitored_time():
    online = [history.Interval(at(0), at(100))]
    watched = [history.Interval(at(10), at(20)), history.Interval(at(90), at(120))]
    got = history.intersect(online, watched)
    assert [(i.start, i.end) for i in got] == [(at(10), at(20)), (at(90), at(100))]
    assert history.intersect(online, []) == []


def test_watch_gap_follows_the_settings():
    assert history.watch_gap(Settings(scan_interval_minutes=5, offline_after_missed=3)) == timedelta(minutes=25)
    assert history.watch_gap(Settings(scan_interval_minutes=1, offline_after_missed=1)) == timedelta(minutes=15)


def test_scan_times_are_successful_scans_only(store):
    scan(store, 0, ("192.168.1.20", PHONE))
    scan(store, 5, ("192.168.1.20", PHONE))
    store.record_failed_scan(at(7), "no adapter")
    assert store.scan_times(at(-1)) == [at(0), at(5)] and store.scan_times(at(3)) == [at(5)]
    assert [history.format_duration(x) for x in (20, 120, 3600, 5400, 90000, 86400)] == [
        "under a minute", "2 min", "1 h", "1 h 30 min", "1 d 1 h", "1 d"]
