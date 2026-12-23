"""Launching files, and copying, moving, deleting and renaming them.

Copy, move and delete are left to the Windows IFileOperation, which shows the same progress
and conflict dialogs as Explorer. It blocks until done, so call it from a worker thread.
"""

import os
import subprocess
from collections.abc import Sequence

import pythoncom
import pywintypes
from win32com.shell import shell

from filerepo.core import paths

_LAUNCHABLE = {"exe", "com", "bat", "cmd", "lnk"}
_INVALID_CHARS = set('\\/:*?"<>|')

_FOF_RENAMEONCOLLISION = 0x0008
_FOF_NOCONFIRMATION = 0x0010
_FOF_ALLOWUNDO = 0x0040
_FOF_NOCONFIRMMKDIR = 0x0200
_FOF_WANTNUKEWARNING = 0x4000
_FOFX_RECYCLEONDELETE = 0x00080000
_E_USER_CANCELLED = 0x80270000


class InvalidName(ValueError):
    """The new name is empty or contains characters Windows does not allow."""


def is_launchable(ext: str) -> bool:
    """Whether files can be dropped on this kind of file to launch it."""
    return ext in _LAUNCHABLE


def open_path(path: str) -> None:
    os.startfile(path, cwd=os.path.dirname(path))


def reveal(path: str) -> None:
    """Show the file selected in Explorer."""
    # Passed as a list, a path containing "," would not be quoted and would be misread
    subprocess.Popen(f'explorer.exe /select,"{path}"')


def build_arguments(files: Sequence[str]) -> str:
    # Always quote, so that "&" and the like in a name are not run as commands by a .bat
    return " ".join(f'"{f}\\"' if f.endswith("\\") else f'"{f}"' for f in files)


def launch_with(program: str, files: Sequence[str]) -> None:
    """Launch program with files as its arguments."""
    os.startfile(program, "open", build_arguments(files), os.path.dirname(program))


def rename(path: str, new_name: str) -> str:
    """Rename and return the new path."""
    if not new_name.strip(" .") or _INVALID_CHARS & set(new_name):
        raise InvalidName(new_name)
    target = paths.join(os.path.dirname(path), new_name)
    os.rename(path, target)  # Raises FileExistsError if the name is taken
    return target


def can_transfer(sources: Sequence[str], dest: str, copy: bool) -> bool:
    """Whether a copy or move to dest makes sense (not into itself, not a move to the same place)."""
    if not sources or any(paths.is_under(dest, s) for s in sources):
        return False
    return copy or not all(paths.same(os.path.dirname(s), dest) for s in sources)


def transfer(sources: Sequence[str], dest: str, copy: bool, hwnd: int = 0) -> bool:
    """Copy or move. Returns False if the user cancelled."""
    if not can_transfer(sources, dest, copy):
        raise ValueError("Cannot copy or move to this location.")
    if not copy:
        sources = [s for s in sources if not paths.same(os.path.dirname(s), dest)]
    flags = _FOF_ALLOWUNDO | _FOF_NOCONFIRMMKDIR
    if copy and all(paths.same(os.path.dirname(s), dest) for s in sources):
        flags |= _FOF_RENAMEONCOLLISION  # A copy into the same folder gets a " - Copy" suffix

    def queue(op) -> None:
        folder = _shell_item(dest)
        add = op.CopyItem if copy else op.MoveItem
        for source in sources:
            add(_shell_item(source), folder, None, None)

    return _perform(queue, flags, hwnd)


def recycle(targets: Sequence[str], hwnd: int = 0) -> bool:
    """Move to the recycle bin. On drives without one, Windows asks before deleting for good."""
    flags = _FOF_ALLOWUNDO | _FOFX_RECYCLEONDELETE | _FOF_WANTNUKEWARNING
    return _perform(lambda op: _queue_delete(op, targets), flags, hwnd)


def delete_permanently(targets: Sequence[str], hwnd: int = 0) -> bool:
    """Delete without the recycle bin. The caller must have asked for confirmation."""
    return _perform(lambda op: _queue_delete(op, targets), _FOF_NOCONFIRMATION, hwnd)


def _queue_delete(op, targets: Sequence[str]) -> None:
    for target in targets:
        op.DeleteItem(_shell_item(target), None)


def _shell_item(path: str):
    return shell.SHCreateItemFromParsingName(path, None, shell.IID_IShellItem)


def _perform(queue, flags: int, hwnd: int) -> bool:
    pythoncom.CoInitialize()
    try:
        op = pythoncom.CoCreateInstance(
            shell.CLSID_FileOperation, None, pythoncom.CLSCTX_ALL, shell.IID_IFileOperation
        )
        op.SetOperationFlags(flags)
        if hwnd:
            op.SetOwnerWindow(hwnd)
        queue(op)
        op.PerformOperations()
        return not op.GetAnyOperationsAborted()
    except pywintypes.com_error as e:
        if e.hresult & 0xFFFFFFFF == _E_USER_CANCELLED:
            return False
        raise OSError(e.strerror or str(e)) from e
    finally:
        op = None  # Release before COM is shut down
        pythoncom.CoUninitialize()
