"""Files on the clipboard and in drag and drop."""

import os
from collections.abc import Sequence

from PySide6.QtCore import QMimeData, QUrl
from PySide6.QtWidgets import QApplication

# The clipboard format that tells Explorer "cut" from "copy"
_DROP_EFFECT = 'application/x-qt-windows-mime;value="Preferred DropEffect"'
_EFFECT_COPY = (5).to_bytes(4, "little")  # COPY | LINK
_EFFECT_MOVE = (2).to_bytes(4, "little")


def file_mime(files: Sequence[str]) -> QMimeData:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(f) for f in files])
    return mime


def local_paths(mime: QMimeData) -> list[str]:
    return [os.path.normpath(u.toLocalFile()) for u in mime.urls() if u.isLocalFile()]


def set_clipboard(files: Sequence[str], cut: bool) -> None:
    mime = file_mime(files)
    mime.setData(_DROP_EFFECT, _EFFECT_MOVE if cut else _EFFECT_COPY)
    QApplication.clipboard().setMimeData(mime)


def clipboard_files() -> tuple[list[str], bool]:
    """(files, whether they were cut)"""
    mime = QApplication.clipboard().mimeData()
    return local_paths(mime), mime.data(_DROP_EFFECT).data()[:1] == _EFFECT_MOVE[:1]
