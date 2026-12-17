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
