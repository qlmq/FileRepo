"""Creates shortcuts in the project folder. Usually started by make-shortcuts.bat.

Without arguments, creates "FileRepo", which starts the resident process.
With a kind, creates one that opens a new window, or the one with this name.
"""

import argparse
import re
import sys
from pathlib import Path

import pythoncom
from win32com.propsys import propsys, pscon
from win32com.shell import shell

from filerepo.core.instances import InstanceStore
from filerepo.gui.taskbar import app_id

PROJECT = Path(__file__).resolve().parents[1]
DESCRIPTIONS = {
    "mix": "Open a new Mix window",
    "dock": "Open a new Dock window",
    "grid": "Open a new Grid window",
    "tray": "Start FileRepo with the windows that were open last time",
}


def create(kind: str, name: str = "", folder: Path = PROJECT) -> Path:
    program = Path(sys.prefix) / "Scripts" / f"filerepo-{kind}.exe"
    if not program.exists():
        sys.exit(f"Not found: {program}\nQuit FileRepo if it is running, and run: uv sync")
    title = "FileRepo" if kind == "tray" else f"FileRepo {kind.capitalize()}"
    if name:
        title = re.sub(r'[\\/:*?"<>|]', "_", name) + f" - {title}"
    path = folder / f"{title}.lnk"

    # A window with an icon of its own also has its own button in the taskbar
    icon, window_id = PROJECT / f"src/filerepo/gui/app_icons/{kind}.ico", app_id(kind)
    store = InstanceStore()
    if name and (instance := store.find(kind, name)) and store.icon_path(instance).exists():
        icon, window_id = store.icon_path(instance), app_id(kind, instance.id)

    link = pythoncom.CoCreateInstance(
        shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink
    )
    link.SetPath(str(program))
    link.SetArguments(f'"{name}"' if name else "")
    link.SetWorkingDirectory(str(PROJECT))
    link.SetIconLocation(str(icon), 0)
    link.SetDescription(f'Open the window "{name}"' if name else DESCRIPTIONS[kind])
    if kind != "tray":  # Opens no window of its own
        properties = link.QueryInterface(propsys.IID_IPropertyStore)
        properties.SetValue(pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(window_id, pythoncom.VT_LPWSTR))
        properties.Commit()
    link.QueryInterface(pythoncom.IID_IPersistFile).Save(str(path), True)
    return path


def main() -> None:
    parser = argparse.ArgumentParser(prog="make-shortcuts", description="Creates a shortcut in the project folder.")
    parser.add_argument("kind", nargs="?", choices=("mix", "dock", "grid"), help="kind of window")
    parser.add_argument("name", nargs="*", help="name of the window to open")
    args = parser.parse_args()
    name = " ".join(args.name).strip()
    if '"' in name:
        parser.error('the name cannot contain "')
    print(f"Created {create(args.kind or 'tray', name)}")


if __name__ == "__main__":
    main()
