"""Explicit AppUserModelID, so Windows groups our windows and names our toasts "Nookwatch".

The installer gives the Start Menu shortcut the same ID.
"""

from __future__ import annotations

import ctypes
import sys

APP_USER_MODEL_ID = "NaviRosca.Nookwatch"


def set_current_process_id(app_id: str = APP_USER_MODEL_ID) -> bool:
    """Set the ID for this process. Must run before any window or tray icon exists."""
    if sys.platform != "win32":
        return False
    try:
        result = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(app_id))
    except (AttributeError, OSError):
        return False
    return result == 0


REGISTRY_KEY = r"Software\Classes\AppUserModelId" + "\\" + APP_USER_MODEL_ID
DISPLAY_NAME = "Nookwatch"


def register_display_name(icon_path: str = "", winreg_module=None) -> bool:
    """Tell Windows what to call our toasts, even when no Start Menu shortcut carries the ID (portable zip).

    Writes DisplayName (and IconUri when given) under HKCU\\Software\\Classes\\AppUserModelId\\<id>. Per-user,
    removed again by the uninstaller. Returns False if the registry can't be written.
    """
    if winreg_module is None:
        if sys.platform != "win32":
            return False
        import winreg as winreg_module
    try:
        with winreg_module.CreateKeyEx(
            winreg_module.HKEY_CURRENT_USER, REGISTRY_KEY, 0, winreg_module.KEY_SET_VALUE
        ) as key:
            winreg_module.SetValueEx(key, "DisplayName", 0, winreg_module.REG_SZ, DISPLAY_NAME)
            if icon_path:
                winreg_module.SetValueEx(key, "IconUri", 0, winreg_module.REG_SZ, icon_path)
    except OSError:
        return False
    return True
