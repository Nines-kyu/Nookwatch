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


def current_exe() -> str:
    """Full path of the running Nookwatch.exe.

    Not sys.executable: under Nuitka that is a made-up python.exe next to the exe. The module file name
    is the real one; it is expanded to the long form because TEMP-style paths can arrive as 8.3 names.
    """
    if sys.platform != "win32":
        return sys.executable
    import ctypes

    buf = ctypes.create_unicode_buffer(32768)
    n = ctypes.windll.kernel32.GetModuleFileNameW(None, buf, len(buf))
    path = buf.value if n else sys.executable
    out = ctypes.create_unicode_buffer(32768)
    if ctypes.windll.kernel32.GetLongPathNameW(path, out, len(out)):
        path = out.value
    return path


def command_line(executable: str | None = None, frozen: bool | None = None) -> str:
    """Command that starts the tray app minimised.

    The compiled app registers its own exe; from source it uses the windowless interpreter if there is one.
    """
    if frozen is None:
        frozen = is_frozen()
    exe = Path(executable or (current_exe() if frozen else sys.executable))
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
