"""The settings page about the thumbnails."""

import os

from PySide6.QtWidgets import QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget

from filerepo.core import media, settings
from filerepo.core.listing import format_size
from filerepo.gui import tasks
from filerepo.gui.app import hint, show_error
from filerepo.gui.i18n import tr
from filerepo.gui.thumbnails import DEFAULT_LIMIT, DEFAULT_SIZE, ThumbnailProvider

_SIZES = (128, 256, 384, 512)
_LIMITS = (256, 512, 1024, 2048, 5120, 10240)  # MB


class ThumbnailsPage(QWidget):
    def __init__(self, thumbnails: ThumbnailProvider) -> None:
        super().__init__()
        self.setWindowTitle(tr("Thumbnails"))
        self._thumbnails = thumbnails
        self._size = QComboBox()
        for size in _SIZES:
            self._size.addItem(f"{size} px", size)
        self._size.setCurrentIndex(self._size.findData(settings.get("thumbnail_size", DEFAULT_SIZE)))
        self._size.activated.connect(self._set_size)
        self._limit = QComboBox()
        for limit in _LIMITS:
            self._limit.addItem(f"{limit} MB" if limit < 1024 else f"{limit // 1024} GB", limit * 1024 ** 2)
        self._limit.addItem(tr("Unlimited"), 0)
        self._limit.setCurrentIndex(self._limit.findData(settings.get("thumbnail_limit", DEFAULT_LIMIT)))
        self._limit.activated.connect(self._set_limit)

        self._program = QLineEdit(settings.get("ffmpeg", ""), placeholderText=tr("Search in PATH"))
        self._program.editingFinished.connect(self._set_program)
        browse = QPushButton(tr("Browse..."))
        browse.clicked.connect(self._browse)
        program = QHBoxLayout()
        program.setSpacing(6)
        program.addWidget(self._program)
        program.addWidget(browse)
        self._found = hint()
        self._usage = QLabel()
        clear = QPushButton(tr("Delete All Thumbnails"))
        clear.clicked.connect(self._clear)
        usage = QHBoxLayout()
        usage.setSpacing(6)
        usage.addWidget(self._usage)
        usage.addWidget(clear)
        usage.addStretch()

        layout = QFormLayout(self)
        layout.setVerticalSpacing(10)
        layout.addRow(tr("Size"), self._size)
        layout.addRow("", hint(tr("The longest side. Larger ones stay sharp when enlarged, but take more space.")))
        layout.addRow(tr("Maximum space"), self._limit)
        layout.addRow("", hint(tr("Those not used for the longest time are deleted first.")))
        layout.addRow("FFmpeg", program)
        layout.addRow("", self._found)
        layout.addRow(tr("In use"), usage)
        self._show_program()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._show_usage()

    def _show_usage(self) -> None:
        def done(usage: tuple[int, int]) -> None:
            count, size = usage
            self._usage.setText(f"{format_size(size)} ({tr('Items: {count}').format(count=f'{count:,}')})")

        tasks.start(self, self._thumbnails.store.usage, done, lambda _: None)

    def _set_size(self) -> None:
        settings.put("thumbnail_size", self._size.currentData())
        self._thumbnails.set_size(self._size.currentData())

    def _set_limit(self) -> None:
        limit, store = self._limit.currentData(), self._thumbnails.store
        settings.put("thumbnail_limit", limit)
        tasks.start(self, lambda: store.set_limit(limit), lambda _: self._show_usage(), lambda _: None)

    def _clear(self) -> None:
        tasks.start(
            self, self._thumbnails.clear, lambda _: self._show_usage(),
            lambda e: show_error(self, tr("The thumbnails could not be cleaned up."), str(e)),
        )

    def _browse(self) -> None:
        path = QFileDialog.getOpenFileName(self, "FFmpeg", self._program.text(), "ffmpeg.exe (*.exe)")[0]
        if path:
            self._program.setText(os.path.normpath(path))
            self._set_program()

    def _set_program(self) -> None:
        path = self._program.text().strip().strip('"')
        if path != settings.get("ffmpeg", ""):
            settings.put("ffmpeg", path)
            self._thumbnails.retry()
        self._show_program()

    def _show_program(self) -> None:
        found = media.find_ffmpeg()
        self._found.setText(
            tr("Found: {path}").format(path=found) if found
            else tr("Not found. Without it, videos and some image formats have no thumbnails.")
        )
