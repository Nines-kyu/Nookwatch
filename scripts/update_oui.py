"""Refresh the bundled vendor list from the IEEE registries.

    uv run python scripts/update_oui.py

Downloads MA-L (24-bit), MA-M (28-bit) and MA-S (36-bit) assignments and writes
nookwatch/core/data/oui.tsv as "<HEX PREFIX>\\t<organisation>" lines, sorted.
Standard library only.
"""

from __future__ import annotations

import csv
import io
import sys
import urllib.request
from pathlib import Path

SOURCES = {
    "MA-L": "https://standards-oui.ieee.org/oui/oui.csv",
    "MA-M": "https://standards-oui.ieee.org/oui28/mam.csv",
    "MA-S": "https://standards-oui.ieee.org/oui36/oui36.csv",
}
OUT = Path(__file__).resolve().parent.parent / "nookwatch" / "core" / "data" / "oui.tsv"


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (oui-refresh)"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read().decode("utf-8", errors="replace")


def parse(text: str) -> dict[str, str]:
    entries: dict[str, str] = {}
    for row in csv.DictReader(io.StringIO(text)):
        prefix = (row.get("Assignment") or "").strip().upper()
        name = " ".join((row.get("Organization Name") or "").split())
        if prefix and name and all(c in "0123456789ABCDEF" for c in prefix):
            entries[prefix] = name.replace("\t", " ")
    return entries


def main() -> int:
    merged: dict[str, str] = {}
    for label, url in SOURCES.items():
        print(f"Downloading {label} from {url} ...")
        entries = parse(fetch(url))
        if len(entries) < 100:
            print(f"  only {len(entries)} entries - refusing to overwrite", file=sys.stderr)
            return 1
        print(f"  {len(entries)} entries")
        merged.update(entries)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"{prefix}\t{name}\n" for prefix, name in sorted(merged.items())]
    OUT.write_text("".join(lines), encoding="utf-8", newline="\n")
    print(f"Wrote {len(lines)} prefixes to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
