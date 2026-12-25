"""Tells a pane about changes in its folder.

QFileSystemWatcher reports files that are added, removed or renamed, but not files that grow.
"""

from PySide6.QtCore import QElapsedTimer, QObject, QTimer, Signal

from filerepo.core.watcher import FolderWatcher

_SETTLE_MS = 200  # After a change, to report a burst of changes at once
_INTERVAL_MS = 1000  # Between reports while changes keep coming, as from a file being written


class FolderWatch(QObject):
    changed = Signal()
    lost = Signal()  # Watching cannot go on, for example because the folder is gone
    _reported = Signal(object, bool)  # From the thread of the watcher: (its token, whether it is lost)

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self._folder = ""
        self._token: object = None  # Tells reports that are out of date
        self._last_change = QElapsedTimer()  # Since it was reported
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self._report_change)
        self._watchers = watchers = []  # One at most
        self._reported.connect(self._report)
        self.destroyed.connect(lambda: _stop(watchers))

    def folder(self) -> str:
        """The folder being watched, or an empty string."""
        return self._folder

    def start(self, folder: str) -> bool:
        """Watch this folder instead, without its subfolders. Returns False if it cannot be watched."""
        self.stop()
        token = object()
        try:
            watcher = FolderWatcher(
                folder, lambda _: self._reported.emit(token, False), lambda: self._reported.emit(token, True),
                subfolders=False,
            )
        except OSError:
            return False
        self._folder, self._token = folder, token
        self._watchers.append(watcher)
        return True

    def stop(self) -> None:
        """The folder is free to be moved once this returns."""
        self._folder, self._token = "", None
        self._timer.stop()
        _stop(self._watchers)

    def _report(self, token: object, lost: bool) -> None:
        if token is not self._token:
            return
        if lost:
            self.stop()
            self.lost.emit()
        elif not self._timer.isActive():  # Starting it again would put off the report while changes keep coming
            since = self._last_change.elapsed() if self._last_change.isValid() else _INTERVAL_MS
            self._timer.start(max(_INTERVAL_MS - since, _SETTLE_MS))

    def _report_change(self) -> None:
        self._last_change.start()
        self.changed.emit()


def _stop(watchers: list[FolderWatcher]) -> None:
    while watchers:
        watchers.pop().stop(wait=True)
