"""What the views of files have in common: the contents, the selection and selecting with the mouse."""

import os
import re
from collections.abc import Sequence
from dataclasses import dataclass

import win32api
import win32con
from PySide6.QtCore import (
    QAbstractTableModel, QItemSelection, QItemSelectionModel, QMimeData, QModelIndex, QPoint,
    QPointF, QRect, Qt, QTimer, QUrl, Signal,
)
from PySide6.QtGui import QColor, QCursor, QDrag, QMouseEvent, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

from filerepo.core import fileops
from filerepo.core.entries import Entry
from filerepo.core.listing import Column, Listing, column_text, format_size
from filerepo.gui.app import copy_lines
from filerepo.gui.i18n import tr

_HOLD_MS = 150  # Files are not dragged earlier than this, as the mouse may slip during a click
_SELECT_DISTANCE = 5  # Pixels to move before selecting starts

_FLAGS = (
    Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
    | Qt.ItemFlag.ItemIsDragEnabled | Qt.ItemFlag.ItemNeverHasChildren
)
_EDITABLE_FLAGS = _FLAGS | Qt.ItemFlag.ItemIsEditable


def column_title(column: Column) -> str:
    match column:
        case Column.NAME:
            return tr("Name")
        case Column.SIZE:
            return tr("Size")
        case Column.MTIME:
            return tr("Modified")
        case Column.FOLDER:
            return tr("Folder")
        case Column.EXT:
            return tr("Extension")


class FileModel(QAbstractTableModel):
    rename_requested = Signal(object, str)  # (Entry, new name)

    def __init__(self, columns: Sequence[Column], parent: QWidget) -> None:
        super().__init__(parent)
        self.columns = columns
        self.listing = Listing([])
        self.rows: list[int] = []  # visible row -> index into listing.entries
        self.editable = False

    def entry(self, row: int) -> Entry:
        return self.listing.entries[self.rows[row]]

    def replace(self, listing: Listing, rows: list[int]) -> None:
        self.beginResetModel()
        self.listing = listing
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.columns)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole or role == Qt.ItemDataRole.EditRole:
            return column_text(self.entry(index.row()), self.columns[index.column()])
        return None

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole) -> bool:
        entry = self.entry(index.row())
        if value == entry.name:
            return False
        self.rename_requested.emit(entry, value)
        return True

    def flags(self, index):
        # Called for every cell on "select all", so only return precomputed values
        return _EDITABLE_FLAGS if self.editable and index.column() == 0 else _FLAGS

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return column_title(self.columns[section])
        return None


@dataclass
class _Press:
    """What began with pressing the left button. Positions are relative to the contents."""

    start: QPoint
    base: QItemSelection  # What was selected before, if it is to be kept
    command: QItemSelectionModel.SelectionFlag  # How to combine that with the rows in the frame
    grab: bool  # Moving drags the files, instead of selecting rows
    shift: bool  # Was Shift held?
    pos: QPoint  # Where the mouse is now
    end: QPoint | None = None  # The other corner of the frame, once selecting has started
    runs: list[tuple[int, int]] | None = None  # First and last row of every run of rows in the frame


class ListingView:
    """Put this before the Qt class when deriving a view.

    The view needs the signals opened, middle_clicked, view_changed and filter_failed (see FileList),
    and has to implement the methods below. setDragEnabled decides whether files can be dragged.
    """

    def _set_up(self, columns: Sequence[Column]) -> None:
        self._model = FileModel(columns, self)
        self._filter = ("", False)
        self._press: _Press | None = None
        self._hold_timer = QTimer(self, singleShot=True, interval=_HOLD_MS)
        self._hold_timer.timeout.connect(self._drag_if_moved)  # Moved already, and maybe resting now
        self._scroll_timer = QTimer(self, interval=30)
        self._scroll_timer.timeout.connect(self._scroll_while_selecting)
        self.setModel(self._model)
        self.setSelectionMode(self.SelectionMode.ExtendedSelection)
        self.setEditTriggers(self.EditTrigger.NoEditTriggers)
        self.doubleClicked.connect(lambda i: self.opened.emit(self._model.entry(i.row())))
        self.selectionModel().selectionChanged.connect(lambda *_: self.view_changed.emit())

    # --- For subclasses ---

    def _sorting(self) -> tuple[Column, bool]:
        """(column, descending?)"""
        raise NotImplementedError

    def _rows_in(self, frame: QRect) -> list[tuple[int, int]]:
        """The rows touched by a frame, relative to the contents, as runs of (first, last)."""
        raise NotImplementedError

    def _is_on_file(self, index: QModelIndex, pos: QPoint) -> bool:
        """Whether pos is on the icon or the name of the file, not just in its row or cell."""
        raise NotImplementedError

    def _drag_picture(self, entry: Entry) -> QPixmap:
        """Shown at the mouse while dragging."""
        raise NotImplementedError

    # --- Contents ---

    def set_listing(self, listing: Listing, keep_position: bool = True) -> None:
        self._refresh(listing, keep_position)

    def set_multiple(self, multiple: bool) -> None:
        """Whether several files can be selected at once."""
        Mode = self.SelectionMode
        self.setSelectionMode(Mode.ExtendedSelection if multiple else Mode.SingleSelection)
        if not multiple and len(selected := self.selected_paths()) > 1:
            current = self.currentIndex()
            path = self._model.entry(current.row()).path if current.isValid() else ""
            self._restore_selection({path if path in selected else selected[0]}, None, scroll=False)

    def set_filter(self, text: str, regex: bool) -> None:
        self._filter = (text, regex)
        self._refresh()

    def entries(self) -> list[Entry]:
        """Everything, ignoring the filter."""
        return self._model.listing.entries

    def is_selecting(self) -> bool:
        """Whether the mouse is selecting or about to. New contents would interrupt it."""
        return self._press is not None and bool(QApplication.mouseButtons() & Qt.MouseButton.LeftButton)

    def visible_count(self) -> int:
        return len(self._model.rows)

    def selected(self) -> list[Entry]:
        # selectedRows() is extremely slow with many ranges, so work from the ranges
        rows = {r for s in self.selectionModel().selection() for r in range(s.top(), s.bottom() + 1)}
        return [self._model.entry(r) for r in sorted(rows)]

    def selected_paths(self) -> list[str]:
        return [e.path for e in self.selected()]

    def select_path(self, path: str) -> None:
        """Select the row of path and scroll to it."""
        self._restore_selection({path}, path, scroll=True)

    def _refresh(self, listing: Listing | None = None, keep_position: bool = True) -> None:
        """Sort and filter again, keeping the selection and position."""
        if self._press and not self._press.grab:
            self._end_press()  # The rows it refers to are about to change
        column, descending = self._sorting()
        listing = listing or self._model.listing
        try:
            rows = listing.view(column, descending, *self._filter)
            self.filter_failed.emit("")
        except re.error as e:
            rows = listing.view(column, descending)
            self.filter_failed.emit(tr("Invalid regular expression: {error}").format(error=e))

        selected = set(self.selected_paths()) if keep_position else set()
        current = self.currentIndex()
        current_path = self._model.entry(current.row()).path if keep_position and current.isValid() else None
        scroll = self.verticalScrollBar().value() if keep_position else 0

        self._model.replace(listing, rows)
        self._restore_selection(selected, current_path, scroll=False)
        self.verticalScrollBar().setValue(scroll)
        self.view_changed.emit()

    def _restore_selection(self, selected: set[str], current: str | None, scroll: bool) -> None:
        if not selected and current is None:
            return
        model = self._model
        last = model.columnCount() - 1
        selection = QItemSelection()
        start = -1  # First row of a run of selected rows. Adding rows one by one freezes on long lists
        for row in range(len(model.rows) + 1):
            path = model.entry(row).path if row < len(model.rows) else None
            if path in selected:
                if start < 0:
                    start = row
            elif start >= 0:
                selection.select(model.index(start, 0), model.index(row - 1, last))
                start = -1
            if path is not None and path == current:
                index = model.index(row, 0)
                self.selectionModel().setCurrentIndex(index, QItemSelectionModel.SelectionFlag.NoUpdate)
                if scroll:
                    self.scrollTo(index)
        self.selectionModel().select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect)

    # --- Commands for the selected files ---

    def reveal(self) -> None:
        if files := self.selected_paths():
            fileops.reveal(files[0])

    def copy_names(self) -> None:
        copy_lines(e.name for e in self.selected())

    def copy_paths(self) -> None:
        copy_lines(self.selected_paths())

    # --- Input ---

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.state() != self.State.EditingState:
            for entry in self.selected():
                self.opened.emit(entry)
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._end_press()
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        Flag = QItemSelectionModel.SelectionFlag
        pos = event.position().toPoint()
        grab = self._can_grab(pos, event.modifiers())  # Pressing changes the selection, so check it first
        base, command = QItemSelection(), Flag.Select
        if event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            base = QItemSelection(self.selectionModel().selection())
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                command = Flag.Toggle
        super().mousePressEvent(event)
        start = self._to_contents(pos)
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        self._press = _Press(start, base, command, grab, shift, start)
        if grab:
            self._hold_timer.start()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not event.buttons() & Qt.MouseButton.LeftButton:
            super().mouseMoveEvent(event)
            return
        press = self._press
        if press is None:
            return
        pos = event.position().toPoint()
        press.pos = self._to_contents(pos)
        if press.grab:
            if not self._hold_timer.isActive():
                self._drag_if_moved()
        elif self.selectionMode() == self.SelectionMode.SingleSelection:
            pass
        elif press.end or self._leaves_click(pos):
            self._select_to(pos)
            if not self._scroll_timer.isActive():
                self._scroll_timer.start()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            press = self._press
            self._end_press()
            if press and press.end:
                return  # By default, this would select only the row that was pressed
            if press and press.grab:
                # The mouse may have slipped to another row, but it is the pressed one that was clicked
                pos = QPointF(press.start - QPoint(self.horizontalOffset(), self.verticalOffset()))
                event = QMouseEvent(event.type(), pos, self.viewport().mapToGlobal(pos), event.button(),
                                    event.buttons(), event.modifiers())
        if event.button() == Qt.MouseButton.MiddleButton:
            index = self.indexAt(event.position().toPoint())
            if index.isValid():
                self.middle_clicked.emit(self._model.entry(index.row()))
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        self._end_press()
        super().mouseDoubleClickEvent(event)

    def _can_grab(self, pos: QPoint, modifiers: Qt.KeyboardModifier) -> bool:
        """Whether moving after pressing here drags files, as in Explorer. Otherwise it selects files in a frame."""
        index = self.indexAt(pos)
        if not self.dragEnabled() or not index.isValid():
            return False
        return self.selectionModel().isSelected(index) or self._is_on_file(index, pos)

    def _leaves_click(self, pos: QPoint) -> bool:
        """Whether the mouse has moved too far for a click."""
        press = self._press
        if (press.pos - press.start).manhattanLength() < _SELECT_DISTANCE:
            return False
        if not press.shift:
            return True
        # Shift+click selects a range. Do not lose that when the mouse slips
        pressed = self.indexAt(press.start - self._to_contents(QPoint()))
        return not pressed.isValid() or self.indexAt(pos).row() != pressed.row()

    def _drag_if_moved(self) -> None:
        """Start dragging if the mouse has left the area that Windows tolerates for clicks."""
        if self._press is None:
            return
        moved = self._press.pos - self._press.start
        if (abs(moved.x()) > win32api.GetSystemMetrics(win32con.SM_CXDRAG)
                or abs(moved.y()) > win32api.GetSystemMetrics(win32con.SM_CYDRAG)):
            self._end_press()
            self.startDrag(self.model().supportedDragActions())

    def startDrag(self, actions) -> None:
        files = self.selected()
        if not files:
            return
        drag = QDrag(self)
        drag.setMimeData(file_mime([e.path for e in files]))
        drag.setPixmap(self._drag_picture(files[0]))
        # The target does the moving. We never delete the originals here
        drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction, Qt.DropAction.MoveAction)

    def _to_contents(self, pos: QPoint) -> QPoint:
        return pos + QPoint(self.horizontalOffset(), self.verticalOffset())

    def _end_press(self) -> None:
        self._hold_timer.stop()
        self._scroll_timer.stop()
        if self._press:
            self._press = None
            self.viewport().update()

    def _select_to(self, pos: QPoint) -> None:
        """Select what is between the place where the button was pressed and pos."""
        press = self._press
        press.end = self._to_contents(pos)
        self.viewport().update()
        runs = self._rows_in(QRect(press.start, press.end).normalized())
        if runs == press.runs:
            return
        press.runs = runs
        Flag = QItemSelectionModel.SelectionFlag
        selection, framed = QItemSelection(press.base), QItemSelection()
        if runs:
            last_column = self._model.columnCount() - 1
            for first, last in runs:
                framed.select(self._model.index(first, 0), self._model.index(last, last_column))
            selection.merge(framed, press.command)
            current = runs[-1][1] if press.end.y() > press.start.y() else runs[0][0]
            self.selectionModel().setCurrentIndex(self._model.index(current, 0), Flag.NoUpdate)
        self.selectionModel().select(selection, Flag.ClearAndSelect)

    def _scroll_while_selecting(self) -> None:
        pos = self.viewport().mapFromGlobal(QCursor.pos())
        beyond = min(pos.y(), 0) + max(pos.y() - self.viewport().height(), 0)
        if beyond:
            bar = self.verticalScrollBar()
            bar.setValue(bar.value() + (1 + abs(beyond) // 20) * (1 if beyond > 0 else -1))
            self._select_to(pos)

    def _paint_frame(self, painter: QPainter) -> None:
        if self._press and self._press.end:
            offset = QPoint(self.horizontalOffset(), self.verticalOffset())
            frame = QRect(self._press.start - offset, self._press.end - offset).normalized()
            color = self.palette().color(QPalette.ColorRole.Accent)
            painter.setPen(color)
            painter.setBrush(QColor(color.red(), color.green(), color.blue(), 50))
            painter.drawRect(frame)


def file_mime(files: Sequence[str]) -> QMimeData:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(f) for f in files])
    return mime


def local_paths(mime: QMimeData) -> list[str]:
    return [os.path.normpath(u.toLocalFile()) for u in mime.urls() if u.isLocalFile()]


def count_text(files: ListingView) -> str:
    """Number of items, and the number and size of those selected."""
    shown, total = files.visible_count(), len(files.entries())
    count = f"{shown:,}" if shown == total else f"{shown:,} / {total:,}"
    text = tr("Items: {count}").format(count=count)
    if selected := files.selected():
        size = format_size(sum(e.size for e in selected))
        text += "  " + tr("Selected: {count} ({size})").format(count=f"{len(selected):,}", size=size)
    return text
