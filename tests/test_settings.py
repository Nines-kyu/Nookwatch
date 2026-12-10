import json

from nookwatch.core import paths, settings
from nookwatch.core.settings import Settings


def test_data_dir_uses_override(isolated_data_dir):
    assert paths.data_dir() == isolated_data_dir
    assert isolated_data_dir.is_dir()


def test_defaults_when_missing():
    s = settings.load()
    assert s.scan_interval_minutes == 5
    assert s.offline_after_missed == 3
    assert s.subnet_override == ""


def test_round_trip():
    s = Settings(scan_interval_minutes=10, subnet_override="192.168.0.0/24", start_with_windows=True)
    settings.save(s)
    loaded = settings.load()
    assert loaded == s


def test_bad_types_and_unknown_keys_are_ignored():
    paths.settings_path().write_text(
        json.dumps({"scan_interval_minutes": "ten", "close_to_tray": 1, "offline_after_missed": True,
                    "unknown": 5, "subnet_override": "10.0.0.0/24"}),
        encoding="utf-8",
    )
    s = settings.load()
    assert s.scan_interval_minutes == 5
    assert s.close_to_tray is True
    assert s.offline_after_missed == 3
    assert s.subnet_override == "10.0.0.0/24"


def test_corrupt_file_gives_defaults():
    paths.settings_path().write_text("{not json", encoding="utf-8")
    assert settings.load() == Settings()


def test_values_are_clamped():
    settings.save(Settings(scan_interval_minutes=0, offline_after_missed=-4))
    s = settings.load()
    assert s.scan_interval_minutes == 1
    assert s.offline_after_missed == 1
