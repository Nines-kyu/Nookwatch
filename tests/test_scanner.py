import ipaddress
import threading
import time

import pytest

from nookwatch.core.network import NetworkInfo
from nookwatch.core.scanner import hosts_to_scan, is_valid_unicast_mac, scan
from nookwatch.core.win32 import NLNS_REACHABLE, NLNS_STALE, ArpEntry

INFO = NetworkInfo(
    adapter_name="Wi-Fi", adapter_description="", if_index=10, mac="aa:aa:aa:00:00:01",
    ip="192.168.1.50", gateway="192.168.1.1", network=ipaddress.IPv4Network("192.168.1.0/24"),
)


class FakeArp:
    def __init__(self, replies: dict[str, str], delay: float = 0.0):
        self.replies = replies
        self.delay = delay
        self.calls: list[str] = []
        self.lock = threading.Lock()

    def __call__(self, ip: str) -> str | None:
        with self.lock:
            self.calls.append(ip)
        if self.delay:
            time.sleep(self.delay)
        return self.replies.get(ip)


def test_hosts_to_scan_skips_network_and_broadcast():
    hosts = hosts_to_scan(ipaddress.IPv4Network("192.168.1.0/24"))
    assert len(hosts) == 254
    assert "192.168.1.0" not in hosts and "192.168.1.255" not in hosts
    assert hosts[0] == "192.168.1.1" and hosts[-1] == "192.168.1.254"
    assert hosts_to_scan(ipaddress.IPv4Network("10.0.0.4/31")) == ["10.0.0.4", "10.0.0.5"]


@pytest.mark.parametrize("mac,ok", [
    ("00:11:22:33:44:55", True),
    ("00:00:00:00:00:00", False),
    ("ff:ff:ff:ff:ff:ff", False),
    ("01:00:5e:00:00:fb", False),  # IPv4 multicast
    ("", False),
])
def test_is_valid_unicast_mac(mac, ok):
    assert is_valid_unicast_mac(mac) is ok


def test_scan_collects_replies_and_probes_every_host():
    arp = FakeArp({"192.168.1.1": "00:11:22:33:44:55", "192.168.1.20": "3c:22:fb:00:00:20"})
    result = scan(INFO, send_arp=arp, read_arp_table=lambda: [], workers=32)
    assert sorted(arp.calls, key=ipaddress.IPv4Address) == hosts_to_scan(INFO.network)
    by_ip = {s.ip: s for s in result.sightings}
    assert by_ip["192.168.1.1"].mac == "00:11:22:33:44:55"
    assert by_ip["192.168.1.20"].source == "arp"
    assert by_ip["192.168.1.50"].source == "self"  # this machine
    assert result.hosts_scanned == 254
    assert result.network == "192.168.1.0/24"
    assert not result.cancelled


def test_merges_fresh_arp_table_entries_in_subnet_only():
    arp = FakeArp({"192.168.1.1": "00:11:22:33:44:55"})
    table = [
        ArpEntry("192.168.1.1", "00:11:22:33:44:55", NLNS_REACHABLE, 10),  # duplicate of SendARP reply
        ArpEntry("192.168.1.30", "00:11:22:33:44:30", NLNS_REACHABLE, 10),  # slow responder
        ArpEntry("192.168.1.31", "00:11:22:33:44:31", NLNS_STALE, 10),  # stale: ignored
        ArpEntry("192.168.1.255", "ff:ff:ff:ff:ff:ff", 6, 10),  # broadcast
        ArpEntry("224.0.0.251", "01:00:5e:00:00:fb", 6, 10),  # multicast
        ArpEntry("10.0.0.9", "00:11:22:33:44:09", NLNS_REACHABLE, 10),  # other subnet
        ArpEntry("192.168.1.40", "00:11:22:33:44:40", NLNS_REACHABLE, 99),  # other interface
    ]
    result = scan(INFO, send_arp=arp, read_arp_table=lambda: table)
    by_ip = {s.ip: s for s in result.sightings}
    assert set(by_ip) == {"192.168.1.1", "192.168.1.30", "192.168.1.50"}
    assert by_ip["192.168.1.1"].source == "arp"
    assert by_ip["192.168.1.30"].source == "table"


def test_one_sighting_per_mac():
    arp = FakeArp({"192.168.1.10": "00:11:22:33:44:55", "192.168.1.11": "00:11:22:33:44:55"})
    result = scan(INFO, send_arp=arp, read_arp_table=lambda: [])
    assert [s.mac for s in result.sightings].count("00:11:22:33:44:55") == 1


def test_errors_from_sendarp_and_table_are_tolerated():
    def flaky(ip):
        if ip.endswith(".7"):
            raise OSError(31, "device not functioning")
        return "00:11:22:33:44:01" if ip == "192.168.1.1" else None

    def bad_table():
        raise OSError(1, "nope")

    result = scan(INFO, send_arp=flaky, read_arp_table=bad_table)
    assert {s.ip for s in result.sightings} == {"192.168.1.1", "192.168.1.50"}


def test_parallel_sweep_is_fast():
    # 254 hosts at 50 ms each would take ~13 s serially.
    arp = FakeArp({}, delay=0.05)
    t0 = time.perf_counter()
    scan(INFO, send_arp=arp, read_arp_table=lambda: [])
    assert time.perf_counter() - t0 < 2.0


def test_stop_event_cancels():
    stop = threading.Event()
    stop.set()
    arp = FakeArp({"192.168.1.1": "00:11:22:33:44:55"})
    result = scan(INFO, send_arp=arp, read_arp_table=lambda: [], stop=stop)
    assert arp.calls == []
    assert result.cancelled


def test_default_backends_are_win32_and_blocked_in_tests():
    with pytest.raises(AssertionError, match="real network"):
        scan(INFO, read_arp_table=lambda: [])
