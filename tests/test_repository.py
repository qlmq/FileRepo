import _winapi
import os
import sqlite3
import time

import pytest
import pywintypes

from filerepo.core import repository as module
from filerepo.core import watcher
from filerepo.core.index import Index
from filerepo.core.repository import Repository


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(module, "_SETTLE", 0.05)
    monkeypatch.setattr(module, "_CHECK_INTERVAL", 0.2)


@pytest.fixture
def open_repository(tmp_path):
    opened = []
    data = tmp_path / "data"
    data.mkdir()

    def open_(*roots, **callbacks):
        repo = Repository(Index(data / "index.db"), **callbacks)
        opened.append(repo)
        if roots:
            repo.set_roots(map(str, roots))
        repo.start()
        wait(lambda: repo._last_scan.keys() >= set(repo._active) and not repo.scanning())
        return repo

    yield open_
    for repo in opened:
        repo.close()


def wait(condition, timeout=8):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)


def names(repo):
    return {e.name for e in repo.files()}


ALL = {"a.mp4", "b.txt", "c.MP4"}


def test_scan_and_children(open_repository, tree):
    repo = open_repository(tree)
    assert names(repo) == ALL
    assert {e.name for e in repo.children(str(tree).upper())} == {"a.mp4", "sub"}


def test_follows_file_changes(open_repository, tree):
    repo = open_repository(tree)
    (tree / "sub" / "new.txt").write_text("n")
    wait(lambda: "new.txt" in names(repo))
    (tree / "a.mp4").unlink()
    wait(lambda: "a.mp4" not in names(repo))
    (tree / "sub" / "b.txt").write_text("longer text")
    wait(lambda: next(e for e in repo.files() if e.name == "b.txt").size == 11)
    os.rename(tree / "sub" / "b.txt", tree / "sub" / "B2.txt")
    wait(lambda: names(repo) == {"c.MP4", "new.txt", "B2.txt"})


def test_follows_folder_changes(open_repository, tree, tmp_path):
    repo = open_repository(tree)
    os.rename(tree / "sub", tree / "renamed")
    wait(lambda: {e.parent for e in repo.files()} == {
        str(tree), str(tree / "renamed"), str(tree / "renamed" / "deep")})

    # No notifications arrive for the contents of a folder moved in from outside
    outside = tmp_path / "outside"
    (outside / "x").mkdir(parents=True)
    (outside / "x" / "in.txt").write_text("")
    os.rename(outside, tree / "outside")
    wait(lambda: "in.txt" in names(repo))

    os.rename(tree / "renamed", tmp_path / "away")
    wait(lambda: names(repo) == {"a.mp4", "in.txt"})


def test_folder_swapped_with_same_name(open_repository, tree, tmp_path):
    repo = open_repository(tree)
    other = tmp_path / "other"
    other.mkdir()
    (other / "other.txt").write_text("")
    os.rename(tree / "sub", tmp_path / "old")
    os.rename(other, tree / "sub")
    wait(lambda: names(repo) == {"a.mp4", "other.txt"})


def test_restart_shows_previous_files_even_if_root_is_missing(open_repository, tree):
    open_repository(tree).close()
    tree.rename(tree.with_name("moved"))
    repo = open_repository()
    assert list(repo.errors()) == [str(tree)]
    assert names(repo) == ALL

    # Reread automatically once it is back
    tree.with_name("moved").rename(tree)
    (tree / "late.txt").write_text("")
    wait(lambda: "late.txt" in names(repo) and not repo.errors())


def test_restart_picks_up_changes_made_while_stopped(open_repository, tree):
    open_repository(tree).close()
    (tree / "a.mp4").unlink()
    (tree / "sub" / "later.txt").write_text("")
    assert names(open_repository()) == {"later.txt", "b.txt", "c.MP4"}


def test_nested_roots_and_unregister(open_repository, tree):
    repo = open_repository(tree, tree / "sub")
    assert len(repo.files()) == 3
    repo.set_roots([str(tree / "sub")])
    assert names(repo) == {"b.txt", "c.MP4"}
    repo.set_roots([])
    assert names(repo) == set()
    assert Index(repo._index.path).load() == []


def test_unreadable_folder_keeps_previous_entries(open_repository, tree, monkeypatch):
    repo = open_repository(tree)
    real = module.scan_tree

    def partly_unreadable(root):
        sub = str(tree / "sub")
        entries, _ = real(root)
        return [e for e in entries if not e.parent.startswith(sub)], [sub]

    monkeypatch.setattr(module, "scan_tree", partly_unreadable)
    repo.rescan()
    wait(lambda: not repo.scanning())
    assert names(repo) == ALL


def test_junction_loop_and_hidden_folder_are_skipped(open_repository, tree):
    _winapi.CreateJunction(str(tree), str(tree / "loop"))
    hidden = tree / "hidden"
    hidden.mkdir()
    os.system(f'attrib +h "{hidden}"')
    repo = open_repository(tree)
    (hidden / "secret.txt").write_text("")
    (tree / "visible.txt").write_text("")
    wait(lambda: "visible.txt" in names(repo))
    assert names(repo) == ALL | {"visible.txt"}


def test_own_database_inside_root_does_not_loop(open_repository, tmp_path):
    calls = []
    repo = open_repository(tmp_path, on_files=calls.append)
    time.sleep(0.5)
    before = len(calls)
    time.sleep(1.0)
    assert len(calls) == before
    assert not repo.scanning()


def test_many_changes_at_once(open_repository, tree):
    repo = open_repository(tree)
    for i in range(3000):
        (tree / f"many_{i}.txt").touch()
    wait(lambda: len(repo.files()) == 3003, timeout=20)


def test_recovers_after_save_failure(open_repository, tree, monkeypatch):
    repo = open_repository(tree)

    def disk_full(*_):
        raise sqlite3.OperationalError("database or disk is full")

    with monkeypatch.context() as patch:
        patch.setattr(repo._index, "apply", disk_full)
        (tree / "one.txt").write_text("")
        wait(lambda: repo.errors() == {str(tree): "database or disk is full"})
    (tree / "two.txt").write_text("")
    wait(lambda: {"one.txt", "two.txt"} <= names(repo) and not repo.errors())


@pytest.mark.parametrize("place", [0, 0.5])
def test_damaged_database_is_replaced(open_repository, tree, caplog, place):
    for i in range(500):
        (tree / f"a file with a long name {i}.txt").touch()
    repo = open_repository(tree)
    repo.close()
    path = repo._index.path
    with open(path, "r+b") as file:
        file.seek(int(path.stat().st_size * place))
        file.write(b"\xff" * 20_000)
    repo = open_repository(tree)
    assert len(repo.files()) == 503 and not repo.errors() and "is damaged" in caplog.text
    repo.close()
    assert len(Index(path).load()) == 505  # With the two folders
    assert Index(path).roots() == [str(tree)]


def test_index_that_cannot_be_read(open_repository, tree, monkeypatch):
    def load(_):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(Index, "load", load)
    assert names(open_repository(tree)) == ALL


def test_folders_that_look_like_variables(open_repository, tree, monkeypatch):
    monkeypatch.setenv("NAME", "other")
    folder = tree / "%NAME% $NAME"
    folder.mkdir()
    (folder / "x.txt").touch()
    repo = open_repository(folder)
    assert repo.roots() == [str(folder)] and names(repo) == {"x.txt"}


def test_places_that_cannot_be_watched(open_repository, tree, monkeypatch):
    def unsupported(*_):
        raise pywintypes.error(1, "ReadDirectoryChangesW", "Incorrect function.")

    monkeypatch.setattr(watcher.win32file, "ReadDirectoryChangesW", unsupported)
    with pytest.raises(OSError):
        watcher.FolderWatcher(str(tree), print, print)
    repo = open_repository(tree)
    assert names(repo) == ALL and not repo.errors()  # Nothing is wrong with it
    monkeypatch.setattr(module, "_RESCAN_INTERVAL", 0.5)
    (tree / "new.txt").touch()
    wait(lambda: "new.txt" in names(repo))


def test_add_roots_skips_covered_folders(open_repository, tree):
    repo = open_repository(tree)
    repo.add_roots([str(tree / "sub"), str(tree).upper()])
    assert repo.roots() == [str(tree)]


def test_files_below_folders(open_repository, tree):
    repo = open_repository(tree)
    assert {e.name for e in repo.files([str(tree / "sub")])} == {"b.txt", "c.MP4"}
    assert len(repo.files([str(tree), str(tree / "sub")])) == 3
    assert repo.files([]) == []


def test_change_is_reported_with_its_root(open_repository, tree, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    calls = []
    open_repository(tree, other, on_files=calls.append)
    calls.clear()
    (other / "x.txt").write_text("")
    wait(lambda: calls)
    assert set(calls) == {str(other)}
