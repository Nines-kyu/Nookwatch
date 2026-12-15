import pytest

from nookwatch.core import vendor
from nookwatch.core.vendor import PRIVATE_MAC, is_private_mac, lookup, lookup_many


@pytest.fixture
def oui_file(tmp_path):
    path = tmp_path / "oui.tsv"
    path.write_text(
        "001122\tAcme Networks\n"
        "70B3D5\tIEEE Registration Authority\n"
        "70B3D5123\tTiny Sensor Co\n"
        "8C1F64\tIEEE Registration Authority\n"
        "8C1F641\tMedium Block Ltd\n"
        "BADLINE\n",
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize("mac,private", [
    ("02:00:00:00:00:01", True),
    ("a6:11:22:33:44:55", True),
    ("DA:11:22:33:44:55", True),
    ("fe:11:22:33:44:55", True),
    ("00:11:22:33:44:55", False),
    ("3c:22:fb:00:00:00", False),
    ("01:11:22:33:44:55", False),
])
def test_is_private_mac(mac, private):
    assert is_private_mac(mac) is private


def test_lookup_ma_l(oui_file):
    assert lookup("00:11:22:aa:bb:cc", oui_file) == "Acme Networks"
    assert lookup("00-11-22-AA-BB-CC", oui_file) == "Acme Networks"


def test_longest_prefix_wins(oui_file):
    assert lookup("70:b3:d5:12:3f:ff", oui_file) == "Tiny Sensor Co"
    assert lookup("70:b3:d5:99:00:00", oui_file) == "IEEE Registration Authority"
    assert lookup("8c:1f:64:1a:00:00", oui_file) == "Medium Block Ltd"


def test_private_mac_is_not_looked_up(oui_file):
    assert lookup("02:11:22:33:44:55", oui_file) == PRIVATE_MAC


def test_unknown_and_missing_file(oui_file, tmp_path):
    assert lookup("00:99:99:00:00:00", oui_file) == ""
    assert lookup("00:11:22:00:00:00", tmp_path / "missing.tsv") == ""


def test_lookup_many(oui_file):
    result = lookup_many(["00:11:22:00:00:01", "06:00:00:00:00:00", "00:99:99:00:00:00"], oui_file)
    assert result == {"00:11:22:00:00:01": "Acme Networks", "06:00:00:00:00:00": PRIVATE_MAC,
                      "00:99:99:00:00:00": ""}


def test_bundled_list_is_present_and_usable():
    assert vendor.DATA_FILE.is_file()
    # Xerox holds 00:00:00 in the IEEE list; a stable entry to check the bundled file parses.
    assert "XEROX" in lookup("00:00:00:12:34:56").upper()


def test_all_three_registry_tiers_are_in_the_bundled_list():
    lengths = set()
    with open(vendor.DATA_FILE, encoding="utf-8") as fh:
        for line in fh:
            prefix, sep, name = line.rstrip("\n").partition("\t")
            assert sep and name, f"malformed line: {line!r}"
            lengths.add(len(prefix))
    assert lengths == {6, 7, 9}  # MA-L, MA-M, MA-S


def test_each_tier_resolves_independently(oui_file):
    # A MAC only matches the tier whose prefix it actually carries.
    assert lookup("70:b3:d5:12:30:00", oui_file) == "Tiny Sensor Co"  # MA-S (9 digits)
    assert lookup("70:b3:d5:12:40:00", oui_file) == "IEEE Registration Authority"  # sibling falls back to MA-L
    assert lookup("8c:1f:64:10:00:00", oui_file) == "Medium Block Ltd"  # MA-M (7 digits)
    assert lookup("8c:1f:64:20:00:00", oui_file) == "IEEE Registration Authority"


def test_prefix_missing_from_every_tier_is_blank_not_an_error(oui_file):
    # Real-world case: c0:4b:24 and a4:f4:db are not in the bundled list, so the maker stays blank
    # (shown as "Unknown" in the UI) instead of being guessed from a neighbouring prefix.
    assert lookup_many(["c0:4b:24:00:00:01", "a4:f4:db:00:00:01"], oui_file) == {
        "c0:4b:24:00:00:01": "", "a4:f4:db:00:00:01": ""}
