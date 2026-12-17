import sys
import threading
import types

import pytest

from nookwatch.core import mdns, names, service
from nookwatch.core.mdns import RawService, browse, names_by_ip
from nookwatch.core.network import NetworkInfo
from nookwatch.core.settings import Settings
from nookwatch.core.scanner import scan
from tests.conftest import REAL_ZEROCONF_BACKEND
from tests.test_thispc import INFO, silent_arp


def svc(type_, instance, server="", addresses=("192.168.1.30",), **props):
    return RawService(f"{type_}._tcp.local.", instance, server, list(addresses), props)


def test_friendly_name_beats_hostname():
    services = [
        svc("_workstation", "livingroom-tv [aa:bb:cc:dd:ee:ff]", "LG-webOS-TV.local."),
        svc("_airplay", "Living Room TV", "LG-webOS-TV.local."),
    ]
    assert names_by_ip(services) == {"192.168.1.30": "Living Room TV"}


def test_chromecast_uses_friendly_name_from_txt_not_the_uuid_instance():
    s = svc("_googlecast", "Chromecast-0a1b2c3d4e5f60718293a4b5c6d7e8f9", "0a1b2c3d-4e5f.local.", fn="Bedroom speaker")
    assert names_by_ip([s]) == {"192.168.1.30": "Bedroom speaker"}


def test_raop_prefix_ipp_tag_and_id_like_names():
    assert names_by_ip([svc("_raop", "5855CA1AE288@Kitchen HomePod")]) == {"192.168.1.30": "Kitchen HomePod"}
    assert names_by_ip([svc("_ipp", "HP LaserJet Pro [3A4B5C]", "HPLJ.local.")]) == {"192.168.1.30": "HP LaserJet Pro"}
    # A spotify-connect instance that is just a hex id falls back to the host name.
    assert names_by_ip([svc("_spotify-connect", "1ccb4a77aa30f0e1d2c3", "Sonos-Era.local.")]) == {
        "192.168.1.30": "Sonos-Era"}


def test_hostname_only_and_junk_are_handled():
    services = [
        svc("_http", "Web Config", "Navis-iPhone.local.", addresses=("192.168.1.40",)),
        svc("_workstation", "x", "localhost.local.", addresses=("192.168.1.41",)),
        svc("_workstation", "x", "192.168.1.42.local.", addresses=("192.168.1.42",)),
        svc("_airplay", "V6 only", "v6.local.", addresses=("fe80::1", "not-an-ip", "0.0.0.0")),
        svc("_airplay", "No address", "x.local.", addresses=()),
    ]
    assert names_by_ip(services) == {"192.168.1.40": "Navis-iPhone"}


def test_higher_scored_service_wins_regardless_of_order():
    a = svc("_ipp", "Printer", "p.local.")
    b = svc("_googlecast", "x", "p.local.", fn="TV")
    assert names_by_ip([a, b]) == names_by_ip([b, a]) == {"192.168.1.30": "TV"}


def test_browse_maps_backend_results_and_passes_arguments():
    calls = []

    def backend(interface_ip, types_, seconds, stop):
        calls.append((interface_ip, types_, seconds))
        return [svc("_airplay", "TV")]

    assert browse("192.168.1.50", seconds=0.1, backend=backend) == {"192.168.1.30": "TV"}
    interface, types_, seconds = calls[0]
    assert (interface, seconds) == ("192.168.1.50", 0.1)
    for needed in ("_googlecast", "_airplay", "_raop", "_ipp", "_printer", "_spotify-connect", "_hap",
                   "_companion-link", "_workstation", "_http", "_device-info"):
        assert f"{needed}._tcp.local." in types_


@pytest.mark.parametrize("error", [OSError(10013, "access denied by firewall"), OSError(98, "address in use"),
                                   ImportError("no zeroconf"), RuntimeError("boom")])
def test_browse_failures_are_logged_and_skipped(error, caplog):
    def backend(*_a):
        raise error

    with caplog.at_level("WARNING"):
        assert browse(backend=backend) == {}
    assert "mDNS browse skipped" in caplog.text


# ---------------------------------------------------------------- the real backend, against a fake zeroconf

class FakeZeroconf:
    instances: list = []

    def __init__(self, interfaces=None, ip_version=None):
        if FakeZeroconf.fail:
            raise OSError(10048, "port 5353 in use")
        self.interfaces, self.closed = interfaces, False
        self.infos = {}
        FakeZeroconf.instances.append(self)

    def get_service_info(self, type_, name, timeout=None):
        if "Broken" in name:
            raise RuntimeError("bad packet")
        return self.infos.get(name)

    def close(self):
        self.closed = True


class FakeInfo:
    def __init__(self, server, addresses, properties):
        self.server, self._addresses, self.properties = server, addresses, properties

    def parsed_addresses(self):
        return self._addresses


class FakeBrowser:
    cancelled = False

    def __init__(self, zc, types_, handlers):
        FakeBrowser.types = types_
        FakeBrowser.cancelled = False
        zc.infos["Cast._googlecast._tcp.local."] = FakeInfo(
            "cast.local.", ["192.168.1.60"], {b"fn": b"Office Display", b"id": b"abc"})
        for name in ("Cast._googlecast._tcp.local.", "Broken._airplay._tcp.local.", "Gone._airplay._tcp.local."):
            type_ = name.split(".", 1)[1]
            handlers[0](zc, type_, name, FakeZeroconf.state_added.Added)

    def cancel(self):
        FakeBrowser.cancelled = True


@pytest.fixture
def fake_zeroconf(monkeypatch):
    FakeZeroconf.instances, FakeZeroconf.fail = [], False
    module = types.ModuleType("zeroconf")
    module.Zeroconf, module.ServiceBrowser = FakeZeroconf, FakeBrowser
    module.InterfaceChoice = types.SimpleNamespace(Default="default")
    module.IPVersion = types.SimpleNamespace(V4Only="v4")
    FakeZeroconf.state_added = module.ServiceStateChange = types.SimpleNamespace(Added="added", Updated="updated",
                                                                                 Removed="removed")
    monkeypatch.setitem(sys.modules, "zeroconf", module)


def test_zeroconf_backend_reads_services_and_always_closes(fake_zeroconf):
    services = _load_real_backend()("192.168.1.50", ["_googlecast._tcp.local."], 0.01, threading.Event())
    zc = FakeZeroconf.instances[0]
    assert zc.interfaces == ["192.168.1.50"] and zc.closed and FakeBrowser.cancelled
    assert [(s.type, s.instance, s.server, s.addresses, s.properties) for s in services] == [
        ("_googlecast._tcp.local.", "Cast", "cast.local.", ["192.168.1.60"], {"fn": "Office Display", "id": "abc"})]
    assert names_by_ip(services) == {"192.168.1.60": "Office Display"}


def test_zeroconf_backend_socket_failure_surfaces_to_browse_which_skips(fake_zeroconf, caplog):
    FakeZeroconf.fail = True
    backend = _load_real_backend()
    with caplog.at_level("WARNING"):
        assert browse("192.168.1.50", seconds=0.01, backend=backend) == {}
    assert "5353" in caplog.text and FakeZeroconf.instances == []


def test_zeroconf_backend_stop_event_ends_the_wait_and_still_closes(fake_zeroconf):
    stop = threading.Event()
    stop.set()
    _load_real_backend()("", ["_x._tcp.local."], 30.0, stop)  # would take 30 s if stop were ignored
    assert FakeZeroconf.instances[0].closed
    assert FakeZeroconf.instances[0].interfaces == "default"


def _load_real_backend():
    return REAL_ZEROCONF_BACKEND


# ---------------------------------------------------------------- scan integration

def test_sweep_maps_mdns_names_to_macs_and_keeps_going_when_browse_fails(monkeypatch):
    monkeypatch.setattr(service.network, "detect", lambda _s: INFO)
    pairs = {"192.168.1.20": "da:11:22:33:44:02", "192.168.1.30": "00:00:00:33:44:10"}
    monkeypatch.setattr(service.scanner, "scan",
                        lambda info, **kw: scan(info, send_arp=pairs.get, read_arp_table=lambda: [], **kw))
    seen = {}

    def fake_browse(interface_ip, stop):
        seen["interface"] = interface_ip
        return {"192.168.1.30": "Living Room TV", "192.168.1.77": "not on the list"}

    cycle = service.sweep(Settings(netbios_enabled=False), mdns_browse=fake_browse)
    assert seen["interface"] == INFO.ip
    by_source = {(h.mac, h.source): h.name for h in cycle.names}
    assert by_source[("00:00:00:33:44:10", names.MDNS)] == "Living Room TV"
    assert len([h for h in cycle.names if h.source == names.MDNS]) == 1
    assert any(h.source == names.THIS_PC for h in cycle.names)

    disabled = service.sweep(Settings(mdns_enabled=False, netbios_enabled=False), mdns_browse=fake_browse)
    assert not any(h.source == names.MDNS for h in disabled.names)

    def failing_browse(interface_ip, stop):
        return mdns.browse(interface_ip, stop=stop, backend=lambda *a: (_ for _ in ()).throw(OSError("firewall")))

    cycle = service.sweep(Settings(netbios_enabled=False), mdns_browse=failing_browse)
    assert len(cycle.result.sightings) == 4 and not any(h.source == names.MDNS for h in cycle.names)


def test_cancelled_scan_skips_the_browse(monkeypatch):
    monkeypatch.setattr(service.network, "detect", lambda _s: INFO)
    stop = threading.Event()
    stop.set()

    def never(*_a, **_k):
        raise AssertionError("must not browse after cancellation")

    cycle = service.sweep(Settings(), stop, mdns_browse=never, send_arp=silent_arp, read_arp_table=lambda: [])
    assert cycle.result.cancelled
