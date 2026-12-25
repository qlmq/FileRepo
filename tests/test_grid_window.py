from PySide6.QtGui import QImage
from PySide6.QtWidgets import QMessageBox

from filerepo.core import settings
from filerepo.core.listing import Column
from waiting import wait
from windows import names, open_settings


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
    window._set_exts(["txt"])
    (tree / "a.txt").write_text("")
    (tree / "sub" / "b.txt").unlink()  # The last one in this folder
    wait(lambda: names(window._list) == {"a.txt"})
    assert window._folder_button.text() == "All"

    window._list.sort(Column.SIZE, True)
    window._list.set_layout(120, False)
    window.close()
    r.open("grid", "Grid")
    grid = r._open_windows()[0]._list
    assert (grid.sorting(), grid.thumbnail_width, grid.shows_names) == ((Column.SIZE, True), 120, False)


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
