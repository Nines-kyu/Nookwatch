"""Check the ctypes structure layouts against the Windows SDK (64-bit) without calling the API."""

import ctypes
import struct
import sys

import pytest

from nookwatch.core import win32

is_64bit = sys.maxsize > 2**32


@pytest.mark.skipif(not is_64bit, reason="offsets are for 64-bit Windows")
def test_adapter_addresses_offsets():
    s = win32.IP_ADAPTER_ADDRESSES
    assert s.Next.offset == 8
    assert s.FirstUnicastAddress.offset == 24
    assert s.FriendlyName.offset == 72
    assert s.PhysicalAddress.offset == 80
    assert s.IfType.offset == 100
    assert s.OperStatus.offset == 104
    assert s.FirstGatewayAddress.offset == 208
    assert s.Ipv4Metric.offset == 216


@pytest.mark.skipif(not is_64bit, reason="offsets are for 64-bit Windows")
def test_unicast_and_gateway_offsets():
    assert win32.IP_ADAPTER_UNICAST_ADDRESS.Address.offset == 16
    assert win32.IP_ADAPTER_UNICAST_ADDRESS.OnLinkPrefixLength.offset == 56
    assert win32.IP_ADAPTER_GATEWAY_ADDRESS.Address.offset == 16


def test_ipnet_row2_layout():
    s = win32.MIB_IPNET_ROW2
    assert ctypes.sizeof(s) == 88
    assert s.InterfaceIndex.offset == 28
    assert s.InterfaceLuid.offset == 32
    assert s.PhysicalAddress.offset == 40
    assert s.PhysicalAddressLength.offset == 72
    assert s.State.offset == 76
    assert win32.MIB_IPNET_TABLE2.Table.offset == 8


def test_ipv4_from_sockaddr():
    buf = ctypes.create_string_buffer(struct.pack("<HH", win32.AF_INET, 0) + bytes([192, 168, 1, 7]) + bytes(8))
    assert win32._ipv4_from_sockaddr(ctypes.addressof(buf)) == "192.168.1.7"
    ipv6 = ctypes.create_string_buffer(struct.pack("<H", 23) + bytes(26))
    assert win32._ipv4_from_sockaddr(ctypes.addressof(ipv6)) is None
    assert win32._ipv4_from_sockaddr(0) is None


def test_format_mac():
    assert win32.format_mac(bytes([0, 0x1A, 0x2B, 0xFF, 1, 2])) == "00:1a:2b:ff:01:02"
