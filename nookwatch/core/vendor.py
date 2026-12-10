"""MAC vendor lookup against the bundled IEEE list.

The list (~55k prefixes) is not kept in memory: each lookup batch streams the file
once. Vendors are stored per device, so this only runs for devices we haven't named
a vendor for yet.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

DATA_FILE = Path(__file__).resolve().parent / "data" / "oui.tsv"
PRIVATE_MAC = "Private MAC"

# Registry prefix lengths in hex digits: MA-S (36 bit), MA-M (28 bit), MA-L (24 bit).
_PREFIX_LENGTHS = (9, 7, 6)


def _hex(mac: str) -> str:
    return "".join(c for c in mac.upper() if c in "0123456789ABCDEF")


def is_private_mac(mac: str) -> bool:
    """Locally administered MAC (randomised/private): second hex digit is 2, 6, A or E."""
    digits = _hex(mac)
    return len(digits) >= 2 and digits[1] in "26AE"


def lookup_many(macs: Iterable[str], data_file: Path = DATA_FILE) -> dict[str, str]:
    """Map each MAC to its vendor, PRIVATE_MAC, or "" when unknown."""
    macs = list(dict.fromkeys(macs))
    result: dict[str, str] = {}
    wanted: dict[str, set[str]] = {}  # hex prefix -> macs needing it
    for mac in macs:
        if is_private_mac(mac):
            result[mac] = PRIVATE_MAC
            continue
        result[mac] = ""
        digits = _hex(mac)
        for n in _PREFIX_LENGTHS:
            if len(digits) >= n:
                wanted.setdefault(digits[:n], set()).add(mac)
    if not wanted:
        return result

    matched_len: dict[str, int] = {}
    try:
        with open(data_file, encoding="utf-8") as fh:
            for line in fh:
                prefix, sep, name = line.partition("\t")
                if not sep or prefix not in wanted:
                    continue
                for mac in wanted[prefix]:
                    if len(prefix) > matched_len.get(mac, 0):  # longest prefix wins
                        matched_len[mac] = len(prefix)
                        result[mac] = name.strip()
    except FileNotFoundError:
        pass
    return result


def lookup(mac: str, data_file: Path = DATA_FILE) -> str:
    return lookup_many([mac], data_file)[mac]
