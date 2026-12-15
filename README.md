# Nookwatch

A small personal Windows app that watches the home network: it sweeps the local
subnet, keeps a list of the devices it has seen, and tells you when something new
shows up.

Windows 10/11 only. No admin rights and no Npcap needed: discovery uses the
Win32 `SendARP` and `GetIpNetTable2` calls from `iphlpapi.dll`.

## Layout

- `nookwatch/core` - network detection, scanner, vendor lookup, storage. No UI
  imports, so it can run headless.
- `nookwatch/ui` - the PySide6 desktop app (window, tray, notifications).
- `nookwatch/cli.py` - command-line entry point.
- `tests` - unit tests. They never touch the real network.

Data (SQLite database, settings) is stored in `%APPDATA%\Nookwatch`.

## What it does

- Finds the active IPv4 adapter (the one with a default gateway, lowest metric)
  and sweeps its subnet. Subnets larger than /22 are narrowed to your own /24.
  Adapter and subnet can be overridden in Settings.
- Sweeps with `SendARP` in a thread pool (a /24 takes a few seconds) and merges in
  fresh entries from the ARP cache.
- Looks up the maker from the bundled IEEE list. Randomised (locally administered)
  MACs are shown as "Private MAC".
- Keeps every device by MAC with name, owner, type, known flag and notes. A device
  goes offline only after N missed scans (default 3), so sleeping phones don't flicker.
- Lives in the tray, scans every N minutes (default 5) and shows a notification
  once for each device that isn't marked known. It stays flagged "New" until you
  acknowledge it or mark it known.

## The window

Dark theme with one teal accent (all colours live in `nookwatch/ui/theme.py`). The chips above
the table (Online / All / New / Unknown) are the status filter; "Unknown" means not marked known.
New devices get a "New" pill and an accent bar on the row's left edge. Click the star to mark a
device as known. Times are relative, with the full timestamp in the tooltip. Column widths, order
and sort are remembered in `ui_state.json` next to the database.

## Start with Windows

Settings > "Start with Windows" adds a per-user `Nookwatch` value under
`HKCU\Software\Microsoft\Windows\CurrentVersion\Run` that starts the app in the
tray. Unticking it removes that value again; nothing else is changed.

## Refreshing the vendor list

```powershell
uv run python scripts/update_oui.py
```

## Development

Uses [uv](https://docs.astral.sh/uv/).

```powershell
uv sync                 # create .venv and install dependencies
uv run pytest           # run the test suite
uv run nookwatch scan   # one sweep, printed as a table
uv run nookwatch devices
uv run nookwatch-gui    # desktop app (add --minimized to start in the tray)
```

`nookwatch scan` also takes `--subnet CIDR`, `--adapter NAME` and `--no-save`.
