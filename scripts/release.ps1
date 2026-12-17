<#
.SYNOPSIS
  Builds a release locally and prepares everything for `gh release create`. Does not publish anything.

.DESCRIPTION
  1. scripts\build.ps1            -> dist\Nookwatch\ and the portable zip
  2. scripts\build-installer.ps1  -> dist\Nookwatch-Setup-<version>.exe
  3. dist\release\                -> the two files, SHA256SUMS.txt and release-notes.md
     (notes come from .github\release-notes.md with {{VERSION}} and {{CHECKSUMS}} filled in)
  4. prints the exact `gh release create` command to run yourself.

  Bump the version in pyproject.toml first (then `uv sync`), commit, and tag it:
    git tag vX.Y.Z ; git push origin vX.Y.Z
#>
[CmdletBinding()]
param(
    [switch]$SkipBuild  # reuse what is already in dist\ (only for re-running the packaging steps)
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw "No .venv found. Run 'uv sync' first." }
$version = & $python -c "import tomllib; print(tomllib.load(open('pyproject.toml','rb'))['project']['version'])"
if ($LASTEXITCODE -ne 0 -or -not $version) { throw 'Could not read the version from pyproject.toml' }
$tag = "v$version"

if (git status --porcelain) { Write-Warning 'The working tree has uncommitted changes.' }
$tagCommit = git rev-parse -q --verify "refs/tags/$tag^{commit}" 2>$null
if (-not $tagCommit) {
    Write-Warning "Tag $tag does not exist yet: git tag $tag ; git push origin $tag"
} elseif ($tagCommit -ne (git rev-parse HEAD)) {
    Write-Warning "Tag $tag does not point at the current commit."
}

if (-not $SkipBuild) {
    & (Join-Path $PSScriptRoot 'build.ps1')
    if ($LASTEXITCODE -ne 0) { throw 'build.ps1 failed' }
    & (Join-Path $PSScriptRoot 'build-installer.ps1')
    if ($LASTEXITCODE -ne 0) { throw 'build-installer.ps1 failed' }
}

$setup = "Nookwatch-Setup-$version.exe"
$zip = "Nookwatch-$version-portable.zip"
foreach ($f in $setup, $zip) {
    if (-not (Test-Path (Join-Path $root "dist\$f"))) { throw "dist\$f is missing" }
}

$out = Join-Path $root 'dist\release'
if (Test-Path $out) { Remove-Item $out -Recurse -Force }
New-Item -ItemType Directory $out | Out-Null
Copy-Item (Join-Path $root "dist\$setup"), (Join-Path $root "dist\$zip") $out

# sha256sum-compatible: "<hash>  <file>"
$lines = foreach ($f in $setup, $zip) {
    "$((Get-FileHash (Join-Path $out $f) -Algorithm SHA256).Hash.ToLower())  $f"
}
$lines | Set-Content (Join-Path $out 'SHA256SUMS.txt') -Encoding ascii

$template = Get-Content (Join-Path $root '.github\release-notes.md') -Raw
$template.Replace('{{VERSION}}', $version).Replace('{{CHECKSUMS}}', ($lines -join "`n")) |
    Set-Content (Join-Path $out 'release-notes.md') -Encoding utf8

Write-Host ''
Write-Host "Prepared $tag in dist\release:" -ForegroundColor Green
Get-ChildItem $out | ForEach-Object { Write-Host ("  {0}  ({1:N1} MB)" -f $_.Name, ($_.Length / 1MB)) }
Write-Host ''
Write-Host 'Review dist\release\release-notes.md, make sure the tag is pushed, then run (from the repo root):' -ForegroundColor Cyan
Write-Host ''
Write-Host "gh release create $tag --draft --verify-tag --title `"Nookwatch $version`" --notes-file dist\release\release-notes.md dist\release\$setup dist\release\$zip dist\release\SHA256SUMS.txt"
Write-Host ''
Write-Host 'It creates a DRAFT; review it on GitHub and publish from there.'
