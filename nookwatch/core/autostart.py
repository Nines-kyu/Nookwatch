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


def command_line(executable: str | None = None) -> str:
    """Command that starts the tray app minimised, using the windowless interpreter if there is one."""
    exe = Path(executable or sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    if pythonw.exists():
        exe = pythonw
    return f'"{exe}" -m nookwatch.ui.app --minimized'


def is_enabled(key: RunKey | None = None) -> bool:
    key = key or WinRegRunKey()
    return key.get(VALUE_NAME) is not None


def is_current(key: RunKey | None = None, executable: str | None = None) -> bool:
    """Enabled and pointing at this installation."""
    key = key or WinRegRunKey()
    return key.get(VALUE_NAME) == command_line(executable)


def set_enabled(enabled: bool, key: RunKey | None = None, executable: str | None = None) -> None:
    key = key or WinRegRunKey()
    if enabled:
        key.set(VALUE_NAME, command_line(executable))
    else:
        key.delete(VALUE_NAME)
