"""The view of the thumbnails.

QListView asks Python about the size of every item, so the positions are calculated here instead:
all cells have the same size.
"""

from PySide6.QtCore import QEvent, QItemSelection, QItemSelectionModel, QModelIndex, QPoint, QRect, Qt, Signal
from PySide6.QtGui import QPainter, QPalette, QPixmap, QRegion, QWheelEvent
from PySide6.QtWidgets import QAbstractItemView, QToolTip, QWidget

from filerepo.core.entries import Entry
from filerepo.core.listing import Column, Listing, format_mtime, format_size
from filerepo.gui.icons import IconProvider
from filerepo.gui.listing_view import ListingView
from filerepo.gui.thumbnails import ThumbnailProvider

_MIN_WIDTH, _MAX_WIDTH = 64, 512
_STEP = 1.2
_DRAG_SIZE = 96  # Of the thumbnail shown at the mouse while dragging
_GAP = 3  # Between the edge of a cell and what is in it


class FileGrid(ListingView, QAbstractItemView):
    opened = Signal(list)  # Entries
    middle_clicked = Signal(object)  # Entry
    view_changed = Signal()  # The number of items or the selection changed
    filter_failed = Signal(str)  # Error in the regular expression (empty if it is valid)

    def __init__(self, thumbnails: ThumbnailProvider, icons: IconProvider, parent: QWidget | None = None) -> None:
        """icons: for files without a thumbnail."""
        super().__init__(parent)
        self._thumbnails = thumbnails
        self._icons = icons
        self._sorting = (Column.NAME, False)  # (column, descending?)
        self.thumbnail_width = 200  # The cells are a bit wider, to fill the window
        self.shows_names = True
        self._name_height = self.fontMetrics().height()
        self._wanted: tuple | None = None  # What the thumbnails were last asked for
        self._set_up([Column.NAME])
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        thumbnails.updated.connect(self.viewport().update)
        icons.updated.connect(self.viewport().update)

    # --- Options ---

    def sort(self, column: Column, descending: bool) -> None:
        self._sorting = (column, descending)
        self._refresh()

    def zoom(self, steps: int) -> None:
        self.set_layout(round(self.thumbnail_width * _STEP ** steps), self.shows_names)

    def set_layout(self, thumbnail_width: int, show_names: bool) -> None:
        """Change the size of the cells, keeping the same files in the window. Also needed after changing the font."""
        height = self._cell_height()
        line, part = divmod(self.verticalOffset(), height)
        row = line * self._columns()
        self.thumbnail_width = max(_MIN_WIDTH, min(_MAX_WIDTH, thumbnail_width))
        self.shows_names = show_names
        self._name_height = self.fontMetrics().height()
        self.updateGeometries()
        self.verticalScrollBar().setValue(
            round((row // self._columns() + part / height) * self._cell_height())
        )
        self.viewport().update()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self.set_layout(self.thumbnail_width, self.shows_names)

    # --- Layout. Positions are relative to the contents ---

    def _columns(self) -> int:
        return max(1, self.viewport().width() // (self.thumbnail_width + 2 * _GAP))

    def _thumbnail_height(self) -> int:
        return self.thumbnail_width * 3 // 4

    def _cell_height(self) -> int:
        return self._thumbnail_height() + (self._name_height if self.shows_names else 0) + 2 * _GAP

    def _cell(self, row: int) -> QRect:
        columns, width, height = self._columns(), self.viewport().width(), self._cell_height()
        line, column = divmod(row, columns)
        left, right = width * column // columns, width * (column + 1) // columns
        return QRect(left, line * height, right - left, height)

    def _column_at(self, x: int) -> int:
        columns = self._columns()
        # The inverse of the rounding in _cell
        return max(0, min(columns - 1, ((x + 1) * columns - 1) // max(1, self.viewport().width())))

    def _area(self, cell: QRect) -> QRect:
        """The part of a cell for the thumbnail."""
        left = cell.left() + (cell.width() - self.thumbnail_width) // 2
        return QRect(left, cell.top() + _GAP, self.thumbnail_width, self._thumbnail_height())

    def _box(self) -> tuple[int, int]:
        """The same in pixels of the screen."""
        ratio = self.devicePixelRatioF()
        return round(self.thumbnail_width * ratio), round(self._thumbnail_height() * ratio)

    def _picture(self, entry: Entry, cell: QRect) -> tuple[QPixmap, QRect]:
        """What to show for a file, and where in its cell."""
        area = self._area(cell)
        if pixmap := self._thumbnails.get(entry, self._box()):
            size = pixmap.size() / self.devicePixelRatioF()
            if size.width() > area.width() or size.height() > area.height():  # Still the one for a larger box
                size = size.scaled(area.size(), Qt.AspectRatioMode.KeepAspectRatio)
        else:
            pixmap = self._icons.get(entry)
            size = pixmap.size() / self.devicePixelRatioF()
        target = QRect(QPoint(), size)
        target.moveCenter(area.center())
        return pixmap, target

    def _row_at(self, pos: QPoint) -> int:
        """-1: no file there."""
        if pos.y() < 0 or not 0 <= pos.x() < self.viewport().width():
            return -1
        row = pos.y() // self._cell_height() * self._columns() + self._column_at(pos.x())
        return row if row < len(self._model.rows) else -1

    def _visible_rows(self) -> range:
        columns, height, count = self._columns(), self._cell_height(), len(self._model.rows)
        top = self.verticalOffset()
        first = top // height * columns
        last = ((top + self.viewport().height() - 1) // height + 1) * columns
        return range(min(first, count), min(last, count))

    # --- ListingView ---

    def sorting(self) -> tuple[Column, bool]:
        return self._sorting

    def _rows_in(self, frame: QRect) -> list[tuple[int, int]]:
        columns, height, count = self._columns(), self._cell_height(), len(self._model.rows)
        if not count or frame.right() < 0 or frame.left() >= self.viewport().width():
            return []
        left, right = self._column_at(frame.left()), self._column_at(frame.right())
        top, bottom = max(frame.top() // height, 0), min(frame.bottom() // height, (count - 1) // columns)
        if right - left + 1 == columns:  # A single run is much faster than one per line
            first, last = top * columns, min((bottom + 1) * columns, count) - 1
            return [(first, last)] if first <= last else []
        lines = (line * columns for line in range(top, bottom + 1))
        return [(line + left, min(line + right, count - 1)) for line in lines if line + left < count]

    def _can_grab(self, pos: QPoint, modifiers: Qt.KeyboardModifier) -> bool:
        # Thumbnails leave little space between them. So that frames can start on them, too, only selected files
        # are dragged, and none with Ctrl or Shift
        if self.selectionMode() == self.SelectionMode.SingleSelection:
            return super()._can_grab(pos, modifiers)
        if modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            return False
        return self.dragEnabled() and self.selectionModel().isSelected(self.indexAt(pos))

    def _is_on_file(self, index: QModelIndex, pos: QPoint) -> bool:
        entry, cell = self._model.entry(index.row()), self.visualRect(index)
        if self._picture(entry, cell)[1].contains(pos):
            return True
        half = min(self.fontMetrics().horizontalAdvance(entry.name), cell.width() - 2 * _GAP) // 2
        return pos.y() > self._area(cell).bottom() and abs(pos.x() - cell.center().x()) <= half

    def _drag_picture(self, entry: Entry) -> QPixmap:
        pixmap = self._thumbnails.get(entry, self._box()) or self._icons.get(entry)
        if max(pixmap.width(), pixmap.height()) <= _DRAG_SIZE:
            return pixmap
        Aspect, Mode = Qt.AspectRatioMode, Qt.TransformationMode
        return pixmap.scaled(_DRAG_SIZE, _DRAG_SIZE, Aspect.KeepAspectRatio, Mode.SmoothTransformation)

    def _refresh(self, listing: Listing | None = None, keep_position: bool = True) -> None:
        self._wanted = None
        super()._refresh(listing, keep_position)

    # --- QAbstractItemView ---

    def reset(self) -> None:
        super().reset()
        self.updateGeometries()  # Otherwise only done later, but _refresh restores the position at once

    def updateGeometries(self) -> None:
        super().updateGeometries()
        lines = -(-len(self._model.rows) // self._columns())
        bar, height = self.verticalScrollBar(), self._cell_height()
        bar.setRange(0, max(0, lines * height - self.viewport().height()))
        bar.setPageStep(self.viewport().height())
        bar.setSingleStep(max(1, height // 3))  # A step of the mouse wheel is three of these

    def horizontalOffset(self) -> int:
        return 0

    def verticalOffset(self) -> int:
        return self.verticalScrollBar().value()

    def visualRect(self, index: QModelIndex) -> QRect:
        return self._cell(index.row()).translated(0, -self.verticalOffset()) if index.isValid() else QRect()

    def indexAt(self, pos: QPoint) -> QModelIndex:
        row = self._row_at(self._to_contents(pos))
        return self._model.index(row, 0) if row >= 0 else QModelIndex()

    def isIndexHidden(self, index: QModelIndex) -> bool:
        return False

    def scrollTo(self, index: QModelIndex, hint=QAbstractItemView.ScrollHint.EnsureVisible) -> None:
        if not index.isValid():
            return
        cell, bar, height = self._cell(index.row()), self.verticalScrollBar(), self.viewport().height()
        if hint == QAbstractItemView.ScrollHint.PositionAtCenter:
            bar.setValue(cell.center().y() - height // 2)
        elif cell.top() < bar.value() or cell.height() > height:
            bar.setValue(cell.top())
        elif cell.bottom() >= bar.value() + height:
            bar.setValue(cell.bottom() + 1 - height)

    def moveCursor(self, action, modifiers) -> QModelIndex:
        count = len(self._model.rows)
        current = self.currentIndex().row()
        if current < 0 or not count:
            return self._model.index(0, 0)  # Invalid if there are no files
        lines = max(1, self.viewport().height() // self._cell_height())
        Cursor = QAbstractItemView.CursorAction
        match action:
            case Cursor.MoveLeft | Cursor.MovePrevious:
                row = current - 1
            case Cursor.MoveRight | Cursor.MoveNext:
                row = current + 1
            case Cursor.MoveUp:
                row = self._move_lines(current, -1)
            case Cursor.MoveDown:
                row = self._move_lines(current, 1)
            case Cursor.MovePageUp:
                row = self._move_lines(current, -lines)
            case Cursor.MovePageDown:
                row = self._move_lines(current, lines)
            case Cursor.MoveHome:
                row = 0
            case _:
                row = count - 1
        return self._model.index(max(0, min(row, count - 1)), 0)

    def _move_lines(self, row: int, lines: int) -> int:
        """Stays in the column, except at the end of the last line, which may be shorter."""
        line, column = divmod(row, self._columns())
        last = (len(self._model.rows) - 1) // self._columns()
        return max(0, min(line + lines, last)) * self._columns() + column

    def setSelection(self, rect: QRect, command: QItemSelectionModel.SelectionFlag) -> None:
        # Only called for clicks and keys, with the first and the last item at the corners.
        # As in text, everything between them is selected. Frames are handled by ListingView
        corners = (rect.topLeft(), rect.bottomRight())
        rows = sorted(r for p in corners if (r := self._row_at(self._to_contents(p))) >= 0)
        if rows:
            span = QItemSelection(self._model.index(rows[0], 0), self._model.index(rows[-1], 0))
            self.selectionModel().select(span, command)
        elif command & QItemSelectionModel.SelectionFlag.Clear:
            self.selectionModel().clearSelection()

    def visualRegionForSelection(self, selection) -> QRegion:
        return QRegion(self.viewport().rect())  # What to repaint after a change

    def currentChanged(self, current, previous) -> None:
        super().currentChanged(current, previous)
        self.viewport().update()

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        self.viewport().update()

    def viewportEvent(self, event) -> bool:
        if event.type() == event.Type.ToolTip:
            index = self.indexAt(event.pos())
            QToolTip.showText(event.globalPos(), self._describe(index) if index.isValid() else "", self)
            return True
        return super().viewportEvent(event)

    def _describe(self, index: QModelIndex) -> str:
        entry = self._model.entry(index.row())
        return f"{entry.name}\n{entry.parent}\n{format_size(entry.size)}   {format_mtime(entry.mtime_ns)}"

    def wheelEvent(self, event: QWheelEvent) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if delta := event.angleDelta().y():
                self.zoom(1 if delta > 0 else -1)
            event.accept()
        else:
            super().wheelEvent(event)

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._wanted = None
        self._thumbnails.want(self, [], (0, 0))

    # --- Painting ---

    def paintEvent(self, event) -> None:
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setFont(self.font())
        metrics, palette = self.fontMetrics(), self.palette()
        focused = self.hasFocus()
        group = QPalette.ColorGroup.Active if focused else QPalette.ColorGroup.Inactive
        highlight = palette.color(group, QPalette.ColorRole.Highlight)
        accent = palette.color(QPalette.ColorRole.Accent)
        rows = self._visible_rows()
        self._want(rows, self._box())

        selection, current = self.selectionModel(), self.currentIndex().row()
        offset = self.verticalOffset()
        for row in rows:
            cell = self._cell(row).translated(0, -offset)
            if not cell.intersects(event.rect()):
                continue
            entry = self._model.entry(row)
            selected = selection.isSelected(self._model.index(row, 0))
            if selected:
                painter.fillRect(cell, highlight)
                if focused:  # Between thumbnails, the background alone is easily missed
                    painter.fillRect(cell, accent)
                    painter.fillRect(cell.adjusted(2, 2, -2, -2), highlight)
            pixmap, target = self._picture(entry, cell)
            painter.drawPixmap(target, pixmap)

            if self.shows_names:
                role = QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text
                painter.setPen(palette.color(group, role))
                top = self._area(cell).bottom() + 1
                line = QRect(cell.left() + _GAP, top, cell.width() - 2 * _GAP, self._name_height)
                text = metrics.elidedText(entry.name, Qt.TextElideMode.ElideMiddle, line.width())
                painter.drawText(line, Qt.AlignmentFlag.AlignCenter, text)
            if focused and row == current:
                painter.setPen(accent)
                painter.drawRect(cell.adjusted(0, 0, -1, -1))
        self._paint_frame(painter)

    def _want(self, rows: range, box: tuple[int, int]) -> None:
        """Ask for the visible thumbnails first, then for those one page further down and up."""
        if self._wanted == (rows, box):
            return
        self._wanted = (rows, box)
        count = len(rows)
        below = range(rows.stop, min(rows.stop + count, len(self._model.rows)))
        above = range(max(rows.start - count, 0), rows.start)
        self._thumbnails.want(self, [self._model.entry(r) for r in (*rows, *below, *above)], box)
