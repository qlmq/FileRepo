import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QDrag
from PySide6.QtTest import QTest

from filerepo.core.entries import Entry
from filerepo.core.listing import Column, Listing
from filerepo.core.thumbnails import ThumbnailStore
from filerepo.gui import listing_view as module
from filerepo.gui.grid.file_grid import FileGrid
from filerepo.gui.icons import IconProvider
from filerepo.gui.thumbnails import ThumbnailProvider
from waiting import pause

LEFT, NONE = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
CTRL, SHIFT = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
Key = Qt.Key


@pytest.fixture
def grid(qt_app, tmp_path):
    """10 files in lines of 4."""
    thumbnails = ThumbnailProvider(ThumbnailStore(0, tmp_path / "thumbnails.db"), 256)
    grid = FileGrid(thumbnails, IconProvider(qt_app, large=True))
    grid.setDragEnabled(False)
    grid.resize(450, 300)
    grid.set_layout(100, True)
    grid.set_listing(listing(10))
    grid.show()
    qt_app.processEvents()
    assert grid._columns() == 4
    yield grid
    grid.close()
    thumbnails.close()


def listing(count):
    return Listing([Entry("C:\\x", f"{i}.txt", False, count - i, 0) for i in range(count)])


def selected(grid):
    return [int(e.name.removesuffix(".txt")) for e in grid.selected()]


def at(grid, row):
    return grid._cell(row).center() - QPoint(0, grid.verticalOffset())


def click(grid, row, keys=NONE):
    QTest.mouseClick(grid.viewport(), LEFT, keys, at(grid, row))


def drag(grid, *points, keys=NONE):
    QTest.mousePress(grid.viewport(), LEFT, keys, points[0])
    for point in points[1:]:
        QTest.mouseMove(grid.viewport(), point)
    QTest.mouseRelease(grid.viewport(), LEFT, keys, points[-1])


def test_every_pixel_belongs_to_the_right_cell(grid):
    for width in (350, 437, 451, 999):
        grid.resize(width, 300)
        for row in range(10):
            cell = grid._cell(row)
            for corner in (cell.topLeft(), cell.bottomRight()):
                assert grid._row_at(corner) == row


def test_clicking(grid):
    click(grid, 1)
    assert selected(grid) == [1]
    click(grid, 6, SHIFT)  # As in text
    assert selected(grid) == [1, 2, 3, 4, 5, 6]
    click(grid, 4, SHIFT)
    click(grid, 2, CTRL)
    click(grid, 9, CTRL)
    assert selected(grid) == [1, 3, 4, 9]
    QTest.mouseClick(grid.viewport(), LEFT, NONE, at(grid, 9) + QPoint(150, 0))  # After the last file
    assert selected(grid) == []


def test_frames(grid):
    drag(grid, at(grid, 1), at(grid, 5), at(grid, 6))
    assert selected(grid) == [1, 2, 5, 6]
    drag(grid, at(grid, 8), at(grid, 6))
    assert selected(grid) == [4, 5, 6, 8, 9]
    drag(grid, at(grid, 3), at(grid, 0), keys=SHIFT)
    assert selected(grid) == [0, 1, 2, 3, 4, 5, 6, 8, 9]
    drag(grid, at(grid, 0), at(grid, 9), keys=CTRL)
    assert selected(grid) == [2, 3, 6]


def test_selecting_only_one(grid):
    grid.set_multiple(False)
    click(grid, 1)
    click(grid, 6, SHIFT)
    assert selected(grid) == [6]
    drag(grid, at(grid, 0), at(grid, 5))
    assert selected(grid) == [0]
    QTest.keyClick(grid, Key.Key_Down, SHIFT)
    assert selected(grid) == [4]


def test_dragging_files(grid, monkeypatch):
    drags = []
    monkeypatch.setattr(module, "_HOLD_MS", 50)
    monkeypatch.setattr(module.ListingView, "startDrag", lambda self, _: drags.append(selected(self)))

    def pull(start, end, keys=NONE):
        QTest.mousePress(grid.viewport(), LEFT, keys, start)
        pause(200)
        QTest.mouseMove(grid.viewport(), end)
        QTest.mouseRelease(grid.viewport(), LEFT, keys, end)

    blank = grid._cell(1).topLeft() + QPoint(2, 2)
    pull(at(grid, 1), at(grid, 6))
    pull(at(grid, 1), at(grid, 6))
    assert drags == [] and selected(grid) == [1, 2, 5, 6]  # Turned off
    grid.setDragEnabled(True)
    for place in (blank, at(grid, 5)):  # Selected already
        pull(place, at(grid, 3))
        assert drags.pop() == [1, 2, 5, 6] == selected(grid)
    pull(at(grid, 5), at(grid, 6), CTRL)
    assert drags == [] and selected(grid) == [1, 2]
    click(grid, 9)
    for place in (blank, at(grid, 1)):  # Not selected yet
        pull(place, at(grid, 6))
        assert drags == [] and selected(grid) == [1, 2, 5, 6]
        click(grid, 9)
    grid.set_multiple(False)  # No frames, so there is nothing to mix up
    pull(at(grid, 1), at(grid, 6))
    assert drags.pop() == [1]
    grid.set_multiple(True)
    click(grid, 2)  # Only a click
    assert selected(grid) == [2]


def test_the_mouse_slips_during_a_click(grid, monkeypatch):
    drags = []
    monkeypatch.setattr(module, "_HOLD_MS", 10)
    monkeypatch.setattr(module.ListingView, "startDrag", lambda self, _: drags.append(selected(self)))
    grid.setDragEnabled(True)

    def slip(row, keys):
        QTest.mousePress(grid.viewport(), LEFT, keys, at(grid, row))
        pause(50)
        QTest.mouseMove(grid.viewport(), at(grid, row) + QPoint(15, 10))
        QTest.mouseRelease(grid.viewport(), LEFT, keys, at(grid, row) + QPoint(15, 10))

    click(grid, 1)
    slip(6, CTRL)
    assert selected(grid) == [1, 6]
    slip(6, CTRL)
    assert selected(grid) == [1]
    click(grid, 2)
    slip(5, SHIFT)
    assert selected(grid) == [2, 3, 4, 5] and drags == []


def test_what_is_dragged(grid, monkeypatch):
    dropped = []
    monkeypatch.setattr(QDrag, "exec", lambda self, *_: dropped.append(self.mimeData().urls()))
    click(grid, 1)
    click(grid, 3, CTRL)
    grid.startDrag(Qt.DropAction.MoveAction)
    assert [url.toLocalFile() for url in dropped[0]] == ["C:/x/1.txt", "C:/x/3.txt"]


def test_keys(grid):
    def press(key, keys=NONE):
        QTest.keyClick(grid, key, keys)
        return grid.currentIndex().row()

    click(grid, 3)
    assert press(Key.Key_Right) == 4 and press(Key.Key_Left) == 3 and press(Key.Key_Up) == 3
    assert press(Key.Key_Down) == 7
    assert press(Key.Key_Down) == 9  # The last line is shorter
    assert press(Key.Key_Down) == 9 and press(Key.Key_Right) == 9
    assert press(Key.Key_Up) == 5 and press(Key.Key_PageUp) == 1
    assert press(Key.Key_End) == 9 and press(Key.Key_Home) == 0
    press(Key.Key_Down, SHIFT)
    assert selected(grid) == [0, 1, 2, 3, 4]
    opened = []
    grid.opened.connect(lambda entries: opened.extend(e.name for e in entries))
    click(grid, 7)
    press(Key.Key_Return)
    assert opened == ["7.txt"]


def test_sorting_keeps_the_selection(grid):
    click(grid, 2)
    grid.sort(Column.SIZE, False)
    assert selected(grid) == [2] and grid._model.entry(0).name == "9.txt"
    grid.sort(Column.SIZE, True)
    assert grid._model.entry(0).name == "0.txt"


def test_zooming_keeps_the_position(grid):
    grid.set_listing(listing(1000))
    bar = grid.verticalScrollBar()
    bar.setValue(100 * grid._cell_height())
    assert grid._visible_rows().start == 400
    grid.zoom(3)
    assert abs(grid._visible_rows().start - 400) <= grid._columns()
    grid.set_layout(100, False)
    assert abs(grid._visible_rows().start - 400) <= 4
    for _ in range(50):
        grid.zoom(1)
    assert grid.thumbnail_width == 512 and grid._columns() == 1
    grid.set_layout(100, True)
    grid.select_path("C:\\x\\999.txt")
    assert bar.value() == bar.maximum() and 999 in grid._visible_rows()


def test_only_asks_for_thumbnails_nearby(grid):
    grid.set_listing(listing(1000))
    grid.verticalScrollBar().setValue(100 * grid._cell_height())
    grid.viewport().repaint()
    wanted = [int(key[0].name.removesuffix(".txt")) for key in grid._thumbnails._wanted[grid]]
    visible = grid._visible_rows()
    assert wanted[:len(visible)] == list(visible)
    assert sorted(wanted) == list(range(visible.start - len(visible), visible.stop + len(visible)))
    grid.hide()
    assert grid not in grid._thumbnails._wanted


def test_font(grid):
    grid.set_listing(listing(1000))
    height = grid._cell_height()
    grid.verticalScrollBar().setValue(100 * height)
    grid.setStyleSheet("FileGrid { font-size: 20pt }")
    assert grid._cell_height() > height and grid._visible_rows().start == 400
    grid.setStyleSheet("")
    assert grid._cell_height() == height and grid._visible_rows().start == 400
