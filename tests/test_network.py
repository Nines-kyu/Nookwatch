import ipaddress

import pytest

from nookwatch.core import network
from nookwatch.core.network import NetworkError, choose_adapter, detect, sweep_network
from nookwatch.core.settings import Settings
from nookwatch.core.win32 import IF_TYPE_SOFTWARE_LOOPBACK, AdapterInfo


def adapter(name="Wi-Fi", ip="192.168.1.50", prefix=24, gateway="192.168.1.1", metric=25, up=True,
            if_type=71, index=10, description=None, mac="aa:bb:cc:00:11:22"):
    return AdapterInfo(index=index, name=name, description=description or f"{name} adapter", mac=mac, ip=ip,
                       prefix_len=prefix, gateway=gateway, metric=metric, is_up=up, if_type=if_type)


WIFI = adapter()
ETHERNET = adapter(name="Ethernet", ip="10.0.0.5", gateway="10.0.0.1", metric=5, index=4)
HYPERV = adapter(name="vEthernet (Default Switch)", ip="172.20.0.1", prefix=20, gateway="", metric=1, index=30)
LOOPBACK = adapter(name="Loopback", ip="127.0.0.1", prefix=8, gateway="", metric=0, if_type=IF_TYPE_SOFTWARE_LOOPBACK)
DOWN = adapter(name="Ethernet 2", ip="192.168.9.9", metric=0, up=False, index=7)


def test_prefers_adapter_with_gateway_over_lower_metric_virtual_switch():
    assert choose_adapter([HYPERV, WIFI, LOOPBACK]) == WIFI


def test_lowest_metric_wins_among_adapters_with_gateway():
    assert choose_adapter([WIFI, ETHERNET]) == ETHERNET


def test_skips_down_and_loopback():
    assert choose_adapter([DOWN, LOOPBACK]) is None


def test_preferred_adapter_by_name_or_description():
    assert choose_adapter([WIFI, ETHERNET], "wi-fi") == WIFI
    assert choose_adapter([WIFI, ETHERNET], "Wi-Fi adapter") == WIFI


def test_unknown_preferred_adapter_falls_back_to_auto():
    assert choose_adapter([WIFI, ETHERNET], "nope") == ETHERNET


def test_sweep_network_keeps_normal_subnets_and_narrows_huge_ones():
    assert sweep_network("192.168.1.50", 24) == ipaddress.IPv4Network("192.168.1.0/24")
    assert sweep_network("192.168.1.50", 23) == ipaddress.IPv4Network("192.168.0.0/23")
    assert sweep_network("10.1.2.3", 8) == ipaddress.IPv4Network("10.1.2.0/24")


def test_detect_auto():
    info = detect(Settings(), list_adapters=lambda: [HYPERV, WIFI])
    assert info.ip == "192.168.1.50"
    assert info.gateway == "192.168.1.1"
    assert info.cidr == "192.168.1.0/24"
    assert info.adapter_name == "Wi-Fi"
    assert info.mac == "aa:bb:cc:00:11:22"
    assert not info.overridden


def test_detect_subnet_override_picks_adapter_inside_it():
    info = detect(Settings(subnet_override="192.168.1.0/25"), list_adapters=lambda: [WIFI, ETHERNET])
    assert info.cidr == "192.168.1.0/25"
    assert info.adapter_name == "Wi-Fi"
    assert info.overridden


def test_detect_adapter_override():
    info = detect(Settings(adapter_override="Wi-Fi"), list_adapters=lambda: [WIFI, ETHERNET])
    assert info.adapter_name == "Wi-Fi"


def test_detect_invalid_subnet_override():
    with pytest.raises(NetworkError):
        detect(Settings(subnet_override="not-a-subnet"), list_adapters=lambda: [WIFI])


def test_detect_no_adapters():
    with pytest.raises(NetworkError):
        detect(Settings(), list_adapters=lambda: [])


def test_detect_no_adapters_but_subnet_override():
    info = detect(Settings(subnet_override="192.168.5.0/24"), list_adapters=lambda: [])
    assert info.cidr == "192.168.5.0/24"
    assert info.ip == ""


def test_detect_default_uses_win32_which_tests_block():
    with pytest.raises(AssertionError, match="real network"):
        network.detect(Settings())
