Nookwatch {{VERSION}} - a small Windows app that watches your home network: it sweeps the local subnet,
keeps a list of the devices it has seen and tells you when something new shows up. Everything stays on your
PC (no internet access, no telemetry).

## Install

- **Installer** - run `Nookwatch-Setup-{{VERSION}}.exe`. It installs for your user only (no admin rights) and
  upgrades an existing install in place.
- **Portable** - unzip `Nookwatch-{{VERSION}}-portable.zip` anywhere and run `Nookwatch.exe`.

The files are **not code-signed**, so Windows SmartScreen may show "Windows protected your PC": click
**More info**, then **Run anyway**.

Windows may ask once whether Nookwatch may use the network (it is for the mDNS name lookup): allow
**Private networks** only.

## Checksums (SHA-256)

Check a download with `Get-FileHash <file>` in PowerShell; the value must match below (also attached as
`SHA256SUMS.txt`).

```
{{CHECKSUMS}}
```
