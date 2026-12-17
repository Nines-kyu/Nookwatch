<#
.SYNOPSIS
  Builds Nookwatch from a clean state with Nuitka (standalone, onedir) and zips it.

.DESCRIPTION
  dist\Nookwatch\Nookwatch.exe         the windowed app (no console)
  dist\Nookwatch\nookwatch-cli.exe     the command-line tool (console)
  dist\Nookwatch-<version>-portable.zip

  The CLI is called nookwatch-cli.exe because Windows file names are case-insensitive
  and nookwatch.exe would collide with Nookwatch.exe.

  Needs the project venv (uv sync, then Nuitka from the dev group). On first use Nuitka
  downloads its own C compiler into %LOCALAPPDATA%\Nuitka.
#>
[CmdletBinding()]
param(
    [switch]$SkipZip
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw "No .venv found. Run 'uv sync' first." }

$version = & $python -c "import tomllib; print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])"
if ($LASTEXITCODE -ne 0 -or -not $version) { throw 'Could not read the version from pyproject.toml' }
$fileVersion = (($version -replace '[^0-9.]', '') + '.0.0.0').Split('.')[0..3] -join '.'
Write-Host "Building Nookwatch $version" -ForegroundColor Cyan

# clean state
foreach ($dir in 'build', 'dist') {
    if (Test-Path $dir) { Remove-Item $dir -Recurse -Force }
}
New-Item -ItemType Directory -Force build, dist | Out-Null

& $python scripts\make_icon.py
if ($LASTEXITCODE -ne 0) { throw 'Icon generation failed' }

$common = @(
    '--standalone',
    '--assume-yes-for-downloads',
    '--remove-output',
    '--include-package=nookwatch',
    '--include-package-data=nookwatch',
    '--include-package=zeroconf',
    '--include-package=ifaddr',
    '--include-distribution-metadata=nookwatch',
    '--no-prefer-source-code',
    '--nofollow-import-to=ifaddr.test_ifaddr',
    '--nofollow-import-to=unittest',
    '--nofollow-import-to=pytest',
    '--windows-icon-from-ico=packaging\nookwatch.ico',
    '--company-name=Navi Rosca',
    '--product-name=Nookwatch',
    "--file-version=$fileVersion",
    "--product-version=$fileVersion",
    '--copyright=Copyright (c) Navi Rosca',
    '--python-flag=no_docstrings'
)

# --- windowed app
& $python -m nuitka @common `
    --enable-plugin=pyside6 `
    --include-qt-plugins=platforms,styles `
    --noinclude-qt-plugins=imageformats,iconengines,tls `
    --windows-console-mode=disable `
    '--file-description=Nookwatch - watches the home network' `
    --output-dir=build\gui `
    --output-filename=Nookwatch.exe `
    packaging\entry_gui.py
if ($LASTEXITCODE -ne 0) { throw 'Nuitka build of Nookwatch.exe failed' }

# --- console tool (core only, no Qt)
& $python -m nuitka @common `
    --nofollow-import-to=nookwatch.ui `
    --nofollow-import-to=PySide6 `
    --windows-console-mode=force `
    '--file-description=Nookwatch command line' `
    --output-dir=build\cli `
    --output-filename=nookwatch-cli.exe `
    packaging\entry_cli.py
if ($LASTEXITCODE -ne 0) { throw 'Nuitka build of nookwatch-cli.exe failed' }

# --- assemble one folder; the CLI only needs files the app folder already has
$out = Join-Path $root 'dist\Nookwatch'
Move-Item (Join-Path $root 'build\gui\entry_gui.dist') $out
Copy-Item (Join-Path $root 'build\cli\entry_cli.dist\nookwatch-cli.exe') $out
Copy-Item (Join-Path $root 'packaging\nookwatch.ico') $out   # toast icon, see core\appid.py

if (-not $SkipZip) {
    $zip = Join-Path $root "dist\Nookwatch-$version-portable.zip"
    Compress-Archive -Path $out -DestinationPath $zip -CompressionLevel Optimal
    Write-Host "Wrote $zip ($([math]::Round((Get-Item $zip).Length / 1MB, 1)) MB)" -ForegroundColor Green
}
$size = (Get-ChildItem $out -Recurse -File | Measure-Object Length -Sum).Sum
Write-Host "Folder: $out ($([math]::Round($size / 1MB, 1)) MB)" -ForegroundColor Green
