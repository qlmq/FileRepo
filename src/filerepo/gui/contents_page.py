"""The settings page that chooses which files a window shows."""

import os
import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QPushButton,
    QVBoxLayout, QWidget,
)

from filerepo.core import paths
from filerepo.core.repository import Repository
from filerepo.gui.app import literal
from filerepo.gui.i18n import tr
from filerepo.gui.listing_view import local_paths


class _FolderList(QListWidget):
    """Dragging changes the order. Also takes folders from other apps and windows, leaving out files among them."""

    dropped = Signal(list)
    reordered = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._dragged: list[str] = []  # The folders being dragged over the list
        self.setSelectionMode(self.SelectionMode.ExtendedSelection)
        self.setDragDropMode(self.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)

    def folders(self) -> list[str]:
        return [self.item(i).text() for i in range(self.count())]

    def append(self, folder: str) -> None:
        item = QListWidgetItem(folder, self)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDropEnabled)  # Others are dropped between, not on it

    def supportedDropActions(self) -> Qt.DropAction:
        return Qt.DropAction.MoveAction | Qt.DropAction.CopyAction  # dropEvent needs both

    def dragEnterEvent(self, event) -> None:
        if self._is_own(event):
            super().dragEnterEvent(event)
            return
        self._dragged = [p for p in local_paths(event.mimeData()) if os.path.isdir(p)]
        self._answer(event)

    def dragMoveEvent(self, event) -> None:
        if self._is_own(event):
            super().dragMoveEvent(event)  # Shows where the folders will go
        else:
            self._answer(event)

    def dropEvent(self, event) -> None:
        if self._is_own(event):
            index = self.indexAt(event.position().toPoint())
            below = self.dropIndicatorPosition() == self.DropIndicatorPosition.BelowItem
            self._move_selected(index.row() + below if index.isValid() else self.count())
            event.setDropAction(Qt.DropAction.CopyAction)  # After a "move", Qt would remove the selected rows
            event.accept()
            self.stopAutoScroll()
            self.setState(self.State.NoState)
            self.viewport().update()
            return
        self._answer(event)
        if self._dragged:
            self.dropped.emit(self._dragged)

    def _is_own(self, event) -> bool:
        return event.source() is self

    def _move_selected(self, target: int) -> None:
        """Move the selected folders before the one in the row target, keeping their order."""
        before = self.folders()
        rows = sorted(self.row(item) for item in self.selectedItems())
        target -= sum(row < target for row in rows)
        items = [self.takeItem(row) for row in reversed(rows)]
        for item in items:  # The last one first
            self.insertItem(target, item)
        for item in items:
            item.setSelected(True)
        if self.folders() != before:
            self.reordered.emit()

    def _answer(self, event) -> None:
        if self._dragged:
            event.setDropAction(Qt.DropAction.CopyAction)  # The folders stay where they are
            event.accept()
        else:
            event.ignore()


class ContentsPage(QWidget):
    folders_changed = Signal(list)
    exts_changed = Signal(list)

    def __init__(self, folders: list[str], exts: list[str], repository: Repository, media: bool) -> None:
        """media: without extensions, the window shows images and videos instead of all files."""
        super().__init__()
        self.setWindowTitle(tr("Contents"))
        self._repository = repository
        self._exts = list(exts)
        self._list = _FolderList()
        for folder in folders:
            self._list.append(folder)
        self._list.reordered.connect(lambda: self.folders_changed.emit(self.folders()))
        self._list.dropped.connect(lambda dropped: self.add(*dropped))

        add = QPushButton(tr("Add..."))
        add.clicked.connect(self._browse)
        self._add_indexed = QPushButton(tr("Add Indexed Folder"))
        self._add_indexed.setMenu(QMenu(self))
        self._add_indexed.menu().aboutToShow.connect(self._fill_menu)
        self._add_indexed.setEnabled(bool(repository.roots()))
        self._remove_button = QPushButton(tr("Remove"))
        self._remove_button.setEnabled(False)
        self._remove_button.clicked.connect(self._remove)
        self._list.itemSelectionChanged.connect(
            lambda: self._remove_button.setEnabled(bool(self._list.selectedItems()))
        )
        self._exts_edit = QLineEdit(" ".join(exts))
        self._exts_edit.setPlaceholderText(tr("All images and videos") if media else tr("All files"))
        self._exts_edit.editingFinished.connect(self._update_exts)

        row = QHBoxLayout()
        row.addWidget(add)
        row.addWidget(self._add_indexed)
        row.addWidget(self._remove_button)
        row.addStretch()
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("Show the files in these folders and their subfolders:")))
        layout.addWidget(self._list)
        layout.addLayout(row)
        layout.addSpacing(8)
        layout.addWidget(QLabel(tr("Only show these extensions, e.g. mp4 mkv avi:")))
        layout.addWidget(self._exts_edit)

    def folders(self) -> list[str]:
        return self._list.folders()

    def add(self, *folders: str) -> None:
        before = self._list.count()
        for folder in folders:
            if not any(paths.same(folder, f) for f in self.folders()):
                self._list.append(folder)
        if self._list.count() > before:
            self.folders_changed.emit(self.folders())

    def _browse(self) -> None:
        if folder := QFileDialog.getExistingDirectory(self, tr("Add Folder")):
            self.add(os.path.normpath(folder))

    def _fill_menu(self) -> None:
        menu = self._add_indexed.menu()
        menu.clear()
        for folder in self._repository.roots():
            menu.addAction(literal(folder), lambda folder=folder: self.add(folder))

    def _remove(self) -> None:
        for item in self._list.selectedItems():
            self._list.takeItem(self._list.row(item))
        self.folders_changed.emit(self.folders())

    def _update_exts(self) -> None:
        parts = (p.lstrip("*.") for p in re.split(r"[\s,;]+", self._exts_edit.text().lower()))
        exts = [p for p in parts if p]
        if exts != self._exts:
            self._exts = exts
            self.exts_changed.emit(exts)
