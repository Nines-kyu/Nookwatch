"""Start with Windows: a per-user value under HKCU\\...\\Run (no admin needed).

Turning it off removes only our own value, so the change is fully undone.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Protocol

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "Nookwatch"


class RunKey(Protocol):
    def get(self, name: str) -> str | None: ...
    def set(self, name: str, value: str) -> None: ...
    def delete(self, name: str) -> None: ...


class WinRegRunKey:
    """HKEY_CURRENT_USER Run key via winreg."""

    def get(self, name: str) -> str | None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                value, _type = winreg.QueryValueEx(key, name)
                return str(value)
        except FileNotFoundError:
            return None

    def set(self, name: str, value: str) -> None:
        import winreg

        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)

    def delete(self, name: str) -> None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, name)
        except FileNotFoundError:
            pass


def is_frozen() -> bool:
    """True when running as the compiled Nookwatch.exe (Nuitka sets __compiled__, PyInstaller sets sys.frozen)."""
    return "__compiled__" in globals() or bool(getattr(sys, "frozen", False))


def command_line(executable: str | None = None, frozen: bool | None = None) -> str:
    """Command that starts the tray app minimised.

    The compiled app registers its own exe; from source it uses the windowless interpreter if there is one.
    """
    exe = Path(executable or sys.executable)
    if frozen is None:
        frozen = is_frozen()
    if frozen:
        return f'"{exe}" --minimized'
    pythonw = exe.with_name("pythonw.exe")
    if pythonw.exists():
        exe = pythonw
    return f'"{exe}" -m nookwatch.ui.app --minimized'


def is_enabled(key: RunKey | None = None) -> bool:
    key = key or WinRegRunKey()
    return key.get(VALUE_NAME) is not None


def is_current(key: RunKey | None = None, executable: str | None = None, frozen: bool | None = None) -> bool:
    """Enabled and pointing at this installation."""
    key = key or WinRegRunKey()
    return key.get(VALUE_NAME) == command_line(executable, frozen)


def set_enabled(
    enabled: bool, key: RunKey | None = None, executable: str | None = None, frozen: bool | None = None
) -> None:
    key = key or WinRegRunKey()
    if enabled:
        key.set(VALUE_NAME, command_line(executable, frozen))
    else:
        key.delete(VALUE_NAME)


def refresh(key: RunKey | None = None, executable: str | None = None, frozen: bool | None = None) -> bool:
    """If start-with-Windows is on but points somewhere else (app moved, reinstalled, upgraded), repoint it.

    Only the compiled app does this: a run from source must not take over an installed copy's entry.
    Never turns the setting on. Returns True when the value was rewritten.
    """
    if frozen is None:
        frozen = is_frozen()
    if not frozen:
        return False
    key = key or WinRegRunKey()
    if key.get(VALUE_NAME) is None or is_current(key, executable, frozen):
        return False
    key.set(VALUE_NAME, command_line(executable, frozen))
    return True
