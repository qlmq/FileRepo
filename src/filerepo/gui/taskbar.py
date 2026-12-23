"""Gives each kind of window, and each window with an icon of its own, its own button in the taskbar.

Windows groups windows by their app ID. Shortcuts carry the same ID (see tools/make_shortcuts.py),
so that windows join the button of a pinned shortcut.
"""

from pathlib import Path

import pythoncom
from PySide6.QtGui import QGuiApplication, QIcon
from win32com.propsys import propsys, pscon


def app_icon(kind: str) -> QIcon:
    """kind: "tray" (the app itself), "mix", "dock" or "grid"."""
    return QIcon(str(Path(__file__).parent / "app_icons" / f"{kind}.ico"))


def app_id(kind: str, instance_id: str = "") -> str:
    """instance_id: for a window with an icon of its own, as the windows on one button share its icon."""
    return f"FileRepo.{kind.capitalize()}" + (f".{instance_id}" if instance_id else "")


def set_window_id(hwnd: int, window_id: str | None) -> None:
    """None removes the ID, which Windows requires before a window is destroyed."""
    if QGuiApplication.platformName() != "windows":
        return
    store = propsys.SHGetPropertyStoreForWindow(hwnd, propsys.IID_IPropertyStore)
    value = (
        propsys.PROPVARIANTType(window_id, pythoncom.VT_LPWSTR) if window_id else propsys.PROPVARIANTType(None)
    )
    store.SetValue(pscon.PKEY_AppUserModel_ID, value)
