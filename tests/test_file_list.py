import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QCursor, QHelpEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QToolTip

from filerepo.core.entries import Entry
from filerepo.core.listing import Column, Listing
from filerepo.gui import listing_view as module
from filerepo.gui.file_list import FileList
from filerepo.gui.icons import IconProvider
from waiting import pause, wait

LEFT, NONE = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
CTRL, SHIFT = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier


def entries(count):
    return [Entry("C:\\x", f"{i}.txt", False, 1, 0) for i in range(count)]


@pytest.fixture
def files(qt_app, monkeypatch):
    monkeypatch.setattr(module, "_HOLD_MS", 100)
    view = FileList((Column.NAME, Column.SIZE), IconProvider(qt_app))
    view.enable_file_operations()
    view.resize(600, 300)
    view.set_listing(Listing(entries(8)))
    view.drags = []
    monkeypatch.setattr(module.ListingView, "startDrag", lambda self, _: self.drags.append(selected(self)))
    view.show()
    qt_app.processEvents()
    yield view
    view.close()


def selected(view):
    return [int(e.name.removesuffix(".txt")) for e in view.selected()]


def at(view, row, x=100):
    """In the blank part of the name column, unless x says otherwise."""
    height = view.verticalHeader().defaultSectionSize()
    return QPoint(x, row * height + height // 2 - view.verticalOffset())


def drag(view, *points, keys=NONE, hold=0, release=True):
    QTest.mousePress(view.viewport(), LEFT, keys, points[0])
    pause(hold)
    for point in points[1:]:
        QTest.mouseMove(view.viewport(), point)
    if release:
        QTest.mouseRelease(view.viewport(), LEFT, keys, points[-1])


def test_moving_beside_the_name_selects(files):
    drag(files, at(files, 1), at(files, 3), at(files, 4))
    assert selected(files) == [1, 2, 3, 4]
    drag(files, at(files, 6), at(files, 5), hold=200)  # Upwards. Replaces the selection
    assert selected(files) == [5, 6]
    size = files.header().sectionViewportPosition(1) + 10
    drag(files, at(files, 4, size), at(files, 7, size))
    assert selected(files) == [4, 5, 6, 7]
    assert files.drags == [] and files.currentIndex().row() == 7


def test_selecting_from_a_blank_area(files):
    drag(files, at(files, 10), at(files, 6))  # Below the last row
    assert selected(files) == [6, 7]
    blank = files.header().length() + 50
    drag(files, at(files, 1, blank), at(files, 2, blank))  # Touches no column
    assert selected(files) == []
    drag(files, at(files, 1, blank), at(files, 2))
    assert selected(files) == [1, 2]


def test_the_frame_shrinks(files):
    drag(files, at(files, 1), at(files, 6), at(files, 2))
    assert selected(files) == [1, 2]


def test_modifiers_keep_the_selection(files):
    drag(files, at(files, 0), at(files, 2))
    drag(files, at(files, 4), at(files, 2), keys=CTRL)  # Toggles
    assert selected(files) == [0, 1, 3, 4]
    drag(files, at(files, 6), at(files, 7), keys=SHIFT)  # Adds
    assert selected(files) == [0, 1, 3, 4, 6, 7]


NAME = 25  # On the text of the name


def test_names_and_selected_rows_are_dragged(files):
    drag(files, at(files, 5, NAME), at(files, 6), hold=200)
    drag(files, at(files, 4, 8), at(files, 6), hold=200)  # The icon
    assert files.drags == [[5], [4]]
    drag(files, at(files, 1), at(files, 3))
    drag(files, at(files, 2), at(files, 5), hold=200)
    assert files.drags[2:] == [[1, 2, 3]] and selected(files) == [1, 2, 3]
    drag(files, at(files, 2), at(files, 2), hold=200)  # Only a long click
    drag(files, at(files, 10), at(files, 6), hold=200)  # Nothing to drag here
    assert len(files.drags) == 3 and selected(files) == [6, 7]


def test_dragging_with_modifiers(files):
    drag(files, at(files, 1), at(files, 2))
    drag(files, at(files, 2), at(files, 5), keys=CTRL, hold=200)  # To copy them
    drag(files, at(files, 4, NAME), at(files, 6), keys=CTRL, hold=200)
    assert files.drags == [[1, 2], [1, 2, 4]]


def test_dragging_starts_by_itself_after_a_quick_move(files):
    drag(files, at(files, 2, NAME), at(files, 5), release=False)
    assert files.drags == []
    wait(lambda: files.drags == [[2]])
    QTest.mouseRelease(files.viewport(), LEFT, NONE, at(files, 5))


def test_slipping_during_a_click_is_a_click(files):
    drag(files, at(files, 2, NAME), at(files, 3, NAME))
    assert selected(files) == [2]
    drag(files, at(files, 1), at(files, 3))
    drag(files, at(files, 2, NAME), at(files, 3, NAME))  # One of several selected rows
    assert selected(files) == [2]
    drag(files, at(files, 2, NAME), at(files, 2, NAME) + QPoint(2, 2), hold=200)  # Slow, but hardly moved
    pause(200)
    assert files.drags == []


def test_lists_without_drag_and_drop_always_select(files):
    files.setDragEnabled(False)
    drag(files, at(files, 2, NAME), at(files, 4), hold=200)
    drag(files, at(files, 3, NAME), at(files, 5))
    assert files.drags == [] and selected(files) == [3, 4, 5]


def test_selecting_only_one(files):
    drag(files, at(files, 2), at(files, 5))
    files.set_multiple(False)
    assert selected(files) == [5]  # The current one
    drag(files, at(files, 1), at(files, 3), hold=200)
    assert selected(files) == [1] and files.drags == []
    for keys in (CTRL, SHIFT):
        QTest.mouseClick(files.viewport(), LEFT, keys, at(files, 4))
        assert selected(files) == [4]
        QTest.mouseClick(files.viewport(), LEFT, NONE, at(files, 1))
    QTest.keyClick(files, Qt.Key.Key_Down, SHIFT)
    QTest.keyClick(files, Qt.Key.Key_A, CTRL)
    assert selected(files) == [2]
    drag(files, at(files, 3, NAME), at(files, 6), hold=200)
    assert files.drags == [[3]]
    files.set_multiple(True)
    drag(files, at(files, 4), at(files, 5))
    assert selected(files) == [4, 5]


def test_contents_change_while_selecting(files):
    drag(files, at(files, 1), at(files, 3), release=False)
    files.set_listing(Listing(entries(3)))
    QTest.mouseMove(files.viewport(), at(files, 0))
    QTest.mouseRelease(files.viewport(), LEFT, NONE, at(files, 0))
    assert selected(files) == [1, 2]


def test_scrolls_while_selecting(files, monkeypatch):
    files.set_listing(Listing(entries(200)))
    below = QPoint(100, files.viewport().height() + 60)
    monkeypatch.setattr(QCursor, "pos", lambda: files.viewport().mapToGlobal(below))
    drag(files, at(files, 2), below, release=False)
    wait(lambda: selected(files) == list(range(2, 200)))
    QTest.mouseRelease(files.viewport(), LEFT, NONE, below)
    scroll = files.verticalScrollBar().value()
    pause(100)
    assert files.verticalScrollBar().value() == scroll > 0


def test_header_is_as_high_as_a_row(files):
    assert files.header().height() == files.visualRect(files._model.index(0, 0)).height()


def test_tooltip_shows_names_that_are_cut_off(files):
    def tooltip(pos):
        place = files.viewport().mapToGlobal(pos)
        QApplication.sendEvent(files.viewport(), QHelpEvent(QHelpEvent.Type.ToolTip, pos, place))
        pause(400)  # Hiding is delayed
        return QToolTip.text() if QToolTip.isVisible() else ""

    assert tooltip(at(files, 2, x=30)) == ""
    files.header().resizeSection(0, 40)
    assert tooltip(at(files, 2, x=30)) == "2.txt"
    assert tooltip(at(files, 3, x=30)) == "3.txt"
    assert tooltip(at(files, 3, x=60)) == ""  # The size
    assert tooltip(at(files, 1, x=30)) == "1.txt"
    assert tooltip(QPoint(30, files.viewport().height() - 5)) == ""
