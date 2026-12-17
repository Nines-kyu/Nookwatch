"""Nookwatch - watches the home network."""

from importlib.metadata import PackageNotFoundError, version

try:
    # pyproject.toml is the only place the version is written; the build bundles this metadata
    # (--include-distribution-metadata in scripts/build.ps1) so the compiled app can read it too.
    __version__ = version("nookwatch")
except PackageNotFoundError:  # run from a bare source tree that was never installed
    __version__ = "0.0.0+unknown"
