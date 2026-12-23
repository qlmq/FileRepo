"""Drives the resident process and its windows on an invisible screen."""

import gc
import os
import shutil
import sys

import PySide6QtAds as ads
import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QColor, QContextMenuEvent, QDragEnterEvent, QDragMoveEvent, QDropEvent, QIcon, QImage, QPalette, QShowEvent,
)
from PySide6.QtNetwork import QLocalSocket
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QMessageBox

from filerepo.core import fileops, settings
from filerepo.core import repository as repository_module
from filerepo.core.copy_rules import CopyRule
from filerepo.core.listing import Column
from filerepo.gui import app as app_module
from filerepo.gui import (
    collection_window, colors_page, file_list, folder_tree, icon_files, instance_window, operations, resident,
    settings_dialog, symbols, theme,
)
from filerepo.gui.copy_menu import CopyMenu, CopyRulesPage
from filerepo.gui.dock import pane as pane_module
from filerepo.gui.dock import window as dock_window
from filerepo.gui.dock.pane import ViewMode
from filerepo.gui.fonts_page import FontsPage
from filerepo.gui.title_bar import TitleBar
from waiting import pause, wait


@pytest.fixture
def start(qt_app, monkeypatch, tmp_path):
    monkeypatch.setenv("FILEREPO_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(repository_module, "_SETTLE", 0.05)
    monkeypatch.setattr(collection_window.CollectionWindow, "first_shown", lambda self: None)  # Opens the settings
    perform = fileops._perform  # Window IDs of the invisible screen mean nothing to Windows
    monkeypatch.setattr(fileops, "_perform", lambda queue, flags, hwnd: perform(queue, flags, 0))
    for name in ("question", "warning"):
        monkeypatch.setattr(QMessageBox, name, lambda *_: QMessageBox.StandardButton.Yes)

    def unexpected(_parent, message, detail=""):
        raise AssertionError(f"{message} {detail}")

    for module in (app_module, instance_window, operations, resident, collection_window, settings_dialog):
        monkeypatch.setattr(module, "show_error", unexpected)

    running = []

    def start_():
        running.append(resident.Resident(qt_app))
        return running[-1]

    monkeypatch.setattr(qt_app, "quit", lambda: None, raising=False)
    yield start_
    for r in running:
        r.quit()
    pause(50)
    QApplication.clipboard().clear()  # Qt's invisible screen crashes at exit if files are left there


def open_mix(r, *folders, name=None):
    r.open("mix", name)
    window = list(r._windows.values())[-1]
    if folders:
        window._folders = [str(f) for f in folders]
        window._register_folders()
        window._reload()
    return window


def open_dock(r, *folders, name=None):
    r.open("dock", name)
    window = list(r._windows.values())[-1]
    panes = [d.widget() for d in window._docks]
    for pane, folder in zip(panes, folders):
        pane.navigate(str(folder))
    return window, panes


def names(files):
    return {files._model.entry(row).name for row in range(files.visible_count())}


ALL = {"a.mp4", "b.txt", "c.MP4"}


def test_mix_windows_are_independent(start, tree):
    r = start()
    first = open_mix(r, tree)
    second = open_mix(r, tree / "sub")
    wait(lambda: names(first._list) == ALL and names(second._list) == {"b.txt", "c.MP4"})
    assert r.repository.roots() == [str(tree)]

    (tree / "sub" / "new.mp4").write_text("")
    wait(lambda: "new.mp4" in names(first._list) and "new.mp4" in names(second._list))
    second._exts = ["mp4"]
    second._reload()
    wait(lambda: names(second._list) == {"c.MP4", "new.mp4"})
    assert names(first._list) == ALL | {"new.mp4"}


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


def test_opening_without_a_name(start):
    r = start()
    first = open_mix(r)
    second = open_mix(r)
    assert first.instance.name == "Mix" and second.instance.name == "Mix 2"
    first.close()
    r.open("mix")  # A new one, even though "Mix" is closed
    assert {w.instance.name for w in r._open_windows()} == {"Mix 2", "Mix 3"}
    r.open("mix", "Mix 2")  # Already open: only brought to the front
    assert len(r._open_windows()) == 2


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


def test_clean_up_keeps_what_closed_windows_use(start, tree, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    r = start()
    window = open_mix(r, tree, other)
    wait(lambda: len(r.repository.roots()) == 2)
    window._folders = [str(tree / "sub")]
    window.close()
    r.clean_up()
    wait(lambda: r.repository.roots() == [str(tree / "sub")])
    assert {e.name for e in r.repository.files()} == {"b.txt", "c.MP4"}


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


def test_tree_starts_with_the_first_level(start, tree, tmp_path):
    other = tmp_path / "other"
    (other / "inner" / "deep").mkdir(parents=True)
    (other / "inner" / "deep" / "d.txt").write_text("")
    r = start()
    mix = open_mix(r)
    wait(lambda: mix._tree.topLevelItemCount() == 1)  # Only "All": nothing is scanned yet

    def expanded():
        return {path for path, item in mix._tree._items().items() if item.isExpanded()}

    def show(*folders):
        mix._folders = [str(f) for f in folders]
        mix._register_folders()
        mix._reload()

    show(tree)
    wait(lambda: names(mix._list) == ALL)
    assert expanded() == {str(tree).lower()}

    # What the user collapsed stays collapsed, also when another folder is added
    mix._tree._items()[str(tree).lower()].setExpanded(False)
    show(tree, other)
    wait(lambda: names(mix._list) == ALL | {"d.txt"})
    assert expanded() == {str(other).lower()}


def test_selected_tree_folder_disappears(start, tree, tmp_path):
    r = start()
    mix = open_mix(r, tree)
    wait(lambda: names(mix._list) == ALL)
    item = mix._tree._items()[str(tree / "sub").lower()]
    mix._tree.setCurrentItem(item)
    wait(lambda: names(mix._list) == {"b.txt", "c.MP4"})
    shutil.move(tree / "sub", tmp_path / "away")
    wait(lambda: mix._tree.folder() is None and names(mix._list) == {"a.mp4"})


def test_click_on_blank_space_of_the_tree_shows_all(start, tree):
    r = start()
    mix = open_mix(r, tree)
    wait(lambda: names(mix._list) == ALL)
    folders = mix._tree
    folders.setCurrentItem(folders._items()[str(tree / "sub").lower()])
    wait(lambda: names(mix._list) == {"b.txt", "c.MP4"})
    blank = QPoint(20, folders.viewport().height() - 5)
    assert folders.itemAt(blank) is None
    QTest.mouseClick(folders.viewport(), Qt.MouseButton.RightButton, pos=blank)
    assert folders.folder() == str(tree / "sub")
    QTest.mouseClick(folders.viewport(), Qt.MouseButton.LeftButton, pos=blank)
    assert folders.currentItem() is folders.topLevelItem(0) and folders.currentItem().isSelected()
    wait(lambda: names(mix._list) == ALL)


def test_subfolders_of_the_selected_folder(start, tree):
    r = start()
    mix = open_mix(r, tree, name="m")
    wait(lambda: names(mix._list) == ALL)
    button = mix._subfolders_button
    assert button.isChecked() and not button.isEnabled()
    mix._tree.setCurrentItem(mix._tree._items()[str(tree / "sub").lower()])
    wait(lambda: names(mix._list) == {"b.txt", "c.MP4"})
    assert button.isEnabled() and button.height() <= button.parentWidget().height()
    click(button)
    wait(lambda: names(mix._list) == {"b.txt"})
    mix._tree.setCurrentItem(mix._tree.topLevelItem(0))
    wait(lambda: names(mix._list) == ALL)
    assert not button.isEnabled()

    mix.close()
    again = open_mix(r, name="m")
    assert not again._subfolders_button.isChecked()
    wait(lambda: names(again._list) == ALL)
    again._tree.setCurrentItem(again._tree._items()[str(tree).lower()])
    wait(lambda: names(again._list) == {"a.mp4"})


def open_settings(r, window=None):
    r.show_settings(window)
    dialog = r._settings
    pages = [dialog._pages.widget(i) for i in range(dialog._pages.count())]
    return dialog, {page.windowTitle(): page for page in pages}


def test_contents_page_changes_its_window(start, tree):
    r = start()
    window, other = open_mix(r), open_mix(r, tree)
    _, pages = open_settings(r, window)
    pages["Contents"].add(str(tree))
    wait(lambda: names(window._list) == ALL)
    pages["Contents"]._exts_edit.setText("*.TXT, .mkv")
    pages["Contents"]._exts_edit.editingFinished.emit()
    wait(lambda: names(window._list) == {"b.txt"})
    assert window._exts == ["txt", "mkv"] and names(other._list) == ALL
    pages["Contents"]._list.selectAll()
    pages["Contents"]._remove()
    wait(lambda: names(window._list) == set())
    assert window.instance.folders == []


def test_changing_the_order_of_the_folders(start, tree, monkeypatch):
    folders = [tree / name for name in "cab"]
    for folder in folders:
        folder.mkdir()
        (folder / "x.txt").write_text("")
    r = start()
    window = open_mix(r, *folders, name="m")

    def shown():
        items = (window._tree.topLevelItem(i) for i in range(1, window._tree.topLevelItemCount()))
        return [os.path.basename(i.text(0)) for i in items]

    wait(lambda: shown() == ["c", "a", "b"])
    _, pages = open_settings(r, window)
    page = pages["Contents"]
    files = page._list
    changes = []
    page.folders_changed.connect(changes.append)
    monkeypatch.setattr(type(files), "_is_own", lambda self, event: True)  # There is no real drag

    def drag(sources, target, offset):
        """Drop the rows on a place in the row target, offset pixels from its middle. None: below all rows."""
        files.clearSelection()
        for row in sources:
            files.item(row).setSelected(True)
        mime = files.model().mimeData(files.selectedIndexes())
        rect = files.visualItemRect(files.item(files.count() - 1 if target is None else target))
        pos = QPointF(rect.center() + QPoint(0, offset + (rect.height() * 2 if target is None else 0)))
        rest = (files.supportedDropActions(), mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        for kind in (QDragEnterEvent, QDragMoveEvent, QDropEvent):
            event = kind(pos, *rest)
            QApplication.sendEvent(files.viewport(), event)
            assert event.isAccepted()
        assert event.dropAction() != Qt.DropAction.MoveAction  # Or Qt would remove the rows
        assert len(files.selectedItems()) == len(sources)
        return "".join(os.path.basename(f) for f in page.folders())

    assert drag([0], 2, 5) == "abc"
    assert changes == [[str(tree / name) for name in "abc"]] == [window.instance.folders]
    wait(lambda: shown() == ["a", "b", "c"])
    assert drag([2], 0, -5) == "cab"
    assert drag([0], 1, 2) == "acb"  # Not on a folder, but next to it
    assert drag([0, 1], None, 0) == "bac"
    assert drag([0, 2], 1, -5) == "bca"
    changes.clear()
    assert drag([1], 1, 5) == drag([1], 0, 5) == "bca" and not changes
    wait(lambda: shown() == ["b", "c", "a"])


def test_dropping_folders_on_the_contents_page(start, tree):
    r = start()
    window = open_mix(r, tree / "sub" / "deep")
    _, pages = open_settings(r, window)
    page = pages["Contents"]
    changes = []
    page.folders_changed.connect(changes.append)

    def drop(*dropped):
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(p)) for p in dropped])
        actions = Qt.DropAction.CopyAction | Qt.DropAction.MoveAction
        rest = (actions, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        enter = QDragEnterEvent(QPointF(5, 5), *rest)
        QApplication.sendEvent(page._list.viewport(), enter)
        if enter.isAccepted():
            event = QDropEvent(QPointF(5, 5), *rest)
            QApplication.sendEvent(page._list.viewport(), event)
            assert event.dropAction() == Qt.DropAction.CopyAction  # Or the source might delete the folders
        return enter.isAccepted()

    assert not drop(tree / "a.mp4") and not changes
    (tree / "other").mkdir()
    assert drop(tree / "a.mp4", tree / "sub", tree / "sub" / "deep", tree / "other")
    assert changes == [[str(tree / "sub" / "deep"), str(tree / "sub"), str(tree / "other")]]
    wait(lambda: names(window._list) == {"b.txt", "c.MP4"})


def test_icon_of_a_window(start, tree, tmp_path, monkeypatch):
    def center(icon, size=16):
        return icon.pixmap(size, size).toImage().pixelColor(size // 2, size // 2).name()

    picture = tmp_path / "wide.png"
    image = QImage(400, 200, QImage.Format.Format_RGB32)
    image.fill(QColor("#ff0000"))
    image.save(str(picture))
    r = start()
    window, other = open_mix(r, name="m"), open_mix(r)
    default = center(window.windowIcon())
    _, pages = open_settings(r, window)
    page = pages["Icon"]
    assert not page._reset.isEnabled()

    page.set(str(picture))
    picture.unlink()  # A copy was made
    title = window._title_bar._icon.pixmap().toImage()
    assert title.pixelColor(8, 8).name() == "#ff0000" and title.pixelColor(8, 1).alpha() == 0  # Not distorted
    assert center(QIcon(page._large.pixmap()), 48) == "#ff0000" and page._reset.isEnabled()
    assert center(other.windowIcon()) == default

    def in_tray(name):
        r._fill_menu()
        act = next(a for a in r._menu.actions() if a.text().startswith(name))
        return center(act.icon()), act.isChecked()

    assert in_tray("m") == ("#ff0000", True) and in_tray(other.instance.name) == (default, True)

    errors = []
    monkeypatch.setattr(app_module, "show_error", lambda _, message, detail="": errors.append(message))
    page.set(str(tree / "a.mp4"))
    assert len(errors) == 1 and center(window.windowIcon()) == "#ff0000"

    window.close()
    pause(20)
    assert in_tray("m") == ("#ff0000", False)
    window = open_mix(r, name="m")
    assert center(window.windowIcon()) == "#ff0000"
    _, pages = open_settings(r, window)
    pages["Icon"].set(None)
    assert center(window.windowIcon()) == default and not pages["Icon"]._reset.isEnabled()


def test_icons_have_several_sizes(qt_app, tmp_path):
    def images(*sizes):
        for size in sizes:
            image = QImage(size, size, QImage.Format.Format_ARGB32)
            image.fill(QColor(size, 0, 0))
            yield image

    source, target = tmp_path / "a.ico", tmp_path / "b.ico"
    icon_files.save(source, images(16, 48))
    assert icon_files.convert(str(source), target)
    result = {i.width(): i.pixelColor(5, 5).red() for i in icon_files._read(str(target))}
    assert result == {16: 16, 20: 48, 24: 48, 32: 48, 40: 48, 48: 48}  # The best one for each size
    assert icon_files.load(tmp_path / "missing.ico").isNull()
    (tmp_path / "c.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>')
    assert icon_files.convert(str(tmp_path / "c.svg"), target)
    assert max(i.width() for i in icon_files._read(str(target))) == 256


def test_index_page(start, tree, tmp_path):
    (tmp_path / "other").mkdir()
    r = start()
    window = open_mix(r, tree, tmp_path / "other", name="Videos")
    wait(lambda: len(r.repository.roots()) == 2 and not r.repository.scanning())
    dialog, pages = open_settings(r)
    assert list(pages) == ["General", "Colors", "Fonts", "Index", "Thumbnails"]
    dialog._pages.setCurrentWidget(pages["Index"])

    def rows():
        items = [pages["Index"]._tree.topLevelItem(i) for i in range(pages["Index"]._tree.topLevelItemCount())]
        return [[item.text(column) for column in range(4)] for item in items]

    wait(lambda: rows() == [[str(tmp_path / "other"), "0", "Videos", "OK"], [str(tree), "3", "Videos", "OK"]])
    window._set_folders([str(tree)])
    r.clean_up()
    wait(lambda: rows() == [[str(tree), "3", "Videos", "OK"]])


def test_settings_close_with_their_window(start, tree):
    r = start()
    window = open_mix(r, tree)
    open_settings(r, window)
    window.close()
    wait(lambda: r._settings is None)
    r._notify_state()


def test_accent_color(start, qt_app):
    r = start()
    _, pages = open_settings(r)
    picker = pages["Colors"].findChild(colors_page.AccentPicker)
    default = qt_app.palette().accent().color().name()
    picker._set("#2f6fd0")
    assert settings.get("accent") == "#2f6fd0" and not picker._custom.isChecked()
    assert qt_app.palette().accent().color().name() == "#2f6fd0" in qt_app.styleSheet()
    picker._set("")
    assert qt_app.palette().accent().color().name() == default


def test_colors_follow_windows(start, tree, qt_app, monkeypatch):
    r = start()
    window, _ = open_dock(r, tree)
    for dark in (True, False, True):
        monkeypatch.setattr(theme, "is_dark", lambda: dark)
        qt_app.styleHints().colorSchemeChanged.emit(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)
        pause(20)
        assert (qt_app.palette().base().color().lightness() < 128) == dark
        assert not window._manager.styleSheet()  # Only ours is used
    monkeypatch.setattr(theme, "_windows_accent", lambda: QColor("#2e7d32"))
    qt_app.applicationStateChanged.emit(Qt.ApplicationState.ApplicationActive)
    assert qt_app.palette().accent().color().name() == "#2e7d32"
    monkeypatch.undo()
    theme.update()


def test_any_accent_color_is_readable():
    for dark in (False, True):
        for name in (*theme.PRESETS, "#ffe000", "#ffffff", "#000000", "#808080"):
            colors = {k: QColor(v) for k, v in theme._colors(QColor(name), dark, {}).items()}
            assert theme._contrast(colors["accent"], colors["base"]) >= 3
            assert theme._contrast(colors["selection"], colors["base"]) >= 1.5
            assert theme._contrast(colors["selection_text"], colors["selection"]) >= 4.5
            assert theme._contrast(colors["error_text"], colors["error"]) >= 4.5


def test_choosing_colors(start, qt_app, monkeypatch):
    r = start()
    _, pages = open_settings(r)
    page, palette = pages["Colors"], qt_app.palette
    color, automatic = page._buttons["selection"]
    before = palette().highlight().color().name()
    assert automatic.isChecked() and color.text() == before and not page._reset.isEnabled()

    monkeypatch.setattr(colors_page.QColorDialog, "getColor", lambda *_: QColor("#203040"))
    color.click()
    assert palette().highlight().color().name() == "#203040" == color.text() and not automatic.isChecked()
    assert palette().highlightedText().color().name() == "#ffffff"
    page._buttons["base"][0].click()  # Dark lists in the light mode
    assert palette().base().color().name() == "#203040" in qt_app.styleSheet()

    monkeypatch.setattr(theme, "is_dark", lambda: not light)
    for light in (False, True):  # Each has its own
        qt_app.styleHints().colorSchemeChanged.emit(Qt.ColorScheme.Light if light else Qt.ColorScheme.Dark)
        assert (palette().highlight().color().name() == "#203040") == light == (not automatic.isChecked())

    automatic.click()
    assert automatic.isChecked() and theme.chosen_colors() == {"base": "#203040"}
    page._reset.click()
    assert palette().highlight().color().name() == before and theme.chosen_colors() == {}
    assert all(automatic.isChecked() for _, automatic in page._buttons.values())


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


def test_tray_shows_the_windows_open_last_time(start, monkeypatch):
    monkeypatch.setattr(resident, "_REMEMBER_MS", 50)
    r = start()
    r.restore_windows()  # The very first start
    assert [w.instance.name for w in r._open_windows()] == ["Dock"]
    r._open_windows()[0].close()
    r.quit()
    pause(200)

    r = start()
    r.restore_windows()  # Only then
    assert r._open_windows() == []
    r.instances.delete(r.instances.find("dock", "Dock"))
    open_mix(r, name="Closed").close()
    open_mix(r, name="Deleted")
    open_mix(r, name="Videos")
    open_dock(r)
    r.quit()
    pause(200)  # Closing them on exit must not be recorded

    r = start()
    r.instances.delete(r.instances.find("mix", "deleted"))
    r.restore_windows()
    assert [w.instance.name for w in r._open_windows()] == ["Videos", "Dock"]

    # Without a regular exit, too
    r._open_windows()[0].close()
    dock = r._open_windows()[0].instance.id
    wait(lambda: settings.get("open_windows") == [dock])


def test_closing_can_delete_the_instance(start, qt_app):
    settings.put("on_close", "delete")
    r = start()
    first, second, third = (open_mix(r, name=name) for name in ("First", "Second", "Third"))
    first.close()
    wait(lambda: [i.name for i in r.instances.all()] == ["Second", "Third"])
    r._session_ending()  # Windows closes everything when the user signs out
    second.close()
    pause(100)
    assert [i.name for i in r.instances.all()] == ["Second", "Third"]
    r.quit()
    pause(100)
    assert [i.name for i in start().instances.all()] == ["Second", "Third"]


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


def click(widget, button=Qt.MouseButton.LeftButton):
    QTest.mouseClick(widget, button, pos=QPoint(10, 5))
    pause(20)


def tabs(dock):
    """The panes in the same area as dock, from left to right."""
    return dock.dockAreaWidget().dockWidgets()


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


def test_grid_window(start, tree):
    for path in (tree / "a.png", tree / "sub" / "b.png"):
        image = QImage(60, 40, QImage.Format.Format_RGB32)
        image.fill(0)
        image.save(str(path))
    r = start()
    r.open("grid")
    window = r._open_windows()[0]
    window._set_folders([str(tree)])
    wait(lambda: names(window._list) == {"a.mp4", "c.MP4", "a.png", "b.png"})  # No text files
    window._set_exts(["png", "txt"])
    wait(lambda: names(window._list) == {"b.txt", "a.png", "b.png"})
    assert window._folder_button.text() == "All"

    window._choose_folder()
    assert window._popup.isVisible()
    sub = window._tree._items()[str(tree / "sub").lower()]
    window._tree.setCurrentItem(sub)
    window._tree.itemClicked.emit(sub, 0)
    assert not window._popup.isVisible() and window._folder_button.text() == "sub"
    wait(lambda: names(window._list) == {"b.txt", "b.png"})

    window._list.sort(Column.SIZE, True)
    window._list.set_layout(120, False)
    window.close()
    r.open("grid", "Grid")
    grid = r._open_windows()[0]._list
    assert (grid.sorting, grid.thumbnail_width, grid.shows_names) == ((Column.SIZE, True), 120, False)


def test_thumbnails_follow_the_files(start, tree, monkeypatch):
    monkeypatch.setattr(QMessageBox, "information", lambda *_: None)
    image = QImage(60, 40, QImage.Format.Format_RGB32)
    image.fill(0)
    for name in ("a.png", "b.png"):
        image.save(str(tree / name))
    r = start()
    r.open("grid")
    window, store = r._open_windows()[0], r._thumbnails.store
    window._set_folders([str(tree)])
    wait(lambda: store.usage()[0] == 2)
    assert r._operations.rename(window, str(tree / "a.png"), "c.png")
    (tree / "b.png").unlink()
    wait(lambda: names(window._list) == {"a.mp4", "c.MP4", "c.png"})
    assert store.usage()[0] == 2  # Kept, not made again
    r.clean_up()
    wait(lambda: store.usage()[0] == 1)

    _, pages = open_settings(r)
    page = pages["Thumbnails"]
    page._size.setCurrentIndex(page._size.findData(512))
    page._set_size()
    renamed = next(e for e in window._list.entries() if e.name == "c.png")
    wait(lambda: store.get(renamed, 512))
    page._usage.clear()
    page._clear()
    wait(page._usage.text)  # Shown again when they are gone
    wait(lambda: store.get(renamed, 512))  # The window still needs it
    assert settings.get("thumbnail_size") == 512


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


def test_symbols_follow_the_colors(qt_app):
    icon = symbols.icon(symbols.DELETE)
    gc.collect()
    for mode in (QIcon.Mode.Normal, QIcon.Mode.Disabled):
        image = QIcon(icon).pixmap(QSize(32, 32), mode).toImage()
        drawn = max((image.pixelColor(x, y) for x in range(32) for y in range(32)), key=QColor.alpha)
        assert drawn.alpha() > 200
        group = QPalette.ColorGroup.Disabled if mode is QIcon.Mode.Disabled else QPalette.ColorGroup.Active
        wanted = qt_app.palette().color(group, QPalette.ColorRole.Text)
        assert abs(drawn.lightness() - wanted.lightness()) < 20


def test_context_menu_of_a_pane(start, tree, monkeypatch):
    r = start()
    (tree / "sub2").mkdir()
    window, (pane, _) = open_dock(r, tree, tree)
    shown = []

    class Menu(pane_module.QMenu):
        def exec(self, _):
            shown.append([a.text() for a in self.actions() if a.isVisible()])

    monkeypatch.setattr(pane_module, "QMenu", Menu)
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


def test_copying_full_paths(start, tree, monkeypatch):
    r = start()
    window, (pane, _) = open_dock(r, tree, tree)
    mix = open_mix(r, tree)
    wait(lambda: pane._list.visible_count() == 2 and names(mix._list) == ALL)
    clipboard = QApplication.clipboard()

    class Menu(QMenu):
        def exec(self, _):
            next(a for a in self.actions() if a.text() == "Copy Full Path").trigger()

    for module in (pane_module, collection_window, folder_tree, dock_window):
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
    window, (pane, _) = open_dock(r, tree, tree)
    mix = open_mix(r, tree)
    wait(lambda: pane._list.visible_count() == 2 and names(mix._list) == ALL)

    class Menu(QMenu):
        def exec(self, _):
            pass

    for module in (pane_module, collection_window, file_list):
        monkeypatch.setattr(module, "QMenu", Menu)
    mix._list.selectAll()
    for owner, show in ((pane, pane._show_menu), (mix, mix._show_menu), (mix._list, mix._list._show_header_menu)):
        show(QPoint(5, 5))
        assert owner.findChildren(Menu)
        wait(lambda owner=owner: not owner.findChildren(Menu))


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


def test_requests_from_other_processes(start, monkeypatch):
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *error: errors.append(error))
    r = start()
    socket = QLocalSocket()
    socket.connectToServer(resident._server_name())
    assert socket.waitForConnected(2000)
    for nonsense in (b"garbage", b"5", b"[[], null]", b'["other", null]', b"[1, 2, 3]"):
        socket.write(nonsense + b"\n")
        socket.flush()
        pause(20)
    assert not errors and not r._open_windows() and not socket.bytesAvailable()
    socket.write(b'["mix", "Videos"]\n')
    wait(lambda: socket.bytesAvailable())
    assert socket.readAll().data() == b"ok\n"
    assert [w.instance.name for w in r._open_windows()] == ["Videos"]


def test_starting_again_shows_the_window_used_last(start):
    def start_again():
        socket = QLocalSocket()
        socket.connectToServer(resident._server_name())
        assert socket.waitForConnected(2000)
        socket.write(b"[null, null]\n")
        wait(lambda: socket.bytesAvailable())
        assert socket.readAll().data() == b"ok\n"

    def use(window):
        window.activateWindow()
        wait(window.isActiveWindow)

    def opened():
        return [w.instance.name for w in r._open_windows()]

    r = start()
    start_again()
    assert opened() == ["Dock"]
    dock, first, second = r._open_windows()[0], open_mix(r, name="1"), open_mix(r, name="2")
    for window in (second, dock, first):
        use(window)
    first.showMinimized()
    start_again()
    assert len(opened()) == 3 and not first.isMinimized()  # Only brought to the front
    use(first)
    for window in (second, first, dock):  # The order of closing does not matter
        window.save()
    use(second)
    r.quit()
    pause(100)

    r = start()  # It is remembered, although no setting of the window has changed
    start_again()
    assert opened() == ["2"]


def test_restarting(start, monkeypatch):
    messages = []
    r = start()
    r.open("mix", "Videos")
    with monkeypatch.context() as patch:
        patch.setattr(resident, "show_error", lambda _, message: messages.append(message))
        patch.setattr(r._operations, "is_busy", lambda: True)
        r.restart()
    assert messages and not r.restarting and len(r._open_windows()) == 1
    next(a for a in r._menu.actions() if a.text() == "Restart FileRepo").trigger()
    assert r.restarting and not r._open_windows()

    r = start()
    assert not r.restarting
    r.restore_windows()
    assert [w.instance.name for w in r._open_windows()] == ["Videos"]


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


def test_tab_under_the_mouse_is_highlighted(start, tree):
    r = start()
    window, _ = open_dock(r, tree, tree)
    window.activateWindow()
    first = window._docks[0]
    window._open_tab(str(tree), first)
    window._activate(first)
    pause(50)
    tab = next(d for d in window._docks if d not in (first, window._docks[1])).tabWidget()

    def background(widget):
        return widget.grab().toImage().pixelColor(4, widget.height() // 2).name()

    hover = QColor(theme.current_colors()["hover"]).name()
    active = background(first.tabWidget())
    plain = background(tab)
    assert hover not in (plain, active)
    QTest.mouseMove(tab, tab.rect().center())
    wait(lambda: background(tab) == hover)
    QTest.mouseMove(first.tabWidget(), first.tabWidget().rect().center())
    wait(lambda: background(tab) == plain)
    assert background(first.tabWidget()) == active  # Already stands out


def test_fonts(start, tree):
    r = start()
    mix, (dock, (pane, *_)) = open_mix(r, tree), open_dock(r, tree)
    files, tab = pane._list, dock._docks[0].tabWidget().findChild(QLabel, "dockWidgetTabLabel")
    wait(lambda: files.visible_count() and mix._list.visible_count())
    plain, row = files.font(), files.rowHeight(0)

    def sizes(*widgets):
        return [w.font().pointSizeF() for w in widgets]

    theme.choose_fonts({"all": {"size": 12}, "list": {"size": 20, "bold": True}})
    assert sizes(files, mix._list, files.header(), tab, pane._address, mix._tree) == [20, 20, 12, 12, 12, 12]
    assert files.font().bold() and not tab.font().bold() and files.font().family() == plain.family()
    assert files.rowHeight(0) == files.fontMetrics().height() + 2 == files.header().height() > row

    # The window comes first, with all of its settings
    dock._set_fonts({"all": {"size": 8}, "header": {"size": 24}})
    assert sizes(files, files.header(), tab, mix._list) == [8, 24, 8, 20]
    assert files.font().bold() and files.header().height() > files.rowHeight(0)
    menu = QMenu(pane)
    menu.ensurePolished()
    assert sizes(menu) == [8]
    dock.close()
    dock, (pane, *_) = open_dock(r, name="Dock")
    assert sizes(pane._list, pane._list.header()) == [8, 24]

    theme.choose_fonts({})
    dock._set_fonts({})
    assert pane._list.font() == mix._list.font() == plain and pane._list.rowHeight(0) == row


def test_fonts_page(start, tree):
    r = start()
    window = open_mix(r, tree)
    r.show_settings(window)
    own, app = sorted(r._settings.findChildren(FontsPage), key=lambda page: not page._window)
    assert ("grid", "size") in app._boxes and ("grid", "size") not in own._boxes

    def choose(page, part, key, value):
        box = page._boxes[part, key]
        box.setCurrentIndex(box.findData(value) if value else 0)
        box.activated.emit(box.currentIndex())

    def default(page, part):
        return page._boxes[part, "size"].itemText(0)

    choose(app, "all", "size", 11)
    assert default(app, "list") == "Default (11 pt)" != default(app, "all")
    own.showEvent(QShowEvent())
    assert default(own, "all") == default(own, "list") == "Default (11 pt)"
    choose(own, "all", "size", 14)
    assert default(own, "list") == "Default (14 pt)" and window._list.font().pointSizeF() == 14
    choose(own, "list", "bold", True)
    window.save()
    assert window.instance.state["fonts"] == {"all": {"size": 14}, "list": {"bold": True}}
    choose(own, "all", "size", None)
    assert window._list.font().pointSizeF() == 11
    own._reset.click()
    assert not window._list.font().bold() and not own._reset.isEnabled()
    app._reset.click()
    assert settings.get("fonts") == {}
