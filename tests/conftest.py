import socket

import pytest

from nookwatch.core import autostart, mdns, win32


REAL_ZEROCONF_BACKEND = mdns.zeroconf_backend  # kept for the tests that run it against a fake zeroconf module


class NetworkBlocked(BaseException):
    """Derives from BaseException so a broad `except Exception` in the code under test can't swallow it."""


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    """Every test gets its own data directory, never the real %APPDATA%\\Nookwatch."""
    monkeypatch.setenv("NOOKWATCH_DATA_DIR", str(tmp_path / "data"))
    return tmp_path / "data"


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    """Fail loudly if any test reaches the real iphlpapi functions."""

    def blocked(*_args, **_kwargs):
        raise AssertionError("test tried to touch the real network")

    for name in ("list_adapters", "send_arp", "read_arp_table"):
        monkeypatch.setattr(win32, name, blocked)


@pytest.fixture(autouse=True)
def no_real_lan_traffic(monkeypatch):
    """No mDNS browse and no packet to a non-loopback address, whatever the code under test does."""

    def blocked_backend(*_args, **_kwargs):
        raise NetworkBlocked("test tried to run a real mDNS browse")

    monkeypatch.setattr(mdns, "zeroconf_backend", blocked_backend)

    def is_local(address) -> bool:
        host = address[0] if isinstance(address, tuple) else address
        return isinstance(host, str) and (host in ("localhost", "") or host.startswith("127."))

    real_connect, real_sendto = socket.socket.connect, socket.socket.sendto

    def guarded_connect(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6) and not is_local(address):
            raise NetworkBlocked(f"test tried to connect to {address}")
        return real_connect(self, address)

    def guarded_sendto(self, data, *args):
        if self.family in (socket.AF_INET, socket.AF_INET6) and not is_local(args[-1]):
            raise NetworkBlocked(f"test tried to send a packet to {args[-1]}")
        return real_sendto(self, data, *args)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "sendto", guarded_sendto)


@pytest.fixture(autouse=True)
def no_real_registry(monkeypatch):
    """Tests must never write the real HKCU Run key."""

    def blocked(*_args, **_kwargs):
        raise AssertionError("test tried to touch the real registry")

    for name in ("get", "set", "delete"):
        monkeypatch.setattr(autostart.WinRegRunKey, name, blocked)
