"""Runs file operations on another thread and reports which folders they affected."""

import os
from collections.abc import Callable, Sequence

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from filerepo.core import fileops
from filerepo.gui import tasks
from filerepo.gui.app import attempt, show_error
from filerepo.gui.i18n import tr
from filerepo.gui.listing_view import file_mime, local_paths

# The clipboard format that tells Explorer "cut" from "copy"
_DROP_EFFECT = 'application/x-qt-windows-mime;value="Preferred DropEffect"'
_EFFECT_COPY = (5).to_bytes(4, "little")  # COPY | LINK
_EFFECT_MOVE = (2).to_bytes(4, "little")


def set_clipboard(files: Sequence[str], cut: bool) -> None:
    mime = file_mime(files)
    mime.setData(_DROP_EFFECT, _EFFECT_MOVE if cut else _EFFECT_COPY)
    QApplication.clipboard().setMimeData(mime)


class FileOperations(QObject):
    """One object for the whole process, shared by all windows."""

    starting = Signal(list)  # Paths about to move or disappear: stop watching anything in them
    folders_changed = Signal(list)
    renamed = Signal(str, str)  # (new path, old name)

    def __init__(self, parent: QObject) -> None:
        super().__init__(parent)
        self._running: list[QWidget] = []  # The window owning the dialogs of each operation

    def is_busy(self, window: QWidget | None = None) -> bool:
        return window in self._running if window else bool(self._running)

    def transfer(self, window: QWidget, files: Sequence[str], dest: str, copy: bool) -> None:
        self._start(window, lambda hwnd: fileops.transfer(files, dest, copy, hwnd), files, dest)

    def paste(self, window: QWidget, dest: str) -> None:
        mime = QApplication.clipboard().mimeData()
        files = local_paths(mime)
        if not files:
            return
        cut = mime.data(_DROP_EFFECT).data()[:1] == _EFFECT_MOVE[:1]
        if not fileops.can_transfer(files, dest, copy=not cut):
            show_error(window, tr("The files cannot be pasted here."))
            return
        self.transfer(window, files, dest, copy=not cut)
        if cut:
            QApplication.clipboard().clear()

    def rename(self, window: QWidget, path: str, name: str) -> bool:
        self.starting.emit([path])
        folder, old_name = os.path.split(path)
        renamed = attempt(window, fileops.rename, path, name)
        if renamed:
            self.renamed.emit(os.path.join(folder, name), old_name)
        self.folders_changed.emit([folder])
        return renamed

    def recycle(self, window: QWidget, files: Sequence[str]) -> None:
        self._start(window, lambda hwnd: fileops.recycle(files, hwnd), files)

    def delete_permanently(self, window: QWidget, files: Sequence[str]) -> None:
        names = [os.path.basename(f) for f in files[:10]]
        if len(files) > 10:
            names.append(tr("... and {count} more").format(count=len(files) - 10))
        question = tr("Permanently delete these items ({count})? This cannot be undone.")
        answer = QMessageBox.warning(
            window,
            tr("Delete Permanently"),
            question.format(count=len(files)) + "\n\n" + "\n".join(names),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._start(window, lambda hwnd: fileops.delete_permanently(files, hwnd), files)

    def _start(
        self, window: QWidget, func: Callable[[int], bool], files: Sequence[str], *folders: str
    ) -> None:
        hwnd = int(window.winId())
        affected = list({os.path.dirname(f) for f in files} | set(folders))
        self._running.append(window)
        self.starting.emit(list(files))

        def done(_completed: bool) -> None:
            self._running.remove(window)
            self.folders_changed.emit(affected)  # Even if cancelled, some files may be done

        def failed(error: Exception) -> None:
            done(False)
            show_error(window, tr("The file operation failed."), str(error))

        tasks.start(self, lambda: func(hwnd), done, failed)
