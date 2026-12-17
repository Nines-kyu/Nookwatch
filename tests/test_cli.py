import pytest

from nookwatch import cli
from nookwatch.core import mdns, netbios, win32
from nookwatch.core.storage import Store
from nookwatch.core.win32 import NLNS_REACHABLE, AdapterInfo, ArpEntry

WIFI = AdapterInfo(index=10, name="Wi-Fi", description="Wireless", mac="aa:aa:aa:00:00:01", ip="192.168.1.50",
                   prefix_len=24, gateway="192.168.1.1", metric=25, is_up=True, if_type=71)
REPLIES = {"192.168.1.1": "00:00:00:33:44:01", "192.168.1.20": "da:11:22:33:44:02"}


@pytest.fixture
def fake_network(monkeypatch):
    monkeypatch.setattr(mdns, "zeroconf_backend", lambda *_a: [])  # no real mDNS browse
    monkeypatch.setattr(netbios, "udp_sender", lambda *_a: None)  # nobody answers NetBIOS
    monkeypatch.setattr(win32, "list_adapters", lambda: [WIFI])
    monkeypatch.setattr(win32, "send_arp", lambda ip: REPLIES.get(ip))
    monkeypatch.setattr(win32, "read_arp_table",
                        lambda: [ArpEntry("192.168.1.77", "00:00:00:00:00:77", NLNS_REACHABLE, 10)])


def test_format_table():
    out = cli.format_table(["A", "Bee"], [["1", "x"], ["long", ""]])
    assert out.splitlines() == ["A     Bee", "----  ---", "1     x", "long"]


def test_no_command_prints_help(capsys):
    assert cli.main([]) == 0
    assert "scan" in capsys.readouterr().out


def test_scan_prints_and_stores(fake_network, capsys):
    assert cli.main(["scan"]) == 0
    out = capsys.readouterr().out
    assert "192.168.1.0/24 via Wi-Fi (192.168.1.50)" in out
    assert "00:00:00:33:44:01" in out and "XEROX" in out.upper()
    assert "Private MAC" in out
    assert "192.168.1.77" in out  # from the ARP table
    assert "4 devices" in out and "4 new" in out
    with Store() as store:
        assert len(store.devices()) == 4
        assert store.last_scan().devices_found == 4

    assert cli.main(["scan"]) == 0
    assert " new" not in capsys.readouterr().out.splitlines()[-1]


def test_scan_no_save(fake_network, capsys):
    assert cli.main(["scan", "--no-save"]) == 0
    assert "Private MAC" in capsys.readouterr().out
    with Store() as store:
        assert store.devices() == []


def test_scan_subnet_override(fake_network, capsys, monkeypatch):
    probed = []
    monkeypatch.setattr(win32, "send_arp", lambda ip: probed.append(ip))
    assert cli.main(["scan", "--subnet", "192.168.1.0/28", "--no-save"]) == 0
    assert len(probed) == 14
    assert "192.168.1.0/28" in capsys.readouterr().out


def test_scan_reports_network_errors(monkeypatch, capsys):
    monkeypatch.setattr(win32, "list_adapters", lambda: [])
    assert cli.main(["scan"]) == 2
    assert "No active IPv4" in capsys.readouterr().err
    with Store() as store:
        assert "No active IPv4" in store.last_scan().error


def test_devices(fake_network, capsys):
    assert cli.main(["devices"]) == 0
    assert "No devices" in capsys.readouterr().out
    cli.main(["scan"])
    capsys.readouterr()
    with Store() as store:
        store.update_device("00:00:00:33:44:01", name="Router", known=True)
    assert cli.main(["devices", "--online"]) == 0
    out = capsys.readouterr().out
    assert "Router" in out and "online NEW" in out and "4 devices" in out
    router_line = next(line for line in out.splitlines() if "Router" in line)
    assert "NEW" not in router_line


def test_version_comes_from_pyproject():
    import tomllib
    from pathlib import Path

    import nookwatch

    pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
    assert nookwatch.__version__ == tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"]
