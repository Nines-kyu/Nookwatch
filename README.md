# Nookwatch

A small personal Windows app that watches the home network: it sweeps the local
subnet, keeps a list of the devices it has seen, and tells you when something new
shows up.

![Nookwatch main window](docs/images/main-window.png)

Windows 10/11 only. No admin rights and no Npcap needed: discovery uses the
Win32 `SendARP` and `GetIpNetTable2` calls from `iphlpapi.dll`.

## Install

Download one of these from the [Releases](../../releases) page:

- **`Nookwatch-Setup-<version>.exe`** - the installer. Per-user (no admin rights), adds a Start Menu
  entry, optionally a desktop shortcut and "Start with Windows", and upgrades in place.
- **`Nookwatch-<version>-portable.zip`** - unzip anywhere and run `Nookwatch.exe`. Nothing is installed.

The downloads are **not code-signed**, so Windows SmartScreen may warn about them: click **More info**,
then **Run anyway**. Each release lists SHA-256 checksums (`SHA256SUMS.txt`) so you can check the files
(`Get-FileHash <file>` in PowerShell).

## What Nookwatch does on your network

In plain words, and nothing more than this:

- **ARP sweep.** On every scan (every 5 minutes by default, set in Settings) it sends an ARP request, using
  the Windows `SendARP` call, to each address in your local subnet and notes which ones answer. It only scans
  the subnet your PC is on (a /24 at most for big networks), never other networks and never the internet.
- **mDNS browse (optional).** After each scan it listens for Bonjour/mDNS announcements for about four
  seconds (UDP port 5353, local multicast only) to learn friendly device names. You can switch it off in Settings.
- **NetBIOS name query (optional).** Only for devices that still have no name, it sends a small NetBIOS
  node-status query (UDP port 137) straight to that device. You can switch it off in Settings.
- **Maker names are offline.** The IEEE vendor (OUI) list is bundled with the app and looked up locally.
- **No internet access, no telemetry, no accounts.** Nookwatch never connects to any server and nothing
  leaves your PC. Everything it knows is stored locally in `%APPDATA%\Nookwatch` (a SQLite database plus
  small settings files). Deleting that folder removes it all.
- **No admin rights and no Npcap/WinPcap.** It uses ordinary Windows network calls.
- **Firewall prompt.** Windows may ask once whether Nookwatch may use the network. That prompt is for the
  mDNS step; allow **Private networks** only. If you decline, mDNS is skipped and the scan works as before.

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

Dark theme with one soft-blue accent (all colours live in `nookwatch/ui/theme.py`). The chips above
the table (Online / All / New / Unknown) are the status filter; "Unknown" means not marked known.
New devices get a "New" pill and an accent bar on the row's left edge (the **New** chip shows just those). Click the star to mark a
device as known. Times are relative, with the full timestamp in the tooltip. Column widths, order
and sort are remembered in `ui_state.json` next to the database.

![The New filter](docs/images/new-devices.png)

Double-click a row for the device details (names and where they came from, other MACs, notes,
first/last seen and online history). F2 or "Rename" in the right-click menu edits the name in place.

![Device details with a merged device and its history](docs/images/device-details.png)

## Names

A device has two names that are kept apart. The name you type always wins. If you haven't typed one,
the Name column shows an automatic name in muted text; hover it to see where it came from. Sources, in
order of priority (a weaker source never overwrites a stronger one):

1. **This PC** - this computer is recognised by its own adapter(s) (it never answers its own ARP probe)
   and named "This PC (<computer name>)".
2. **Import** - names from your router's client list (below).
3. **mDNS** - after each scan Nookwatch listens for Bonjour/mDNS announcements for about 4 seconds
   (Chromecast, AirPlay, HomeKit, printers, Spotify Connect, workstations...) and maps them to devices by IP.
   Friendly names beat host names. The socket is closed again straight afterwards.
4. **NetBIOS** - a tiny UDP 137 node-status query, sent only to devices that still have no name at all.
   Silent when nothing answers.

Both lookups only run as part of a scan, never in between, and can be switched off in Settings.
If Windows Firewall blocks port 5353 (or another program holds it), the mDNS step is logged and skipped;
the scan is unaffected. Windows may ask once whether Python may use the network: allow *private networks*.

### Import names from the router

Many routers don't hand out host names over DNS. Open the router's list of connected devices (DHCP
clients), select the table, copy it, then **Import names...** and paste. Any rough layout works: each device
needs a name plus its IP and/or MAC (any separator or case). You can also open a CSV/text file. A preview
shows which device each line matched and whether the name is new, changed or skipped; nothing is stored until
you press Apply. No router login is used and nothing is stored from the router besides the names.

![Import names preview](docs/images/import-names.png)

## Merging devices

Phones with private (randomised) MACs show up as a new device whenever the MAC changes. Right-click >
**Merge into...** folds a device into another one: the target keeps its name, owner, known flag, notes and
history, and the merged MAC becomes an alias, so a sighting of either MAC updates the same device. Aliases
are listed in the details; **Unmerge** (right-click, or in the details) splits one back out as it was.
When a private-MAC device has the same name as another (offline) device, the menu offers it as a hint; nothing
is ever merged automatically.

## History

Each device's online/offline sessions are recorded and shown in its details as a per-day timeline and a list
(last 7 or 30 days). If Nookwatch wasn't running for a while, a session ends at the device's last answer instead
of stretching across the gap. History and old scan runs older than the retention setting (default 90 days)
are deleted after each scan.

## Settings

![Settings](docs/images/settings.png)

## Start with Windows

Settings > "Start with Windows" adds a per-user `Nookwatch` value under
`HKCU\Software\Microsoft\Windows\CurrentVersion\Run` that starts the app in the
tray. Unticking it removes that value again; nothing else is changed. The installed app registers its own
`Nookwatch.exe` and repoints the value at start-up if the folder changed (a run from source never does that).

## Refreshing the vendor list

A maintainer step, not part of the app: this script downloads the IEEE registry once and rewrites the bundled
list. The app itself never goes online.

```powershell
uv run python scripts/update_oui.py
```

## Build from source

Needs Windows, [uv](https://docs.astral.sh/uv/) and Python 3.13 (uv installs it from `.python-version`).

```powershell
uv sync                 # create .venv and install dependencies (including the dev group)
uv run pytest           # run the test suite
uv run nookwatch scan   # one sweep, printed as a table
uv run nookwatch devices
uv run nookwatch-gui    # desktop app (add --minimized to start in the tray)
```

`nookwatch scan` also takes `--subnet CIDR`, `--adapter NAME` and `--no-save`.
Dependencies: PySide6 and [zeroconf](https://pypi.org/project/zeroconf/) (mDNS); Nuitka is a dev dependency.

### Packaging

Needs the dev dependencies and, for the installer, [Inno Setup 6](https://jrsoftware.org/isinfo.php).
Nuitka downloads its own C compiler on first use.

```powershell
scripts\build.ps1             # dist\Nookwatch\ and dist\Nookwatch-<version>-portable.zip
scripts\build-installer.ps1   # dist\Nookwatch-Setup-<version>.exe (run build.ps1 first)
```

`dist\Nookwatch` is a standalone folder: `Nookwatch.exe` (windowed app) and `nookwatch-cli.exe` (the
console tool; not `nookwatch.exe`, which Windows would treat as the same name as `Nookwatch.exe`).
Qt and PySide6 stay as separate DLL/.pyd files (LGPL). The installer is per-user (no admin), adds a Start Menu
shortcut, an optional desktop shortcut and optional start with Windows, upgrades in place, and on uninstall
asks whether to keep the device database and settings in `%APPDATA%\Nookwatch`.
Both use the AppUserModelID `NaviRosca.Nookwatch`, so notifications are titled "Nookwatch".
`packaging/nookwatch.ico` is rendered from the in-code logo by `scripts/make_icon.py`.

The README screenshots are rendered from made-up devices in a temporary database by
`uv run python scripts/screenshots.py` (it never touches your real data).

### Releasing

Releases are built on your own PC; nothing is published automatically.

1. Bump `version` in `pyproject.toml` (the only place; `nookwatch.__version__` reads it from the package metadata),
   run `uv sync` so the local metadata follows, commit.
2. Tag it: `git tag vX.Y.Z`, then `git push origin vX.Y.Z`.
3. Run `scripts\release.ps1`. It runs `build.ps1` and `build-installer.ps1`, then puts the installer, the portable
   zip, `SHA256SUMS.txt` and `release-notes.md` (from `.github/release-notes.md`) in `dist\release\` and prints the
   exact `gh release create ... --draft` command. It publishes nothing itself; warnings appear if the tag is
   missing or isn't on the current commit.
4. Run the printed command, review the draft on the Releases page, edit the notes if needed, and publish.

## License

[MIT](LICENSE) - Copyright (c) 2026 Navi Rosca. Nookwatch bundles PySide6/Qt (LGPL v3), zeroconf (LGPL v2.1) and the
IEEE OUI list; their licences apply to those parts.
