import pytest

from nookwatch.core import autostart, win32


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
def no_real_registry(monkeypatch):
    """Tests must never write the real HKCU Run key."""

    def blocked(*_args, **_kwargs):
        raise AssertionError("test tried to touch the real registry")

    for name in ("get", "set", "delete"):
        monkeypatch.setattr(autostart.WinRegRunKey, name, blocked)
