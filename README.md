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

## Development

Uses [uv](https://docs.astral.sh/uv/).

```powershell
uv sync                 # create .venv and install dependencies
uv run pytest           # run the test suite
uv run nookwatch scan   # one sweep, printed as a table
uv run nookwatch devices
uv run nookwatch-gui    # desktop app
```
