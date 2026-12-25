"""Watches a folder with ReadDirectoryChangesW."""

import threading
from collections.abc import Callable

import pywintypes
import win32con
import win32event
import win32file

_FILE_LIST_DIRECTORY = 0x0001
_BUFFER_SIZE = 64 * 1024  # The most that network drives allow
_FILTER = (
    win32con.FILE_NOTIFY_CHANGE_FILE_NAME
    | win32con.FILE_NOTIFY_CHANGE_DIR_NAME
    | win32con.FILE_NOTIFY_CHANGE_ATTRIBUTES
    | win32con.FILE_NOTIFY_CHANGE_SIZE
    | win32con.FILE_NOTIFY_CHANGE_LAST_WRITE
)
ACTION_ADDED = 1
ACTION_RENAMED_NEW_NAME = 5
_STOP_TIMEOUT = 2  # Seconds. A network drive may not respond


class FolderWatcher:
    """Watches from the moment it is created. Callbacks are called on the watcher's thread.

    Raises OSError if the folder cannot be watched. Not all file systems can do it.
    on_changes gets a list of (action, path relative to root), or None if there were too many
    changes and the details were lost: the caller must then reread everything.
    on_lost is called when watching cannot go on, e.g. because the drive was removed.
    """

    def __init__(
        self,
        root: str,
        on_changes: Callable[[list[tuple[int, str]] | None], None],
        on_lost: Callable[[], None],
        subfolders: bool = True,
    ) -> None:
        self._on_changes = on_changes
        self._on_lost = on_lost
        self._subfolders = subfolders
        self._stop = win32event.CreateEvent(None, True, False, None)
        try:
            self._handle = win32file.CreateFile(
                root,
                _FILE_LIST_DIRECTORY,
                win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE | win32con.FILE_SHARE_DELETE,
                None,
                win32con.OPEN_EXISTING,
                win32con.FILE_FLAG_BACKUP_SEMANTICS | win32con.FILE_FLAG_OVERLAPPED,
                None,
            )
        except pywintypes.error as e:
            raise OSError(e.winerror, e.strerror) from e
        self._error: pywintypes.error | None = None  # Why it could not even begin
        started = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(started,), daemon=True)
        self._thread.start()
        started.wait()  # No change after this point is missed
        if self._error:
            raise OSError(self._error.winerror, self._error.strerror) from self._error

    def stop(self, wait: bool = False) -> None:
        """wait: return when the folder is released, as Windows does not let its parent move before."""
        win32event.SetEvent(self._stop)
        if wait:
            self._thread.join(_STOP_TIMEOUT)

    def _run(self, started: threading.Event) -> None:
        buffer = win32file.AllocateReadBuffer(_BUFFER_SIZE)
        overlapped = pywintypes.OVERLAPPED()
        overlapped.hEvent = win32event.CreateEvent(None, True, False, None)
        lost = False
        try:
            while True:
                win32event.ResetEvent(overlapped.hEvent)
                win32file.ReadDirectoryChangesW(self._handle, buffer, self._subfolders, _FILTER, overlapped)
                started.set()
                events = (self._stop, overlapped.hEvent)
                if win32event.WaitForMultipleObjects(events, False, win32event.INFINITE) == win32event.WAIT_OBJECT_0:
                    win32file.CancelIo(self._handle)
                    try:  # The buffer must not be freed until the cancellation is complete
                        win32file.GetOverlappedResult(self._handle, overlapped, True)
                    except pywintypes.error:
                        pass
                    break
                size = win32file.GetOverlappedResult(self._handle, overlapped, True)
                self._on_changes(win32file.FILE_NOTIFY_INFORMATION(buffer, size) if size else None)
        except pywintypes.error as e:
            if started.is_set():
                lost = True
            else:
                self._error = e
        finally:
            started.set()
            self._handle.Close()
        if lost:
            self._on_lost()
