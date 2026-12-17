"""Command-line entry point: `nookwatch scan`, `nookwatch devices`."""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from datetime import datetime

from nookwatch import __version__
from nookwatch.core import settings as settings_mod
from nookwatch.core import vendor
from nookwatch.core.network import NetworkError
from nookwatch.core.service import run_once, sweep
from nookwatch.core.storage import Device, Store


def format_table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    widths = [len(h) for h in headers]
    for row in rows:
        widths = [max(w, len(c)) for w, c in zip(widths, row)]
    def line(cells):
        return "  ".join(c.ljust(w) for c, w in zip(cells, widths)).rstrip()
    out = [line(headers), line(["-" * w for w in widths])]
    out += [line(r) for r in rows]
    return "\n".join(out)


def local_time(dt: datetime | None) -> str:
    return dt.astimezone().strftime("%Y-%m-%d %H:%M") if dt else ""


def _status(d: Device) -> str:
    status = "online" if d.online else "offline"
    return f"{status} NEW" if d.is_new else status


def devices_table(devices: Sequence[Device]) -> str:
    rows = [
        [_status(d), d.display_name, d.last_ip, d.mac, d.maker, d.owner, d.type, local_time(d.first_seen),
         local_time(d.last_seen)]
        for d in devices
    ]
    return format_table(["Status", "Name", "IP", "MAC", "Maker", "Owner", "Type", "First seen", "Last seen"], rows)


def _settings_from_args(args) -> settings_mod.Settings:
    s = settings_mod.load()
    if getattr(args, "subnet", None):
        s.subnet_override = args.subnet
    if getattr(args, "adapter", None):
        s.adapter_override = args.adapter
    return s


def cmd_scan(args) -> int:
    settings = _settings_from_args(args)
    try:
        if args.no_save:
            cycle = sweep(settings)
            macs = [s.mac for s in cycle.result.sightings]
            makers = vendor.lookup_many(macs)
            new = set()
            names = {}
        else:
            with Store() as store:
                cycle, outcome = run_once(store, settings)
                stored = {d.mac: d for d in store.devices()}
            makers = {mac: d.maker for mac, d in stored.items()}
            names = {mac: d.display_name for mac, d in stored.items()}
            new = set(outcome.new_devices)
    except NetworkError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    info, result = cycle.info, cycle.result
    adapter = f"{info.adapter_name} ({info.ip})" if info.ip else "no local adapter"
    print(f"Network {result.network} via {adapter}, gateway {info.gateway or '-'}")
    rows = [
        [s.ip, s.mac, makers.get(s.mac, ""), names.get(s.mac, ""), "NEW" if s.mac in new else "", s.source]
        for s in result.sightings
    ]
    print(format_table(["IP", "MAC", "Maker", "Name", "", "Via"], rows))
    print(f"\n{len(result.sightings)} devices, {result.hosts_scanned} addresses swept in {result.duration:.1f}s"
          + (f", {len(new)} new" if new else ""))
    return 0


def cmd_devices(args) -> int:
    with Store() as store:
        devices = store.devices()
    if args.online:
        devices = [d for d in devices if d.online]
    if not devices:
        print("No devices stored yet. Run `nookwatch scan` first.")
        return 0
    print(devices_table(devices))
    print(f"\n{len(devices)} devices")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="nookwatch", description="Watch the home network.")
    parser.add_argument("--version", action="version", version=f"nookwatch {__version__}")
    parser.add_argument("-v", "--verbose", action="store_true", help="log progress")
    sub = parser.add_subparsers(dest="command")

    p_scan = sub.add_parser("scan", help="sweep the network once and print what answered")
    p_scan.add_argument("--subnet", help="sweep this CIDR instead of the detected subnet")
    p_scan.add_argument("--adapter", help="use this adapter (friendly name or description)")
    p_scan.add_argument("--no-save", action="store_true", help="don't record the results")
    p_scan.set_defaults(func=cmd_scan)

    p_dev = sub.add_parser("devices", help="list stored devices")
    p_dev.add_argument("--online", action="store_true", help="only devices currently online")
    p_dev.set_defaults(func=cmd_devices)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(message)s")
    if args.command is None:
        parser.print_help()
        return 0
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
