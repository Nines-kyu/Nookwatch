<#
.SYNOPSIS
  Compiles installer\nookwatch.iss into dist\Nookwatch-Setup-<version>.exe.
  Run scripts\build.ps1 first (it produces dist\Nookwatch).
  Inno Setup 6 is an external tool: https://jrsoftware.org/isinfo.php
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not (Test-Path 'dist\Nookwatch\Nookwatch.exe')) { throw 'dist\Nookwatch is missing. Run scripts\build.ps1 first.' }

$candidates = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
)
$iscc = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) {
    $cmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($cmd) { $iscc = $cmd.Source }
}
if (-not $iscc) { throw 'Inno Setup 6 (ISCC.exe) not found.' }

$python = Join-Path $root '.venv\Scripts\python.exe'
$version = & $python -c "import tomllib; print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])"
if ($LASTEXITCODE -ne 0 -or -not $version) { throw 'Could not read the version from pyproject.toml' }

& $iscc "/DAppVersion=$version" installer\nookwatch.iss
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup compile failed' }
$setup = "dist\Nookwatch-Setup-$version.exe"
Write-Host "Wrote $setup ($([math]::Round((Get-Item $setup).Length / 1MB, 1)) MB)" -ForegroundColor Green
