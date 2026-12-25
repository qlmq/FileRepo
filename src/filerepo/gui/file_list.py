"""The fast file list shared by mix and dock.

Default painting calls data() in Python many times per cell, so we paint the visible rows ourselves.
QTreeView asks Python about every row whenever the contents are replaced, hence QTableView.
"""

import os
from collections.abc import Sequence

from PySide6.QtCore import QEvent, QItemSelectionModel, QModelIndex, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QDropEvent, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QHeaderView, QLineEdit, QMenu, QStyle, QStyledItemDelegate,
    QStyleOptionHeader, QTableView, QToolTip, QWidget,
)

from filerepo.core import fileops
from filerepo.core.entries import Entry
from filerepo.core.listing import Column, column_text
from filerepo.gui.app import decode, encode
from filerepo.gui.icons import IconProvider
from filerepo.gui.listing_view import ListingView, column_title
from filerepo.gui.mime import local_paths

_ICON = 16
_PAD = 3
_WIDTHS = {
    Column.NAME: 320,
    Column.SIZE: 75,
    Column.MTIME: 130,
    Column.FOLDER: 240,
    Column.EXT: 50,
}
_RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
_LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter


class _Delegate(QStyledItemDelegate):
    """Handles only the name editor. FileList.paintEvent does the painting."""

    def createEditor(self, parent, option, index) -> QWidget:
        editor = QLineEdit(parent)
        editor.setFrame(False)
        return editor

    def setEditorData(self, editor, index) -> None:
        entry = index.model().entry(index.row())
        editor.setText(entry.name)
        stem = entry.name if entry.is_dir else os.path.splitext(entry.name)[0]
        # Qt selects everything when editing starts, so select the part before the extension afterwards
        QTimer.singleShot(0, editor, lambda: editor.setSelection(0, len(stem)))

    def updateEditorGeometry(self, editor, option, index) -> None:
        editor.setGeometry(option.rect.adjusted(_ICON + 2 * _PAD - 2, 0, 0, 0))


class _Header(QHeaderView):
    """Continues to the right of the last column, where Qt would leave a blank area."""

    font_changed = Signal()

    def __init__(self, parent: QWidget) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setSectionsClickable(True)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self.font_changed.emit()

    def initStyleOptionForIndex(self, option: QStyleOptionHeader, section: int) -> None:
        super().initStyleOptionForIndex(option, section)
        # The style draws no divider after the last column
        Position = QStyleOptionHeader.SectionPosition
        if option.position == Position.End:
            option.position = Position.Middle
        elif option.position == Position.OnlyOneSection:
            option.position = Position.Beginning

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        option = QStyleOptionHeader()
        self.initStyleOption(option)
        option.position = QStyleOptionHeader.SectionPosition.End  # No divider at the edge
        option.rect = self.viewport().rect()
        option.rect.setLeft(self.length() - self.offset())
        if option.rect.isValid():
            painter = QPainter(self.viewport())
            self.style().drawControl(QStyle.ControlElement.CE_HeaderSection, option, painter, self)


class FileList(ListingView, QTableView):
    opened = Signal(list)  # Entries
    middle_clicked = Signal(object)  # Entry
    files_dropped = Signal(list, object, bool)  # (paths, Entry of the row dropped on or None, copy?)
    view_changed = Signal()  # The number of rows or the selection changed
    filter_failed = Signal(str)  # Error in the regular expression (empty if it is valid)

    def __init__(self, columns: Sequence[Column], icons: IconProvider, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._icons = icons
        self.header_actions: list[QAction] = []  # Shown below the columns in the menu of the header
        self._drop_row = -1
        self._drop_folder: str | None = None
        self.setHorizontalHeader(_Header(self))
        self._set_up(columns)
        self.rename_requested = self._model.rename_requested

        self.setItemDelegate(_Delegate(self))
        self.setShowGrid(False)
        self.setTabKeyNavigation(False)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)

        vertical = self.verticalHeader()
        vertical.hide()
        vertical.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        vertical.setMinimumSectionSize(1)

        header = self.header()
        header.setDefaultAlignment(_LEFT)
        header.setHighlightSections(False)
        header.setMinimumSectionSize(24)
        header.font_changed.connect(self._update_heights)
        self._update_heights()
        header.setSortIndicator(0, Qt.SortOrder.AscendingOrder)
        self.setSortingEnabled(True)  # The sorting itself is done in _refresh
        # Headers look at every row to decide on highlighting whenever the selection changes, so give them their own
        for h in (header, vertical):
            h.setSelectionModel(QItemSelectionModel(self._model, h))
        for i, column in enumerate(columns):
            header.resizeSection(i, _WIDTHS[column])
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(self._show_header_menu)
        header.sortIndicatorChanged.connect(lambda *_: self._refresh())

        icons.updated.connect(self.viewport().update)

    def header(self) -> QHeaderView:
        return self.horizontalHeader()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._update_heights()

    def _update_heights(self) -> None:
        row, header = (max(w.fontMetrics().height(), _ICON) + 2 for w in (self, self.header()))
        self.verticalHeader().setDefaultSectionSize(row)
        self.header().setFixedHeight(max(row, header))  # As high as a row, unless its font is larger

    def sorting(self) -> tuple[Column, bool]:
        header = self.header()
        column = self._model.columns[header.sortIndicatorSection()]
        return column, header.sortIndicatorOrder() == Qt.SortOrder.DescendingOrder

    # --- Column state ---

    def save_columns(self) -> str:
        return encode(self.header().saveState())

    def restore_columns(self, state: str) -> None:
        self.header().restoreState(decode(state))
        self._refresh()

    def set_column_visible(self, column: Column, visible: bool) -> None:
        self.header().setSectionHidden(self._model.columns.index(column), not visible)

    def copy_widths(self, other: FileList) -> None:
        """Use the column widths of a list with the same columns. Which of them are shown does not change."""
        for section in range(self._model.columnCount()):
            if not other.header().isSectionHidden(section):  # The width of a hidden column is unknown
                self.header().resizeSection(section, other.header().sectionSize(section))

    def _show_header_menu(self, pos) -> None:
        menu = QMenu(self)
        for section, column in enumerate(self._model.columns):
            act = menu.addAction(column_title(column))
            act.setCheckable(True)
            act.setChecked(not self.header().isSectionHidden(section))
            act.setEnabled(column is not Column.NAME)
            act.toggled.connect(lambda on, column=column: self.set_column_visible(column, on))
        menu.addSeparator()
        menu.addActions(self.header_actions)
        menu.exec(self.header().mapToGlobal(pos))
        menu.deleteLater()

    # --- Painting ---

    def paintEvent(self, event) -> None:
        painter = QPainter(self.viewport())
        painter.setFont(self.font())
        header = self.header()
        metrics = self.fontMetrics()
        palette = self.palette()
        focused = self.hasFocus()
        group = QPalette.ColorGroup.Active if focused else QPalette.ColorGroup.Inactive
        normal = palette.color(group, QPalette.ColorRole.Text)
        highlight = palette.color(group, QPalette.ColorRole.Highlight)
        highlighted = palette.color(group, QPalette.ColorRole.HighlightedText)
        accent = palette.color(QPalette.ColorRole.Accent)
        area = event.rect()

        columns = []
        for section, column in enumerate(self._model.columns):
            x, width = header.sectionViewportPosition(section), header.sectionSize(section)
            if x <= area.right() and x + width >= area.left():
                columns.append((column, x + _PAD, width - 2 * _PAD))

        height = self.verticalHeader().defaultSectionSize()
        left, right = -header.offset(), header.length() - header.offset()
        row = self.rowAt(max(area.top(), 0))
        y = self.rowViewportPosition(row) if row >= 0 else 0
        current = self.currentIndex().row() if focused else -1
        selection = self.selectionModel()
        while 0 <= row < len(self._model.rows) and y <= area.bottom():
            entry = self._model.entry(row)
            full = QRect(left, y, right - left, height)
            if selection.isSelected(self._model.index(row, 0)):
                painter.fillRect(full, highlight)
                painter.setPen(highlighted)
            else:
                painter.setPen(normal)
            for column, x, width in columns:
                if column is Column.NAME:
                    icon = QRect(x, y + (height - _ICON) // 2, _ICON, _ICON)
                    painter.drawPixmap(icon, self._icons.get(entry))
                    x += _ICON + _PAD
                    width -= _ICON + _PAD
                if width > 0:
                    text = metrics.elidedText(column_text(entry, column), Qt.TextElideMode.ElideRight, width)
                    align = _RIGHT if column is Column.SIZE else _LEFT
                    painter.drawText(QRect(x, y, width, height), align, text)
            if row == current or row == self._drop_row:
                painter.setPen(normal if row == self._drop_row else accent)
                painter.drawRect(full.adjusted(0, 0, -1, -1))
            row += 1
            y += height

        self._paint_frame(painter)

    def currentChanged(self, current, previous) -> None:
        super().currentChanged(current, previous)
        self.viewport().update()  # By default only a single cell is repainted

    # --- Input ---

    def viewportEvent(self, event) -> bool:
        if event.type() != QEvent.Type.ToolTip:
            return super().viewportEvent(event)
        index = self.indexAt(event.pos())
        if index.isValid() and self._is_name_cut_off(index):
            name = self._model.entry(index.row()).name
            QToolTip.showText(event.globalPos(), name, self.viewport(), self.visualRect(index))
        else:
            QToolTip.hideText()
        return True

    def _is_name_cut_off(self, index: QModelIndex) -> bool:
        """Whether index is a name that paintEvent has to shorten."""
        if self._model.columns[index.column()] is not Column.NAME:
            return False
        width = self.header().sectionSize(index.column()) - 2 * _PAD - _ICON - _PAD
        name = self._model.entry(index.row()).name
        return self.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, width) != name

    def moveCursor(self, action, modifiers) -> QModelIndex:
        # Behave like a list, not a table: Home and End go to the first and last row, Left and Right do nothing
        Cursor = QAbstractItemView.CursorAction
        match action:
            case Cursor.MoveHome:
                return self._model.index(0, 0)
            case Cursor.MoveEnd:
                return self._model.index(len(self._model.rows) - 1, 0)
            case Cursor.MoveLeft | Cursor.MoveRight:
                return self.currentIndex()
        return super().moveCursor(action, modifiers)

    def _is_on_file(self, index: QModelIndex, pos: QPoint) -> bool:
        if self._model.columns[index.column()] is not Column.NAME:
            return False
        name = column_text(self._model.entry(index.row()), Column.NAME)
        x = pos.x() - self.header().sectionViewportPosition(index.column())
        return x <= _PAD + _ICON + _PAD + self.fontMetrics().horizontalAdvance(name)

    def _drag_picture(self, entry: Entry) -> QPixmap:
        return self._icons.get(entry)

    def _rows_in(self, frame: QRect) -> list[tuple[int, int]]:
        height = self.verticalHeader().defaultSectionSize()
        first = max(frame.top() // height, 0)
        last = min(frame.bottom() // height, len(self._model.rows) - 1)
        return [(first, last)] if first <= last and frame.left() < self.header().length() else []

    def is_editing(self) -> bool:
        return self.state() == self.State.EditingState

    def edit_name(self) -> None:
        index = self.currentIndex()
        if index.isValid():
            self.edit(index.siblingAtColumn(0))

    # --- Drag and drop ---

    def enable_file_operations(self) -> None:
        """Enable editing names and dragging and dropping files."""
        self._model.editable = True
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(False)  # paintEvent draws a frame around the target
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)

    def set_drop_folder(self, folder: str) -> None:
        """Where files dropped outside any row go."""
        self._drop_folder = folder

    def _drop_target(self, event: QDropEvent) -> tuple[bool, int, bool]:
        """(can drop?, target row or -1, copy?)"""
        files = local_paths(event.mimeData())
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        copy = ctrl or not event.possibleActions() & Qt.DropAction.MoveAction
        if not files or self._drop_folder is None:
            return False, -1, copy
        index = self.indexAt(event.position().toPoint())
        if index.isValid():
            entry = self._model.entry(index.row())
            if entry.is_dir:
                return fileops.can_transfer(files, entry.path, copy), index.row(), copy
            if fileops.is_launchable(entry.ext) and entry.path not in files:
                return True, index.row(), True
        return fileops.can_transfer(files, self._drop_folder, copy), -1, copy

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        super().dragMoveEvent(event)  # Scrolls near the edges
        ok, row, copy = self._drop_target(event)
        self._set_drop_row(row if ok else -1)
        if ok:
            event.setDropAction(Qt.DropAction.CopyAction if copy else Qt.DropAction.MoveAction)
            event.accept()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        super().dragLeaveEvent(event)
        self._set_drop_row(-1)

    def dropEvent(self, event) -> None:
        ok, row, copy = self._drop_target(event)
        self._set_drop_row(-1)
        self.stopAutoScroll()
        self.setState(self.State.NoState)
        if not ok:
            event.ignore()
            return
        # We do the moving too, so always tell the source that the files were copied.
        # If told that they were moved, the source app might delete the files
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        files = local_paths(event.mimeData())
        entry = self._model.entry(row) if row >= 0 else None
        # Finish the drop first, so that dialogs do not keep the source app waiting
        QTimer.singleShot(0, self, lambda: self.files_dropped.emit(files, entry, copy))

    def _set_drop_row(self, row: int) -> None:
        if row != self._drop_row:
            self._drop_row = row
            self.viewport().update()
