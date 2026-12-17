import ipaddress

from nookwatch.core import names, network, service, thispc
from nookwatch.core.network import NetworkInfo
from nookwatch.core.scanner import scan
from nookwatch.core.settings import Settings
from nookwatch.core.storage import Store
from nookwatch.core.win32 import AdapterInfo
from tests.test_network import WIFI, adapter

WIFI_MAC = "aa:aa:aa:00:00:01"
ETH_MAC = "aa:aa:aa:00:00:02"
NET = ipaddress.IPv4Network("192.168.1.0/24")
INFO = NetworkInfo("Wi-Fi", "", 10, WIFI_MAC, "192.168.1.50", "192.168.1.1", NET,
                   local=(("192.168.1.50", WIFI_MAC), ("192.168.1.51", ETH_MAC), ("10.0.0.5", "aa:aa:aa:00:00:03")))


def silent_arp(_ip):
    return None


def test_this_pc_appears_even_when_sendarp_returns_nothing():
    result = scan(INFO, send_arp=silent_arp, read_arp_table=lambda: [])
    assert {(s.ip, s.mac, s.source) for s in result.sightings} == {
        ("192.168.1.50", WIFI_MAC, "self"), ("192.168.1.51", ETH_MAC, "self")}  # off-subnet adapter left out


def test_local_macs_and_label():
    assert thispc.local_macs(INFO) == [WIFI_MAC, ETH_MAC]
    hits = thispc.name_hits(INFO, name_fn=lambda: "NAVI-PC")
    assert hits == [names.NameHit(WIFI_MAC, "This PC (NAVI-PC)", names.THIS_PC),
                    names.NameHit(ETH_MAC, "This PC (NAVI-PC)", names.THIS_PC)]
    assert thispc.label("") == "This PC"


def test_detect_lists_every_usable_adapter():
    eth = adapter(name="Ethernet", ip="192.168.1.60", mac="aa:bb:cc:00:11:33", index=4, metric=50)
    down = adapter(name="Old", ip="192.168.1.70", mac="aa:bb:cc:00:11:44", up=False, index=7)
    info = network.detect(Settings(), list_adapters=lambda: [WIFI, eth, down])
    assert info.local == (("192.168.1.50", "aa:bb:cc:00:11:22"), ("192.168.1.60", "aa:bb:cc:00:11:33"))


def test_scan_cycle_stores_this_pc_name(monkeypatch):
    monkeypatch.setattr(thispc, "computer_name", lambda: "NAVI-PC")
    monkeypatch.setattr(service.network, "detect", lambda _settings: INFO)
    monkeypatch.setattr(service.scanner, "scan",
                        lambda info, **kw: scan(info, send_arp=silent_arp, read_arp_table=lambda: [], **kw))
    with Store() as store:
        cycle, outcome = service.run_once(store, Settings(mdns_enabled=False, netbios_enabled=False))
        d = store.device(WIFI_MAC)
        assert (d.display_name, d.auto_source, d.last_ip, d.online) == ("This PC (NAVI-PC)", names.THIS_PC,
                                                                      "192.168.1.50", True)
        assert outcome.new_devices.count(WIFI_MAC) == 1
        store.update_device(WIFI_MAC, name="Desktop")  # a custom name still wins
        service.record(store, cycle, Settings(mdns_enabled=False, netbios_enabled=False))
        assert store.device(WIFI_MAC).display_name == "Desktop"
        assert store.device(WIFI_MAC).auto_name == "This PC (NAVI-PC)"
