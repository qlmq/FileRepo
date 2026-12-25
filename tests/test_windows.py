"""What all kinds of windows have in common."""

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox

from filerepo.core.copy_rules import CopyRule
from filerepo.gui import file_actions, file_list, folder_tree, instance_window, theme
from filerepo.gui.copy_menu import CopyMenu
from filerepo.gui.copy_rules_page import CopyRulesPage
from filerepo.gui.dock import window as dock_window
from filerepo.gui.title_bar import TitleBar
from waiting import pause, wait
from windows import ALL, names, open_dock, open_mix, open_settings


def test_every_instance_keeps_its_settings(start, tree):
    r = start()
    videos, other = open_mix(r, tree, name="Videos"), open_mix(r, tree / "sub")
    videos.resize(640, 480)
    videos._list.header().setSortIndicator(1, Qt.SortOrder.DescendingOrder)
    other._exts = ["txt"]
    r.quit()

    r = start()
    assert [i.name for i in r.instances.all()] == ["Mix", "Videos"]
    other, videos = open_mix(r, name="mix"), open_mix(r, name="videos")
    assert (videos.width(), videos.height()) == (640, 480)
    assert videos._list.header().sortIndicatorSection() == 1
    assert other._list.header().sortIndicatorSection() == 0
    assert (videos._folders, other._folders) == ([str(tree)], [str(tree / "sub")])
    wait(lambda: names(videos._list) == ALL and names(other._list) == {"b.txt"})


def test_rename_and_delete_instance(start, tree, monkeypatch):
    r = start()
    window = open_mix(r, tree)
    monkeypatch.setattr(instance_window.QInputDialog, "getText", lambda *_, **__: ("Films", True))
    window._rename()
    assert window.windowTitle() == "Films - FileRepo"
    assert r.instances.find("mix", "films")
    both = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
    answer = QMessageBox.StandardButton.Cancel
    monkeypatch.setattr(QMessageBox, "question", lambda *_: answer)
    window.activateWindow()
    wait(window.isActiveWindow)
    QTest.keyClick(window._list, Qt.Key.Key_Q, both)
    assert r._open_windows() == [window]
    answer = QMessageBox.StandardButton.Yes
    QTest.keyClick(window._list, Qt.Key.Key_Q, both)
    assert r.instances.all() == [] and r._open_windows() == []
    assert list((tree.parent / "home" / "instances").iterdir()) == []


def test_menu_is_in_the_title_bar(start, tree):
    r = start()
    window = open_mix(r, tree, name="Videos")
    assert window.menuWidget() is window._title_bar
    assert [a.text() for a in window.menu_bar.actions()] == ["&Rescan", "&Window"]
    bar = window._title_bar
    for size in (9, 24):
        window._set_fonts({"menus": {"size": size}})
        pause(20)
        right = bar.width()
        for button in reversed(bar._buttons):
            assert button.isVisible() and button.geometry().getRect() == (right - 46, 0, 46, bar.height())
            right -= 46
    assert bar.height() > 30
    window._title_bar.settings.click()
    assert r._settings.isVisible()
    window._title_bar._maximize.click()
    assert window.isMaximized()
    window._title_bar._close.click()
    assert r._open_windows() == []


def test_title_bar_follows_the_height_of_other_windows(start, tree, monkeypatch):
    monkeypatch.setattr(TitleBar, "_standard_height", lambda self: 25 if self._window.isMaximized() else 29)
    window = open_mix(start(), tree)
    bar = window._title_bar
    for change, height in ((window.showNormal, 26), (window.showMaximized, 22), (window.showNormal, 26)):
        change()
        pause(50)
        assert [w.height() for w in (bar, *bar._buttons)] == [height] * 5
        assert bar.menu.fontMetrics().height() < bar.menu.height() < height
        assert bar.menu.y() == height - bar.menu.height() - bar.menu.y()  # The same gap above and below
    theme.choose_fonts({"menus": {"size": 30}})
    assert bar.height() > 26 and bar.menu.fontMetrics().height() < bar.menu.sizeHint().height() <= bar.height()


def test_filter_bar_is_hidden_until_needed(start, tree):
    r = start()
    mix = open_mix(r, tree)
    _, (pane, _) = open_dock(r, tree, tree)
    wait(lambda: names(mix._list) == ALL and names(pane._list) == {"a.mp4", "sub"})
    for window, files in ((mix, mix._list), (pane, pane._list)):
        bar, everything = window._filter, names(files)
        assert bar.isHidden()
        bar.focus()
        assert bar.isVisible()
        bar._text.setText("a.mp4")
        wait(lambda files=files: names(files) == {"a.mp4"})
        QTest.keyClick(bar._text, Qt.Key.Key_Return)
        assert bar.isVisible()  # The filter is still active
        bar._regex.setChecked(True)
        bar._text.setText("(")
        assert theme.current_colors()["error"] in bar._text.styleSheet() and bar._text.toolTip()
        bar._regex.setChecked(False)
        assert not bar._text.styleSheet() and not bar._text.toolTip()
        QTest.keyClick(bar._text, Qt.Key.Key_Escape)
        assert bar.isHidden() and names(files) == everything
    pane._filter.focus()
    pane._filter._text.setText("sub")
    pane.navigate(str(tree / "sub"))
    assert pane._filter.isHidden()


def test_bars_below_the_list(start, tree):
    r = start()
    mix, (_, (pane, *_)) = open_mix(r, tree), open_dock(r, tree)
    for owner, label in ((mix, mix._count), (pane, pane._status)):
        status = label.parentWidget()
        closed = status.geometry()
        owner._filter.focus()
        pause(20)
        assert status.height() == closed.height()
        assert status.grab().toImage().pixelColor(1, 1) == status.palette().window().color()
        assert status.y() == closed.y()  # The filter takes its space from the list
        assert label.mapTo(status, QPoint()).x() == 4
    assert pane._list.rowHeight(0) == pane._status.parentWidget().height()
    assert pane._list.rowHeight(0) <= mix._count.parentWidget().height() < mix._filter.height()


def test_dragging_can_be_turned_off_per_window(start, tree):
    r = start()
    for kind in ("mix", "grid"):
        r.open(kind)
        r.open(kind)
        first, second = r._open_windows()[-2:]
        assert first._list.dragEnabled() and not first._list.acceptDrops()
        first.window_menu.actions()[0].trigger()
        assert not first._list.dragEnabled() and second._list.dragEnabled()
        name = first.instance.name
        first.close()
        pause(20)
        r.open(kind, name)
        window = r._open_windows()[-1]
        assert not window._list.dragEnabled() and not window.window_menu.actions()[0].isChecked()


def test_selecting_several_files_can_be_turned_off_per_window(start, tree):
    def single(files):
        return files.selectionMode() == files.SelectionMode.SingleSelection

    def option(window):
        return next(a for a in window.window_menu.actions() if a.text() == "Select Multiple Files")

    r = start()
    mix, other = open_mix(r, tree), open_mix(r, tree)
    option(mix).trigger()
    assert single(mix._list) and not single(other._list)
    dock, panes = open_dock(r, tree, tree)
    option(dock).trigger()
    dock._new_tab()
    assert len(dock._docks) == 3 and all(single(d.widget()._list) for d in dock._docks)
    mix.close()
    dock.close()
    pause(50)
    mix, (dock, panes) = open_mix(r, name="Mix"), open_dock(r, name="Dock")
    assert single(mix._list) and all(single(pane._list) for pane in panes)
    assert not option(mix).isChecked()


def test_copying_full_paths(start, tree, monkeypatch):
    r = start()
    window, (pane, _) = open_dock(r, tree, tree)
    mix = open_mix(r, tree)
    wait(lambda: pane._list.visible_count() == 2 and names(mix._list) == ALL)
    clipboard = QApplication.clipboard()

    class Menu(QMenu):
        def exec(self, _):
            next(a for a in self.actions() if a.text() == "Copy Full Path").trigger()

    for module in (file_actions, folder_tree, dock_window):
        monkeypatch.setattr(module, "QMenu", Menu)

    def copied():
        result = clipboard.text()
        clipboard.setText("nothing")
        return result.splitlines()

    for files, show, expected in (
        (pane._list, pane._show_menu, {tree / "sub", tree / "a.mp4"}),
        (mix._list, mix._show_menu, {tree / "a.mp4", tree / "sub" / "b.txt", tree / "sub" / "deep" / "c.MP4"}),
    ):
        files.selectAll()
        show(files.visualRect(files._model.index(0, 0)).center())
        assert sorted(copied()) == sorted(map(str, expected))

    menu = window._create_tab_menu(window._docks[0].tabWidget())
    Menu.exec(menu, None)
    assert copied() == [str(tree)]

    # In the tree, the folder under the mouse gets selected first
    folders = mix._tree

    def right_click(item):
        pos = folders.visualItemRect(item).center()
        QTest.mouseClick(folders.viewport(), Qt.MouseButton.RightButton, pos=pos)
        place = folders.viewport().mapToGlobal(pos)
        QApplication.sendEvent(folders.viewport(), QContextMenuEvent(QContextMenuEvent.Reason.Mouse, pos, place))

    right_click(folders._items()[str(tree / "sub").lower()])
    assert copied() == [str(tree / "sub")] and folders.folder() == str(tree / "sub")
    wait(lambda: names(mix._list) == {"b.txt", "c.MP4"})
    right_click(folders.topLevelItem(0))  # "All" is no folder
    assert copied() == ["nothing"] and folders.folder() is None
    wait(lambda: names(mix._list) == ALL)


def test_copying_files_with_the_keyboard(start, tree, tmp_path):
    (tree / "p.png").write_text("")
    r = start()
    dock, (pane, _) = open_dock(r, tree, tree)
    windows = [pane]
    for kind in ("mix", "grid"):
        r.open(kind)
        windows.append(r._open_windows()[-1])
        windows[-1]._set_folders([str(tree)])
    control, shift = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
    clipboard = QApplication.clipboard()
    for number, window in enumerate(windows):  # The keys do the same in all windows
        files = window._list
        wait(lambda files=files: "p.png" in names(files))
        window.window().activateWindow()
        files.setFocus()
        wait(files.hasFocus)
        clipboard.setText("nothing")
        files.clearSelection()
        QTest.keyClick(files, Qt.Key.Key_C, control)
        assert clipboard.text() == "nothing"  # No file is selected
        files.select_path(str(tree / "p.png"))
        QTest.keyClick(files, Qt.Key.Key_C, control | shift)
        assert clipboard.text() == "p.png" and not clipboard.mimeData().hasUrls()
        QTest.keyClick(files, Qt.Key.Key_C, control)
        target = tmp_path / f"target {number}"
        target.mkdir()
        r._operations.paste(dock, str(target))
        wait(lambda target=target: (target / "p.png").exists() and not r._operations.is_busy())
        assert (tree / "p.png").exists()  # Copied, not moved


def test_menus_do_not_pile_up(start, tree, monkeypatch):
    r = start()
    dock, (pane, _) = open_dock(r, tree, tree)
    mix = open_mix(r, tree)
    wait(lambda: pane._list.visible_count() == 2 and names(mix._list) == ALL)

    class Menu(QMenu):
        def exec(self, _):
            pass

    for module in (file_actions, file_list):
        monkeypatch.setattr(module, "QMenu", Menu)
    mix._list.selectAll()
    for window, show in ((dock, pane._show_menu), (mix, mix._show_menu), (mix, mix._list._show_header_menu)):
        show(QPoint(5, 5))
        assert window.findChildren(Menu)
        wait(lambda window=window: not window.findChildren(Menu))


def test_ampersands_in_folder_names(start, tree):
    folder = tree / "R&D"
    folder.mkdir()
    (folder / "a.png").write_text("")
    r = start()
    r.open("grid")
    grid = r._open_windows()[0]
    grid._set_folders([str(folder)])
    wait(lambda: str(folder).lower() in grid._tree._items())
    grid._tree.setCurrentItem(grid._tree._items()[str(folder).lower()])
    assert grid._folder_button.text().endswith("R&&D")
    dock, _ = open_dock(r)
    dock._fill_places()
    assert dock._places.actions()[0].text().endswith("R&&D")


def test_custom_copy(start, tree):
    for name in ("example-1.0.exe", "other-2.5.exe", "x.txt"):
        (tree / name).write_text("")
    r = start()
    dock, (pane, _) = open_dock(r, tree, tree)
    mix = open_mix(r, tree, name="m")
    wait(lambda: pane._list.visible_count() == 5 and mix._list.visible_count() == 6)

    def menu(window):
        result = (pane if window is dock else mix).findChild(CopyMenu)
        result.aboutToShow.emit()
        return {a.text(): a for a in result.actions() if not a.isSeparator()}

    pane._list.select_path(str(tree / "example-1.0.exe"))
    assert list(menu(dock)) == ["Edit Rules..."]
    menu(dock)["Edit Rules..."].trigger()  # Opens the right page
    page = r._settings._pages.currentWidget()
    assert isinstance(page, CopyRulesPage) and page._sample.text() == "example-1.0.exe"
    row = page._rows[0]
    row.name.setText("Version")
    row.pattern.setText(r"-([0-9.]+")
    assert row._result.text() == "Error" and len(menu(dock)) == 2
    row.pattern.setText(r"-([0-9.]+)")
    assert row._result.text() == "1.0"
    page.add(CopyRule("", r"^\w+"))

    assert list(menu(dock)) == ["Version:  1.0", "example", "Edit Rules..."]
    page.add(CopyRule("", "nothing"))  # Adds no separator either
    menu(dock)
    separators = [a.isSeparator() for a in pane.findChild(CopyMenu).actions()]
    assert separators == [False, True, False, True, False]  # Between the rules
    menu(dock)["Version:  1.0"].trigger()
    assert QApplication.clipboard().text() == "1.0"
    pane._list.selectAll()
    menu(dock)["Version:  1.0 and 1 more"].trigger()
    assert QApplication.clipboard().text().splitlines() == ["1.0", "2.5"]

    (tree / "folder 1.2").mkdir()
    wait(lambda: pane._list.visible_count() == 6)
    pane._list.select_path(str(tree / "folder 1.2"))
    menu(dock)["Edit Rules..."].trigger()  # With the selected file or folder to try the rules on
    page = r._settings._pages.currentWidget()
    assert page._sample.text() == "folder 1.2"
    row = page.add(CopyRule("", r"\d.*"))
    assert row._result.text() == "1.2"
    row.remove.click()

    # The menu belongs to "Copy Name", which still copies the names
    pane._list.select_path(str(tree / "example-1.0.exe"))
    submenu, clipboard = pane.findChild(CopyMenu), QApplication.clipboard()
    item = submenu._action
    r._settings.close()

    def use(how):
        """Open the context menu, use it and return what it copied."""
        clipboard.setText("nothing")

        def act():
            context = QApplication.activePopupWidget()
            how(context, context.actionGeometry(item).center())

        QTimer.singleShot(50, act)
        pane._show_menu(pane._list.visualRect(pane._list.currentIndex()).center())
        assert QApplication.activePopupWidget() is None and not submenu.isVisible()
        return clipboard.text()

    def click_item(context, pos):
        QTest.mouseClick(context, Qt.MouseButton.LeftButton, pos=pos)

    def click_with_open_submenu(context, pos):
        context.setActiveAction(item)
        wait(submenu.isVisible)
        QTest.mouseClick(context, Qt.MouseButton.LeftButton, pos=pos)

    def press_enter(context, _):
        while context.activeAction() != item:
            QTest.keyClick(context, Qt.Key.Key_Down)
        QTest.keyClick(context, Qt.Key.Key_Return)

    def click_part(context, _):
        context.setActiveAction(item)
        wait(submenu.isVisible)
        QTest.mouseClick(submenu, Qt.MouseButton.LeftButton, pos=submenu.actionGeometry(submenu.actions()[0]).center())

    for how in (click_item, click_with_open_submenu, press_enter):
        assert use(how) == "example-1.0.exe"
    assert use(click_part) == "1.0"
    clipboard.setText("nothing")
    dock.activateWindow()
    pane._list.setFocus()
    wait(pane._list.hasFocus)
    QTest.keyClick(pane._list, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert clipboard.text() == "example-1.0.exe"

    # Every window has its own rules, and keeps them
    mix._list.selectAll()
    assert list(menu(mix)) == ["Edit Rules..."]
    _, pages = open_settings(r, mix)
    pages["Custom Copy"].add(CopyRule("A", "nothing"))
    assert not menu(mix)["No rule matches"].isEnabled()
    mix.close()
    assert open_mix(r, name="m")._copy_rules == [CopyRule("A", "nothing")]
    _, pages = open_settings(r, dock)
    page = pages["Custom Copy"]
    assert [(row.up.isEnabled(), row.down.isEnabled()) for row in page._rows] == [(0, 1), (1, 1), (1, 0)]
    page._rows[0].down.click()
    page._rows[2].up.click()
    assert [rule.name or rule.pattern for rule in dock._copy_rules] == [r"^\w+", "nothing", "Version"]
    assert [page._layout.itemAt(i).widget() for i in range(3)] == page._rows
    page._rows[2].remove.click()
    assert dock._copy_rules == [CopyRule("", r"^\w+"), CopyRule("", "nothing")]
