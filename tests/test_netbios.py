import struct
import threading

from nookwatch.core import names, netbios, service
from nookwatch.core.netbios import build_query, encode_name, lookup, parse_response
from nookwatch.core.scanner import scan
from nookwatch.core.settings import Settings
from tests.test_thispc import INFO, silent_arp


def make_response(entries, txid=0x1234, compressed=True, flags=0x8400, rtype=0x0021):
    """A node status response with (name, suffix, flags) entries."""
    body = bytes([len(entries)])
    for name, suffix, nflags in entries:
        body += name.encode().ljust(15, b" ") + bytes([suffix]) + struct.pack(">H", nflags)
    body += b"\x00" * 46  # statistics block
    answer_name = b"\xc0\x0c" if compressed else b"\x20" + encode_name(b"*" + b"\x00" * 15) + b"\x00"
    header = struct.pack(">HHHHHH", txid, flags, 0, 1, 0, 0)
    return header + answer_name + struct.pack(">HHIH", rtype, 1, 0, len(body)) + body


def test_query_packet_layout():
    packet = build_query(0xABCD)
    assert packet[:2] == b"\xab\xcd" and len(packet) == 50
    assert packet[12] == 0x20 and packet[13:15] == b"CK" and packet[15:45] == b"A" * 30  # "*" + 15 NULs
    assert packet[-4:] == b"\x00\x21\x00\x01"


def test_parse_picks_the_unique_workstation_name():
    data = make_response([("WORKGROUP", 0x00, 0x8000), ("NAVI-PC", 0x00, 0x0400), ("NAVI-PC", 0x20, 0x0400),
                          ("WORKGROUP", 0x1E, 0x8000)])
    assert parse_response(data, 0x1234) == "NAVI-PC"
    assert parse_response(make_response([("HOST", 0x00, 0x0400)], compressed=False)) == "HOST"


def test_parse_falls_back_to_file_server_name_and_rejects_junk():
    assert parse_response(make_response([("WORKGROUP", 0x00, 0x8000), ("NAS", 0x20, 0x0400)])) == "NAS"
    assert parse_response(make_response([("WORKGROUP", 0x00, 0x8000)])) == ""
    assert parse_response(make_response([("__MSBROWSE__", 0x01, 0x8000)])) == ""
    assert parse_response(make_response([("NAVI-PC", 0x00, 0x0400)]), txid=0x9999) == ""  # someone else's answer
    assert parse_response(make_response([("NAVI-PC", 0x00, 0x0400)], flags=0x0000)) == ""  # not a response
    assert parse_response(make_response([("NAVI-PC", 0x00, 0x0400)], rtype=0x0001)) == ""
    assert parse_response(b"") == "" and parse_response(b"\x00" * 5) == "" and parse_response(b"\xff" * 40) == ""
    assert parse_response(make_response([("NAVI-PC", 0x00, 0x0400)])[:30]) == ""  # truncated


class FakeSender:
    def __init__(self, answers, raise_for=()):
        self.answers, self.raise_for = answers, set(raise_for)
        self.calls, self.lock = [], threading.Lock()

    def __call__(self, ip, packet, timeout):
        with self.lock:
            self.calls.append((ip, timeout))
        if ip in self.raise_for:
            raise OSError("network unreachable")
        entries = self.answers.get(ip)
        if entries is None:
            return None  # silent host
        txid = int.from_bytes(packet[:2], "big")
        return make_response(entries, txid=txid)


def test_lookup_asks_every_host_once_and_ignores_silence_and_errors():
    sender = FakeSender({"192.168.1.20": [("PC-ONE", 0, 0x0400)], "192.168.1.21": [("PC-TWO", 0, 0x0400)]},
                        raise_for=["192.168.1.23"])
    ips = ["192.168.1.20", "192.168.1.21", "192.168.1.22", "192.168.1.23", "192.168.1.20"]
    assert lookup(ips, timeout=0.2, sender=sender) == {"192.168.1.20": "PC-ONE", "192.168.1.21": "PC-TWO"}
    assert sorted(ip for ip, _ in sender.calls) == sorted(set(ips))  # duplicates collapsed
    assert {t for _, t in sender.calls} == {0.2}
    assert lookup([], sender=sender) == {}


def test_lookup_respects_stop():
    sender = FakeSender({})
    stop = threading.Event()
    stop.set()
    assert lookup(["192.168.1.20"], sender=sender, stop=stop) == {}
    assert sender.calls == []


def test_udp_sender_never_leaves_the_machine_in_tests():
    import pytest
    from tests.conftest import NetworkBlocked

    with pytest.raises(NetworkBlocked):
        netbios.udp_sender("192.168.1.20", b"x", 0.1)


# ---------------------------------------------------------------- scan integration

def test_only_devices_without_any_name_are_queried(monkeypatch):
    monkeypatch.setattr(service.network, "detect", lambda _s: INFO)
    arp = {"192.168.1.20": "da:11:22:33:44:02", "192.168.1.30": "00:00:00:33:44:10",
           "192.168.1.31": "00:00:00:33:44:11", "192.168.1.32": "00:00:00:33:44:12"}
    monkeypatch.setattr(service.scanner, "scan",
                        lambda info, **kw: scan(info, send_arp=arp.get, read_arp_table=lambda: [], **kw))
    asked = []

    def fake_netbios(ips, stop):
        asked.extend(ips)
        return {"192.168.1.31": "OFFICE-PC", "192.168.1.99": "stranger"}

    cycle = service.sweep(
        Settings(), named_macs={"da:11:22:33:44:02"},  # already named (custom or auto)
        mdns_browse=lambda interface_ip, stop: {"192.168.1.30": "Living Room TV"}, netbios_lookup=fake_netbios)
    assert sorted(asked) == ["192.168.1.31", "192.168.1.32"]  # not the named one, not the mDNS one, not this PC
    hits = {(h.mac, h.source): h.name for h in cycle.names}
    assert hits[("00:00:00:33:44:11", names.NETBIOS)] == "OFFICE-PC"
    assert not any(h.name == "stranger" for h in cycle.names)

    asked.clear()
    service.sweep(Settings(netbios_enabled=False), mdns_browse=lambda *a, **k: {}, netbios_lookup=fake_netbios)
    assert asked == []


def test_netbios_name_is_the_weakest_source():
    from nookwatch.core.storage import Store
    from tests.test_storage import PHONE, FakeLookup, result

    with Store() as store:
        store.apply_scan(result(("192.168.1.20", PHONE)), lookup=FakeLookup())
        assert store.set_auto_name(PHONE, "NBNAME", names.NETBIOS)
        assert store.set_auto_name(PHONE, "Phone (mDNS)", names.MDNS)
        assert not store.set_auto_name(PHONE, "NBNAME", names.NETBIOS)
