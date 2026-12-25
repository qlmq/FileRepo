import os

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QColor, QDragEnterEvent, QDragMoveEvent, QDropEvent, QIcon, QImage
from PySide6.QtWidgets import QApplication

from waiting import pause, wait
from windows import ALL, names, open_mix, open_settings


def test_contents_page_changes_its_window(start, tree):
    r = start()
    window, other = open_mix(r), open_mix(r, tree)
    _, pages = open_settings(r, window)
    pages["Contents"].add(str(tree))
    wait(lambda: names(window._list) == names(other._list) == ALL)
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


def test_icon_of_a_window(start, tree, tmp_path, errors):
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

    page.set(str(tree / "a.mp4"))
    assert errors.pop() == "This file could not be read as an image."
    assert center(window.windowIcon()) == "#ff0000"

    window.close()
    pause(20)
    assert in_tray("m") == ("#ff0000", False)
    window = open_mix(r, name="m")
    assert center(window.windowIcon()) == "#ff0000"
    _, pages = open_settings(r, window)
    pages["Icon"].set(None)
    assert center(window.windowIcon()) == default and not pages["Icon"]._reset.isEnabled()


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
