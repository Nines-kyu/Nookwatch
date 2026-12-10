"""Thin ctypes bindings to iphlpapi.dll.

Everything here talks to the real OS. Other core modules take these functions as
injectable defaults so tests can replace them; tests must never call them.
"""

from __future__ import annotations

import ctypes
import ipaddress
from ctypes import POINTER, Structure, byref, c_char_p, c_int, c_ubyte, c_uint64, c_ulong, c_void_p, c_wchar_p
from dataclasses import dataclass

AF_INET = 2
NO_ERROR = 0
ERROR_BUFFER_OVERFLOW = 111

GAA_FLAG_SKIP_ANYCAST = 0x0002
GAA_FLAG_SKIP_MULTICAST = 0x0004
GAA_FLAG_SKIP_DNS_SERVER = 0x0008
GAA_FLAG_INCLUDE_GATEWAYS = 0x0080

IF_TYPE_SOFTWARE_LOOPBACK = 24
IF_TYPE_TUNNEL = 131
IF_OPER_STATUS_UP = 1

# NL_NEIGHBOR_STATE
NLNS_UNREACHABLE = 0
NLNS_INCOMPLETE = 1
NLNS_PROBE = 2
NLNS_DELAY = 3
NLNS_STALE = 4
NLNS_REACHABLE = 5
NLNS_PERMANENT = 6


@dataclass(frozen=True)
class AdapterInfo:
    index: int
    name: str  # friendly name, e.g. "Wi-Fi"
    description: str
    mac: str  # "aa:bb:cc:dd:ee:ff" or ""
    ip: str
    prefix_len: int
    gateway: str  # "" when the adapter has no IPv4 gateway
    metric: int
    is_up: bool
    if_type: int


@dataclass(frozen=True)
class ArpEntry:
    ip: str
    mac: str
    state: int
    if_index: int


def format_mac(raw: bytes) -> str:
    return ":".join(f"{b:02x}" for b in raw)


# ---------------------------------------------------------------- structures


class SOCKET_ADDRESS(Structure):
    _fields_ = [("lpSockaddr", c_void_p), ("iSockaddrLength", c_int)]


class IP_ADAPTER_UNICAST_ADDRESS(Structure):
    pass


IP_ADAPTER_UNICAST_ADDRESS._fields_ = [
    ("Length", c_ulong),
    ("Flags", c_ulong),
    ("Next", POINTER(IP_ADAPTER_UNICAST_ADDRESS)),
    ("Address", SOCKET_ADDRESS),
    ("PrefixOrigin", c_int),
    ("SuffixOrigin", c_int),
    ("DadState", c_int),
    ("ValidLifetime", c_ulong),
    ("PreferredLifetime", c_ulong),
    ("LeaseLifetime", c_ulong),
    ("OnLinkPrefixLength", c_ubyte),
]


class IP_ADAPTER_GATEWAY_ADDRESS(Structure):
    pass


IP_ADAPTER_GATEWAY_ADDRESS._fields_ = [
    ("Length", c_ulong),
    ("Reserved", c_ulong),
    ("Next", POINTER(IP_ADAPTER_GATEWAY_ADDRESS)),
    ("Address", SOCKET_ADDRESS),
]


class IP_ADAPTER_ADDRESSES(Structure):
    """IP_ADAPTER_ADDRESSES_LH, declared only up to Ipv6Metric (we never need more)."""


IP_ADAPTER_ADDRESSES._fields_ = [
    ("Length", c_ulong),
    ("IfIndex", c_ulong),
    ("Next", POINTER(IP_ADAPTER_ADDRESSES)),
    ("AdapterName", c_char_p),
    ("FirstUnicastAddress", POINTER(IP_ADAPTER_UNICAST_ADDRESS)),
    ("FirstAnycastAddress", c_void_p),
    ("FirstMulticastAddress", c_void_p),
    ("FirstDnsServerAddress", c_void_p),
    ("DnsSuffix", c_wchar_p),
    ("Description", c_wchar_p),
    ("FriendlyName", c_wchar_p),
    ("PhysicalAddress", c_ubyte * 8),
    ("PhysicalAddressLength", c_ulong),
    ("Flags", c_ulong),
    ("Mtu", c_ulong),
    ("IfType", c_ulong),
    ("OperStatus", c_int),
    ("Ipv6IfIndex", c_ulong),
    ("ZoneIndices", c_ulong * 16),
    ("FirstPrefix", c_void_p),
    ("TransmitLinkSpeed", c_uint64),
    ("ReceiveLinkSpeed", c_uint64),
    ("FirstWinsServerAddress", c_void_p),
    ("FirstGatewayAddress", POINTER(IP_ADAPTER_GATEWAY_ADDRESS)),
    ("Ipv4Metric", c_ulong),
    ("Ipv6Metric", c_ulong),
]


class MIB_IPNET_ROW2(Structure):
    _fields_ = [
        ("Address", c_ubyte * 28),  # SOCKADDR_INET
        ("InterfaceIndex", c_ulong),
        ("InterfaceLuid", c_uint64),
        ("PhysicalAddress", c_ubyte * 32),
        ("PhysicalAddressLength", c_ulong),
        ("State", c_int),
        ("Flags", c_ubyte),
        ("ReachabilityTime", c_ulong),
    ]


assert ctypes.sizeof(MIB_IPNET_ROW2) == 88


class MIB_IPNET_TABLE2(Structure):
    _fields_ = [("NumEntries", c_ulong), ("Table", MIB_IPNET_ROW2 * 1)]


def _iphlpapi():
    return ctypes.WinDLL("iphlpapi.dll", use_last_error=True)


def _ipv4_from_sockaddr(ptr: int) -> str | None:
    if not ptr:
        return None
    raw = ctypes.string_at(ptr, 8)  # sockaddr_in: family(2) port(2) addr(4)
    if int.from_bytes(raw[0:2], "little") != AF_INET:
        return None
    return str(ipaddress.IPv4Address(raw[4:8]))


# ---------------------------------------------------------------- adapters


def list_adapters() -> list[AdapterInfo]:
    """Return every adapter's first IPv4 address (one entry per adapter with IPv4)."""
    api = _iphlpapi()
    func = api.GetAdaptersAddresses
    func.argtypes = [c_ulong, c_ulong, c_void_p, c_void_p, POINTER(c_ulong)]
    func.restype = c_ulong
    flags = GAA_FLAG_INCLUDE_GATEWAYS | GAA_FLAG_SKIP_ANYCAST | GAA_FLAG_SKIP_MULTICAST | GAA_FLAG_SKIP_DNS_SERVER

    size = c_ulong(16 * 1024)
    for _ in range(4):
        buf = ctypes.create_string_buffer(size.value)
        rc = func(AF_INET, flags, None, buf, byref(size))
        if rc == NO_ERROR:
            break
        if rc != ERROR_BUFFER_OVERFLOW:
            raise OSError(rc, f"GetAdaptersAddresses failed ({rc})")
    else:
        raise OSError(ERROR_BUFFER_OVERFLOW, "GetAdaptersAddresses: buffer kept growing")

    result: list[AdapterInfo] = []
    node = ctypes.cast(buf, POINTER(IP_ADAPTER_ADDRESSES))
    while node:
        a = node.contents
        ip, prefix = None, 0
        ua = a.FirstUnicastAddress
        while ua:
            candidate = _ipv4_from_sockaddr(ua.contents.Address.lpSockaddr)
            if candidate and not candidate.startswith("169.254."):
                ip, prefix = candidate, ua.contents.OnLinkPrefixLength
                break
            ua = ua.contents.Next
        gateway = ""
        gw = a.FirstGatewayAddress
        while gw:
            candidate = _ipv4_from_sockaddr(gw.contents.Address.lpSockaddr)
            if candidate and candidate != "0.0.0.0":
                gateway = candidate
                break
            gw = gw.contents.Next
        if ip:
            mac_len = min(a.PhysicalAddressLength, 8)
            result.append(
                AdapterInfo(
                    index=a.IfIndex,
                    name=a.FriendlyName or "",
                    description=a.Description or "",
                    mac=format_mac(bytes(a.PhysicalAddress[:mac_len])) if mac_len == 6 else "",
                    ip=ip,
                    prefix_len=prefix,
                    gateway=gateway,
                    metric=a.Ipv4Metric,
                    is_up=a.OperStatus == IF_OPER_STATUS_UP,
                    if_type=a.IfType,
                )
            )
        node = a.Next
    return result


# ---------------------------------------------------------------- ARP


def send_arp(ip: str) -> str | None:
    """Resolve one IPv4 address with SendARP. Returns the MAC, or None if no reply.

    Blocks for up to a few seconds when nobody answers; ctypes releases the GIL so
    many of these can run in parallel threads.
    """
    api = _iphlpapi()
    func = api.SendARP
    func.argtypes = [c_ulong, c_ulong, c_void_p, POINTER(c_ulong)]
    func.restype = c_ulong
    dest = int.from_bytes(ipaddress.IPv4Address(ip).packed, "little")  # network byte order in memory
    mac_buf = (c_ubyte * 8)()
    length = c_ulong(8)
    rc = func(dest, 0, mac_buf, byref(length))
    if rc != NO_ERROR or length.value != 6:
        return None
    mac = format_mac(bytes(mac_buf[:6]))
    if mac == "00:00:00:00:00:00":
        return None
    return mac


def read_arp_table() -> list[ArpEntry]:
    """Return the IPv4 neighbour (ARP) table via GetIpNetTable2."""
    api = _iphlpapi()
    get = api.GetIpNetTable2
    get.argtypes = [c_ulong, POINTER(POINTER(MIB_IPNET_TABLE2))]
    get.restype = c_ulong
    free = api.FreeMibTable
    free.argtypes = [c_void_p]
    free.restype = None

    table_ptr = POINTER(MIB_IPNET_TABLE2)()
    rc = get(AF_INET, byref(table_ptr))
    if rc != NO_ERROR:
        raise OSError(rc, f"GetIpNetTable2 failed ({rc})")
    try:
        count = table_ptr.contents.NumEntries
        rows_addr = ctypes.addressof(table_ptr.contents) + MIB_IPNET_TABLE2.Table.offset
        rows = (MIB_IPNET_ROW2 * count).from_address(rows_addr)
        entries: list[ArpEntry] = []
        for row in rows:
            raw = bytes(row.Address)
            if int.from_bytes(raw[0:2], "little") != AF_INET or row.PhysicalAddressLength != 6:
                continue
            entries.append(
                ArpEntry(
                    ip=str(ipaddress.IPv4Address(raw[4:8])),
                    mac=format_mac(bytes(row.PhysicalAddress[:6])),
                    state=row.State,
                    if_index=row.InterfaceIndex,
                )
            )
        return entries
    finally:
        free(table_ptr)
