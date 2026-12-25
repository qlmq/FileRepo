import shutil

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QDrag, QDragEnterEvent, QDragMoveEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from filerepo.gui import listing_view
from waiting import pause, wait
from windows import ALL, click, names, open_dock, open_mix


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


def test_dragging_files_to_other_windows(start, tree, monkeypatch):
    monkeypatch.setattr(listing_view, "_HOLD_MS", 20)
    r = start()
    mix, (_, (pane, _)) = open_mix(r, tree), open_dock(r, tree, tree)
    wait(lambda: names(mix._list) == ALL and names(pane._list) == {"a.mp4", "sub"})
    dragged = []

    def drop(drag, *_):
        """Move to the blank part of the pane and let go."""
        mime, actions = drag.mimeData(), Qt.DropAction.CopyAction | Qt.DropAction.MoveAction
        dragged.append([url.fileName() for url in mime.urls()])
        target = pane._list.viewport()
        pos = QPointF(200, target.height() - 5)
        buttons, keys = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
        for kind in (QDragEnterEvent, QDragMoveEvent, QDropEvent):
            event = kind(pos, actions, mime, buttons, keys)
            QApplication.sendEvent(target, event)
            assert event.isAccepted()

    def pull(name):
        """Press on the name of the file, wait a moment and move away."""
        files = mix._list
        row = next(i for i in range(files.visible_count()) if files._model.entry(i).name == name)
        pos = files.visualRect(files._model.index(row, 0)).topLeft() + QPoint(25, 5)
        QTest.mousePress(files.viewport(), Qt.MouseButton.LeftButton, pos=pos)
        pause(40)
        QTest.mouseMove(files.viewport(), pos + QPoint(30, 40))
        QTest.mouseRelease(files.viewport(), Qt.MouseButton.LeftButton, pos=pos + QPoint(30, 40))

    monkeypatch.setattr(QDrag, "exec", drop)
    pull("b.txt")
    assert dragged == [["b.txt"]]
    wait(lambda: names(pane._list) == {"a.mp4", "sub", "b.txt"} and not r._operations.is_busy())
    wait(lambda: [e.parent for e in mix._list.entries() if e.name == "b.txt"] == [str(tree)])

    option = next(a for a in mix.window_menu.actions() if a.text() == "Allow Dragging Files")
    option.trigger()
    pull("c.MP4")
    assert len(dragged) == 1
