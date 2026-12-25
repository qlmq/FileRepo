"""A tree of the folders that contain files. Selecting one narrows down the list."""

from collections.abc import Iterable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QContextMenuEvent, QIcon
from PySide6.QtWidgets import QMenu, QTreeWidget, QTreeWidgetItem, QWidget

from filerepo.core import paths
from filerepo.core.entries import Entry
from filerepo.gui import symbols
from filerepo.gui.app import copy_lines
from filerepo.gui.i18n import tr
from filerepo.gui.icons import IconProvider

_PATH = Qt.ItemDataRole.UserRole


class FolderTree(QTreeWidget):
    folder_changed = Signal()
    middle_clicked = Signal(str)

    def __init__(self, icons: IconProvider, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._icon = QIcon(icons.get(Entry("", "folder", True, 0, 0)))
        self.setHeaderHidden(True)
        self.setUniformRowHeights(True)
        self.setIndentation(14)
        self.currentItemChanged.connect(lambda *_: self.folder_changed.emit())

    def folder(self) -> str | None:
        """The selected folder, or None for "All"."""
        item = self.currentItem()
        return item.data(0, _PATH) if item else None

    def rebuild(self, roots: Iterable[str], folders: Iterable[str]) -> None:
        """Rebuild the tree down to folders (those with files), keeping the selection and expansion.

        Top folders that were not in the tree yet start expanded, showing their first level.
        If the selected folder is gone, "All" gets selected.
        """
        previous = self.folder()
        expanded = {path: item.isExpanded() for path, item in self._items().items()}

        self.blockSignals(True)
        self.clear()
        everything = QTreeWidgetItem(self, [tr("All")])
        items: dict[str, QTreeWidgetItem] = {}
        folders = list(folders)
        for root in roots:
            base = root.rstrip("\\")
            under = sorted((f for f in folders if paths.is_under(f, root)), key=str.lower)
            if not under:
                continue
            items[base.lower()] = self._add(self, root, root)
            for folder in under:
                parent, path = items[base.lower()], base
                for name in filter(None, folder[len(base):].split("\\")):
                    path += "\\" + name
                    item = items.get(path.lower())
                    if item is None:
                        item = items[path.lower()] = self._add(parent, name, path)
                    parent = item
        for path, item in items.items():
            item.setExpanded(expanded.get(path, item.parent() is None))
        current = items.get(previous.rstrip("\\").lower()) if previous else None
        self.setCurrentItem(current or everything)
        self.blockSignals(False)
        if previous and not current:
            self.folder_changed.emit()

    def _add(self, parent, text: str, path: str) -> QTreeWidgetItem:
        item = QTreeWidgetItem(parent, [text])
        item.setData(0, _PATH, path)
        item.setIcon(0, self._icon)
        return item

    def _items(self) -> dict[str, QTreeWidgetItem]:
        result = {}
        stack = [self.topLevelItem(i) for i in range(self.topLevelItemCount())]
        while stack:
            item = stack.pop()
            if path := item.data(0, _PATH):
                result[path.rstrip("\\").lower()] = item
            stack += [item.child(i) for i in range(item.childCount())]
        return result

    def mousePressEvent(self, event) -> None:
        super().mousePressEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and not self.itemAt(event.position().toPoint()):
            self.setCurrentItem(self.topLevelItem(0))  # Blank space stands for "All"

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        # Pressing the right button has already selected the folder under the mouse
        by_key = event.reason() == QContextMenuEvent.Reason.Keyboard
        item = self.currentItem() if by_key else self.itemAt(event.pos())
        if item and (path := item.data(0, _PATH)):
            menu = QMenu(self)
            menu.addAction(symbols.icon(symbols.COPY_PATH), tr("Copy Full Path"), lambda: copy_lines([path]))
            menu.exec(event.globalPos())
            menu.deleteLater()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.MiddleButton:
            item = self.itemAt(event.position().toPoint())
            if item and (path := item.data(0, _PATH)):
                self.middle_clicked.emit(path)
            return
        super().mouseReleaseEvent(event)
