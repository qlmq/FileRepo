import sqlite3
import subprocess

import pytest
from PySide6.QtCore import QObject
from PySide6.QtGui import QColor, QImage

from filerepo.core import media
from filerepo.core import thumbnails as store_module
from filerepo.core.entries import Entry, read_dir
from filerepo.core.thumbnails import ThumbnailStore
from filerepo.gui.thumbnails import ThumbnailProvider
from waiting import pause, wait

BOX = (200, 150)
FFMPEG = media.find_ffmpeg()


def entry(name, size=1, parent="C:\\x"):
    return Entry(parent, name, False, size, 0)


@pytest.fixture
def store(tmp_path):
    store = ThumbnailStore(0, tmp_path / "thumbnails.db")
    yield store
    store.close()


@pytest.fixture
def provider(qt_app, store):
    provider = ThumbnailProvider(store, 256)
    yield provider
    provider.close()
    pause(50)


def picture(path, width, height, color="red"):
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(QColor(color))
    assert image.save(str(path))


def load(provider, folder, box=BOX):
    """The thumbnails of all files in the folder by name. None for those without one."""
    entries, view = read_dir(str(folder)), QObject()
    provider.want(view, entries, box)

    def settled():
        with provider._changed:
            return all(getattr(provider._states.get((e, box)), "name", "") in ("READY", "FAILED") for e in entries)

    wait(settled, 60_000)
    pause(20)
    provider.want(view, [], box)
    return {e.name: provider.get(e, box) for e in entries}


def test_files_are_recognized_after_moving(store):
    store.put(entry("a.jpg"), 256, b"data")
    assert store.get(entry("a.jpg", parent="D:\\y"), 256).data == b"data"
    assert store.get(entry("a.jpg", size=2), 256) is None
    assert store.get(entry("a.jpg"), 128).box == 256
    assert store.get(entry("a.jpg"), 512) is None  # Too small
    store.rename(entry("a.jpg"), "b.jpg")
    assert store.get(entry("a.jpg"), 256) is None and store.get(entry("b.jpg"), 256).data == b"data"


def test_dropping_thumbnails(store):
    for name in ("a", "b", "c"):
        store.put(entry(name), 256, b"data")
    store.put(entry("broken"), 256, b"")
    store.keep_only([entry("a"), entry("b"), entry("broken")])
    assert store.get(entry("c"), 256) is None and store.usage()[0] == 2
    assert store.get(entry("broken"), 256).data == b""
    store.forget_failures()
    assert store.get(entry("broken"), 256) is None and store.usage()[0] == 2


def test_clearing_frees_the_space(store):
    for i in range(50):
        store.put(entry(str(i)), 256, bytes(5000))
    before = store.usage()[1]
    store.clear()
    count, size = store.usage()
    assert count == 0 and size < before / 5
    assert store._db.execute("PRAGMA freelist_count").fetchone()[0] == 0
    store.put(entry("a"), 256, b"data")
    assert store.usage()[0] == 1


def test_damaged_store_is_replaced(store, caplog):
    def damage(place):
        store.close()
        with open(store.path, "r+b") as file:
            file.seek(place)
            file.write(b"\xff" * 100_000)

    for i in range(100):
        store.put(entry(str(i)), 256, bytes(5000))
    damage(4096)
    reopened = ThumbnailStore(0, store.path)
    assert reopened.get(entry("50"), 256) is None and "is damaged" in caplog.text
    reopened.put(entry("a"), 256, b"data")
    assert reopened.get(entry("a"), 256).data == b"data" and reopened.usage()[0] == 1
    reopened.close()
    damage(0)
    reopened = ThumbnailStore(0, store.path)
    assert reopened.usage()[0] == 0
    reopened.close()


def test_the_least_recently_used_go_first(store, monkeypatch):
    for day in range(10):
        monkeypatch.setattr(store_module, "_today", lambda day=day: day)
        for i in range(20):
            store.put(entry(f"{day}-{i}"), 256, bytes(5000))
    monkeypatch.setattr(store_module, "_today", lambda: 10)
    store.get(entry("0-0"), 256)
    store.set_limit(500_000)
    count, size = store.usage()
    assert 60 < count < 110 and size <= 500_000
    assert store.get(entry("0-0"), 256) and store.get(entry("9-19"), 256)
    assert store.get(entry("0-1"), 256) is None
    assert store._db.execute("PRAGMA freelist_count").fetchone()[0] == 0  # The file got smaller


def test_images(provider, tmp_path):
    folder = tmp_path / "images"
    folder.mkdir()
    picture(folder / "wide.jpg", 1024, 128)
    picture(folder / "tall.png", 450, 900)
    picture(folder / "small.png", 20, 10)
    (folder / "broken.jpg").write_bytes(b"nothing")
    (folder / "text.txt").write_bytes(b"nothing")
    made = load(provider, folder)
    assert made.pop("broken.jpg") is None and made.pop("text.txt") is None
    sizes = {name: pixmap.size().toTuple() for name, pixmap in made.items()}
    assert sizes == {"wide.jpg": (200, 25), "tall.png": (75, 150), "small.png": (20, 10)}

    # Larger than what is stored. From the store, without the files
    entries = {e.name: e for e in read_dir(str(folder))}
    assert provider.store.usage()[0] == 3
    assert provider.store.get(entries["broken.jpg"], 256).data == b""
    assert provider.store.get(entries["text.txt"], 256) is None
    view = QObject()
    for file in folder.glob("*g"):
        file.unlink()
    provider.want(view, [entries["wide.jpg"], entries["small.png"]], (400, 300))
    assert provider.get(entries["wide.jpg"], (400, 300)).width() == 200  # Until the other one is loaded
    wait(lambda: provider.get(entries["wide.jpg"], (400, 300)).width() == 400)
    wait(lambda: (entries["small.png"], (400, 300)) in provider._cache)
    assert provider.get(entries["small.png"], (400, 300)).width() == 20
    provider.want(view, [], BOX)


def test_missing_files_are_tried_again(provider, tmp_path):
    picture(tmp_path / "a.png", 50, 50)
    file = next(e for e in read_dir(str(tmp_path)) if e.name == "a.png")
    (tmp_path / "a.png").rename(tmp_path / "hidden")
    view = QObject()
    provider.want(view, [file], BOX)
    wait(lambda: getattr(provider._states.get((file, BOX)), "name", "") == "FAILED")
    (tmp_path / "hidden").rename(tmp_path / "a.png")
    provider.retry()
    wait(lambda: provider.get(file, BOX))
    provider.want(view, [], BOX)


def test_thumbnails_that_cannot_be_stored_are_shown(provider, tmp_path, monkeypatch, caplog):
    folder = tmp_path / "images"
    folder.mkdir()
    picture(folder / "a.png", 50, 50)

    def full(*_):
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(provider.store, "put", full)
    assert load(provider, folder)["a.png"] and "disk is full" in caplog.text


def test_memory_is_limited(provider, tmp_path, monkeypatch):
    folder = tmp_path / "images"
    folder.mkdir()
    for i in range(12):
        picture(folder / f"{i}.jpg", 400, 300)
    monkeypatch.setattr("filerepo.gui.thumbnails._MAX_MEMORY", 5 * 200 * 150 * 4)
    load(provider, folder)
    entries = read_dir(str(folder))
    assert len(provider._cache) == 12  # Never drops what is shown
    (folder / "new.jpg").write_bytes((folder / "0.jpg").read_bytes())
    new = next(e for e in read_dir(str(folder)) if e.name == "new.jpg")
    view = QObject()
    provider.want(view, [new], BOX)
    wait(lambda: provider.get(new, BOX))
    assert len(provider._cache) <= 4
    provider.want(view, entries[:2], BOX)  # Dropped ones come back
    wait(lambda: all(provider.get(e, BOX) for e in entries[:2]))
    provider.want(view, [], BOX)


@pytest.mark.skipif(not FFMPEG, reason="needs FFmpeg")
def test_videos(provider, tmp_path, monkeypatch):
    def make(name, source):
        command = [FFMPEG, "-v", "error", "-f", "lavfi", "-i", source, "-g", "10", str(tmp_path / name)]
        subprocess.run(command, check=True)

    half_black = "color=black:size=320x240:rate=10:d={0}[a];color=red:size=320x240:rate=10:d={1}[b];[a][b]concat"
    make("long.mkv", half_black.format(8, 8))
    make("short.mkv", half_black.format(2, 3))
    make("moment.mkv", "color=red:size=320x240:rate=10:d=0.5")
    make("not square.mkv", "color=red:size=320x240:rate=10:d=0.5,setsar=2")
    (tmp_path / "broken.mp4").write_bytes(b"nothing")
    monkeypatch.setattr(media, "find_ffmpeg", lambda: None)
    assert load(provider, tmp_path)["long.mkv"] is None
    monkeypatch.setattr(media, "find_ffmpeg", lambda: FFMPEG)  # Installed now
    provider.retry()
    made = load(provider, tmp_path)
    assert made.pop("broken.mp4") is None
    for name in ("long.mkv", "short.mkv", "moment.mkv", "not square.mkv"):
        image = made[name].toImage()
        assert image.pixelColor(50, 30).red() > 200, name
    assert made["long.mkv"].size().toTuple() == (200, 150)
    assert made["not square.mkv"].size().toTuple() == (200, 75)
