import os

import PySide6QtAds as ads
from PySide6.QtCore import QItemSelectionModel, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMenu, QMessageBox

from filerepo.core import fileops
from filerepo.core import repository as repository_module
from filerepo.gui import file_actions
from filerepo.gui.dock import pane as pane_module
from filerepo.gui.dock import window as dock_window
from filerepo.gui.dock.pane import ViewMode
from waiting import pause, wait
from windows import ALL, click, names, open_dock, open_mix, tabs


def test_pane_modes(start, tree):
    r = start()
    window, (left, right) = open_dock(r, tree, tree)
    wait(lambda: names(left._list) == names(right._list) == {"a.mp4", "sub"})
    left._change_mode(ViewMode.FILES)
    right._change_mode(ViewMode.RECURSIVE)
    wait(lambda: names(left._list) == {"a.mp4"} and names(right._list) == ALL)
    (tree / "sub" / "deep" / "new.txt").write_text("")
    wait(lambda: "new.txt" in names(right._list))

    # Panes keep their options, and a recursive pane keeps its folder in the repository
    window.close()
    assert r.instances.used_folders() == [str(tree)]
    _, (left, right) = open_dock(r, name="Dock")
    assert (left._mode, right._mode) == (ViewMode.FILES, ViewMode.RECURSIVE)
    wait(lambda: names(left._list) == {"a.mp4"} and "new.txt" in names(right._list))


def test_declining_to_index_a_drive(start, tree, monkeypatch):
    r = start()
    _, (pane, _) = open_dock(r, tree, tree)
    pane._change_mode(ViewMode.RECURSIVE)
    asked = []
    answer = lambda *_: asked.append(1) or QMessageBox.StandardButton.No  # noqa: E731
    monkeypatch.setattr(pane_module.QMessageBox, "question", answer)
    drive = os.path.splitdrive(tree)[0] + "\\"
    pane.navigate(drive)
    assert asked and pane._mode is ViewMode.ALL
    wait(lambda: pane.is_watching())
    assert drive not in r.repository.roots()


def test_file_operations_while_folder_is_open(start, tree):
    r = start()
    mix = open_mix(r, tree)
    window, (outer, inner) = open_dock(r, tree, tree / "sub" / "deep")
    wait(lambda: outer.is_watching() and inner.is_watching() and names(mix._list) == ALL)

    assert r._operations.rename(window, str(tree / "sub"), "renamed")
    wait(lambda: {os.path.basename(e.parent) for e in mix._list.entries()} == {"root", "renamed", "deep"})

    (tree / "target").mkdir()
    inner.navigate(str(tree / "renamed" / "deep"))
    wait(inner.is_watching)
    r._operations.transfer(window, [str(tree / "renamed")], str(tree / "target"), copy=False)
    wait(lambda: (tree / "target" / "renamed" / "deep" / "c.MP4").exists() and not r._operations.is_busy())

    r._operations.delete_permanently(window, [str(tree / "target")])
    wait(lambda: not (tree / "target").exists() and names(mix._list) == {"a.mp4"})
    wait(lambda: names(outer._list) == {"a.mp4"})


def test_file_that_grows_after_it_was_created(start, tree):
    r = start()
    mix = open_mix(r, tree)
    window, (pane, _) = open_dock(r, tree, tree / "sub")
    wait(lambda: pane.is_watching() and names(mix._list) == ALL)

    def size(files):
        return next((e.size for e in files.entries() if e.name == "new.bin"), None)

    with open(tree / "new.bin", "wb") as file:
        wait(lambda: size(pane._list) == size(mix._list) == 0)
        pause(300)
        file.write(b"x" * 100_000)
    wait(lambda: size(mix._list) == 100_000)
    wait(lambda: size(pane._list) == 100_000)

    # Selecting with the mouse is not interrupted
    files = pane._list
    blank = QPoint(20, files.viewport().height() - 5)
    QTest.mousePress(files.viewport(), Qt.MouseButton.LeftButton, pos=blank)
    with open(tree / "new.bin", "ab") as file:
        file.write(b"x")
    pause(1500)
    assert files.is_selecting() and size(files) == 100_000
    QTest.mouseRelease(files.viewport(), Qt.MouseButton.LeftButton, pos=blank)
    wait(lambda: size(files) == 100_001)


def test_changes_before_watching_begins(start, tree, monkeypatch):
    read, late = pane_module.read_dir, tree / "late.txt"

    def read_dir(folder, hidden):
        entries = read(folder, hidden)
        if folder == str(tree) and not late.exists():
            late.touch()  # Just after reading
        return entries

    monkeypatch.setattr(pane_module, "read_dir", read_dir)
    window, (pane, _) = open_dock(start(), tree)
    wait(lambda: "late.txt" in names(pane._list))


def test_folder_of_a_pane_disappears(start, tree):
    r = start()
    gone = tree / "gone"
    gone.mkdir()
    _, (pane, _) = open_dock(r, gone, tree)
    wait(pane.is_watching)
    gone.rmdir()
    wait(lambda: pane._error and not pane.is_watching())
    gone.mkdir()
    pane._reload_from_disk()
    wait(lambda: pane.is_watching() and not pane._error)


def test_network_drives_are_not_followed(start, tree, monkeypatch):
    monkeypatch.setattr(repository_module, "is_network", lambda folder: folder.lower().startswith(str(tree).lower()))
    r = start()
    mix = open_mix(r, tree)
    _, (network, local) = open_dock(r, tree, tree.parent)
    wait(lambda: network.is_watching() and local.is_watching() and names(mix._list) == ALL)
    pause(200)  # Changes that were noticed before still show up
    r._set_follow_network(False)
    assert not network.is_watching() and local.is_watching()
    (tree / "new.mp4").write_text("")
    pause(600)
    assert "new.mp4" not in names(mix._list) | names(network._list)
    mix._rescan()
    network._reload_from_disk()
    wait(lambda: "new.mp4" in names(mix._list) and "new.mp4" in names(network._list))
    assert not network.is_watching() and not r.repository._watchers

    (tree / "new2.mp4").write_text("")
    r._set_follow_network(True)  # Catches up
    wait(lambda: "new2.mp4" in names(mix._list) and "new2.mp4" in names(network._list))
    wait(network.is_watching)
    (tree / "new3.mp4").write_text("")
    wait(lambda: "new3.mp4" in names(mix._list) and "new3.mp4" in names(network._list))


def test_address_bar_can_be_hidden(start, tree):
    r = start()
    window, (pane, other) = open_dock(r, tree, tree)
    window.activateWindow()
    pause(50)
    pane._address_action.trigger()
    assert pane._address_bar.isHidden()
    pane._focus_address()  # Shown for as long as it is used
    assert pane._address_bar.isVisible()
    pane._address.setText(str(tree / "sub"))
    QTest.keyClick(pane._address, Qt.Key.Key_Return)
    assert pane._address_bar.isHidden() and pane.folder == str(tree / "sub")
    pane._focus_address()
    pane._address.setText("something")
    QTest.keyClick(pane._address, Qt.Key.Key_Escape)
    assert pane._address_bar.isHidden() and pane._address.text() == pane.folder

    def options():
        window._update_menu()
        return [a.menu() for a in window._pane_menu.actions() if a.menu()]

    # The menu of the window has the options of the active pane, to bring the bar back
    window._activate(window._docks[1])
    assert options() == [other.options]
    window._close_active()
    pause(50)
    assert options() == [pane.options]
    pane.options.actions()[-1].trigger()
    assert pane._address_bar.isVisible()
    pane.options.actions()[-1].trigger()
    window._split(ads.RightDockWidgetArea)
    window._active.widget()._address_action.trigger()

    window.close()
    _, (pane, other) = open_dock(r, name="Dock")
    assert pane._address_bar.isHidden() and not other._address_bar.isHidden()


def test_new_tabs_go_to_the_highlighted_pane(start, tree):
    r = start()
    window, (left, right) = open_dock(r, tree, tree / "sub")
    other, _ = open_dock(r, tree, tree)
    window.activateWindow()
    pause(50)
    first, second = window._docks
    right.setFocus()
    window._new_tab()
    assert len(tabs(second)) == 2 and len(tabs(first)) == 1
    for dock in (first, second):  # Clicking a tab is enough
        click(dock.tabWidget())
        assert dock.widget()._list.hasFocus()
        before = len(tabs(dock))
        window._new_tab()
        assert len(tabs(dock)) == before + 1
        assert window._docks[-1].widget().folder == dock.widget().folder
    assert len(other._docks) == 2

    # Closing a tab goes on with the one that shows up in its place
    click(first.tabWidget())
    window._close_active()
    assert window._active in tabs(window._active) and window._active.isCurrentTab()
    assert window._active.widget().folder == str(tree)


def test_double_click_on_blank_space_adds_a_tab(start, tree):
    r = start()
    window, (left, _) = open_dock(r, tree, tree / "sub")
    dock = window._docks[0]
    window._open_tab(str(tree / "sub"), dock)
    dock.setAsCurrentTab()

    def double_click():
        bar = dock.dockAreaWidget().titleBar()
        pos = QPoint(bar.tabBar().geometry().right() + 20, bar.height() // 2)
        space = bar.childAt(pos)
        QTest.mouseDClick(space, Qt.MouseButton.LeftButton)
        QTest.mouseRelease(space, Qt.MouseButton.LeftButton)  # Not part of mouseDClick
        pause(20)

    double_click()
    assert len(tabs(dock)) == 3 and tabs(dock)[-1] is window._docks[-1] is window._active
    assert window._active.widget().folder == str(tree)
    assert not window._manager.floatingWidgets()

    window.close()  # Restored areas, too
    window, _ = open_dock(r, name="Dock")
    dock = window._docks[0]
    double_click()
    assert len(tabs(dock)) == 4


def test_locked_panes_stay_open(start, tree):
    r = start()
    window, _ = open_dock(r, tree, tree / "sub")
    locked, other = window._docks
    window._activate(locked)
    window._update_menu()
    window._lock_action.trigger()
    window._new_tab()
    tab = window._active
    assert tab.widget() is not locked.widget() and dock_window._is_locked(locked) and not dock_window._is_locked(tab)

    def close_everything_else(*expected):
        pause(50)
        assert window._docks == list(expected)

    window._activate(locked)
    window._close_active()
    click(locked.tabWidget(), Qt.MouseButton.MiddleButton)
    assert not locked.dockAreaWidget().titleBar().button(ads.TitleBarButtonClose).isEnabled()
    close_everything_else(locked, other, tab)
    tab.tabWidget().closeOtherTabsRequested.emit()
    other.dockAreaWidget().closeOtherAreas()
    close_everything_else(locked, other, tab)
    locked.setFloating()
    pause(50)
    window._manager.floatingWidgets()[0].close()
    close_everything_else(locked, other, tab)

    window.close()
    window, _ = open_dock(r, name="Dock")
    assert [dock_window._is_locked(d) for d in window._docks] == [True, False, False]
    window._activate(window._docks[0])
    window._update_menu()
    assert window._lock_action.isChecked()
    window._lock_action.trigger()
    window._close_active()
    pause(50)
    assert len(window._docks) == 2


def test_column_widths_for_all_panes(start, tree):
    r = start()
    window, _ = open_dock(r, tree, tree)
    elsewhere, _ = open_dock(r, tree, tree)
    window._new_tab()
    source, *others = [dock.widget()._list for dock in window._docks]
    sections = range(source._model.columnCount())

    def widths(files):
        return [files.header().sectionSize(i) for i in sections]

    before = widths(elsewhere._docks[0].widget()._list)
    hidden = next(i for i in sections if source.header().isSectionHidden(i))
    others[0].header().setSectionHidden(hidden, False)
    others[1].header().setSectionHidden(1, True)
    kept = others[0].header().sectionSize(hidden)
    source.header().resizeSection(0, 333)
    source.header().resizeSection(1, 77)
    source.header_actions[0].trigger()
    assert [widths(files)[0] for files in others] == [333, 333]
    assert widths(others[0])[1] == 77 and others[0].header().sectionSize(hidden) == kept
    assert others[1].header().isSectionHidden(1)
    others[1].header().setSectionHidden(1, False)
    assert widths(others[1])[1] == 77
    assert all(widths(dock.widget()._list) == before for dock in elsewhere._docks)

    window._activate(window._docks[1])
    others[0].header().resizeSection(0, 222)
    next(a for a in window._pane_menu.actions() if "Widths" in a.text()).trigger()
    assert widths(source)[0] == widths(others[1])[0] == 222


def test_opening_files_and_folders(start, tree, monkeypatch, errors):
    def enter(*names):
        pane._list.clearSelection()
        rows = [i for i in range(pane._list.visible_count()) if pane._list._model.entry(i).name in names]
        for row in rows:
            pane._list.selectionModel().select(pane._list._model.index(row, 0), Flag.Select | Flag.Rows)
        QTest.keyClick(pane._list, Qt.Key.Key_Return)
        return [os.path.basename(path) for path in opened]

    def shown():
        return [os.path.basename(d.widget().folder) for d in tabs(window._docks[0])]

    Flag, opened = QItemSelectionModel.SelectionFlag, []
    monkeypatch.setattr(fileops, "open_path", opened.append)
    files = [f"{i:02}.txt" for i in range(16)]
    for name in files:
        (tree / name).touch()
    for name in ("x", "y"):
        (tree / name).mkdir()
    r = start()
    window, (pane, _) = open_dock(r, tree, tree)
    wait(lambda: pane._list.visible_count() == 20)
    assert enter("a.mp4", "x", "y") == ["a.mp4"] and shown() == ["root", "x", "y"]

    opened.clear()
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Cancel)
    assert enter(*files[:15]) == files[:15]
    opened.clear()
    assert enter(*files) == []  # Asks before opening that many

    def fail(path):
        opened.append(path)
        raise OSError("no program")

    monkeypatch.setattr(fileops, "open_path", fail)
    assert enter(*files[:3]) == files[:1] and errors.pop() == "no program" and not errors
    enter("x")
    assert pane.folder == str(tree / "x") and shown() == ["x", "x", "y"]


def test_context_menu_of_a_pane(start, tree, monkeypatch):
    r = start()
    (tree / "sub2").mkdir()
    window, (pane, _) = open_dock(r, tree, tree)
    shown = []

    class Menu(QMenu):
        def exec(self, _):
            shown.append([a.text() for a in self.actions() if a.isVisible()])

    monkeypatch.setattr(file_actions, "QMenu", Menu)
    files = pane._list
    wait(lambda: files.visible_count() > 0)
    for name in ("sub", "a.mp4"):
        files.select_path(str(tree / name))
        pane._show_menu(files.visualRect(files.currentIndex()).center())
    pane._show_menu(QPoint(5, files.viewport().height() - 5))
    on_folder, on_file, on_blank = shown
    assert on_folder[:2] == ["Open", "Open in New Tab"] and "Open in New Tab" not in on_file
    assert "Copy" in on_file and "Paste" not in on_file and "View" not in on_file
    assert on_blank == ["Paste"]
    button = pane.findChild(pane_module.QToolButton, "paneOptions")
    assert button.menu() is pane.options
    assert button.parentWidget() is pane._status.parentWidget() and button.height() <= button.parentWidget().height()

    files.selectAll()  # Files are left out
    pane._tab_action.trigger()
    opened = [d.widget().folder for d in tabs(window._docks[0])]
    assert opened == [str(tree), str(tree / "sub"), str(tree / "sub2")] and pane.folder == str(tree)
