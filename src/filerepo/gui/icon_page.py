"""The settings page for the icon of a window."""

import os
from collections.abc import Callable

from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from filerepo.gui.app import attempt, hint
from filerepo.gui.i18n import tr

_FILTER = "*.ico *.png *.svg *.jpg *.jpeg *.bmp *.gif *.webp"


class IconPage(QWidget):
    def __init__(self, window: QWidget, is_custom: bool, choose: Callable[[str | None], None]) -> None:
        """choose: gets the path of an image, or None for the default. Raises an error if it cannot be used."""
        super().__init__()
        self.setWindowTitle(tr("Icon"))
        self._shown = window
        self._choose = choose
        self._large, self._small = QLabel(), QLabel()
        browse = QPushButton(tr("Choose Image..."))
        browse.clicked.connect(self._browse)
        self._reset = QPushButton(tr("Reset to Default"))
        self._reset.clicked.connect(lambda: self.set(None))

        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(self._large)
        row.addWidget(self._small)
        row.addSpacing(4)
        row.addWidget(browse)
        row.addWidget(self._reset)
        row.addStretch()
        layout = QVBoxLayout(self)
        layout.addWidget(hint(tr("Only for this window. It gets a button of its own in the taskbar.")))
        layout.addSpacing(4)
        layout.addLayout(row)
        layout.addStretch()
        self._refresh(is_custom)

    def set(self, path: str | None) -> None:
        if attempt(self, self._choose, path):
            self._refresh(path is not None)

    def _browse(self) -> None:
        if path := QFileDialog.getOpenFileName(self, tr("Choose Image"), "", f"{tr('Images')} ({_FILTER})")[0]:
            self.set(os.path.normpath(path))

    def _refresh(self, is_custom: bool) -> None:
        for label, size in ((self._large, 48), (self._small, 16)):
            label.setPixmap(self._shown.windowIcon().pixmap(size, size))
        self._reset.setEnabled(is_custom)
