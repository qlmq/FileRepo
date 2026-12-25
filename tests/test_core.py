import os
import re

import pytest

from filerepo.core import fileops, paths
from filerepo.core.entries import Entry, read_dir
from filerepo.core.listing import Column, Listing, format_size


def entry(name, size=0, mtime=0, is_dir=False, parent="D:\\x"):
    return Entry(parent, name, is_dir, size, mtime)


def names(listing, *args, **kwargs):
    return [listing.entries[i].name for i in listing.view(*args, **kwargs)]


# --- paths ---


def test_is_under_respects_folder_boundary():
    assert paths.is_under("E:\\ab\\c", "e:\\AB")
    assert paths.is_under("F:\\x", "F:\\")
    assert not paths.is_under("E:\\abc", "E:\\ab")


def test_top_level_drops_nested_roots():
    assert paths.top_level(["E:\\a\\b", "E:\\", "F:\\x"]) == ["E:\\", "F:\\x"]
    assert paths.top_level(["F:\\x", "E:\\a\\b", "E:\\", "e:\\"]) == ["F:\\x", "E:\\"]  # Keeps the order


def test_paths_typed_by_the_user(monkeypatch):
    monkeypatch.setenv("SOMEWHERE", "E:\\there")
    for text, expected in (
        ('"C:"', "C:\\"),
        (" %SOMEWHERE%\\x ", "E:\\there\\x"),
        ("D:\\$SOMEWHERE", "D:\\$SOMEWHERE"),  # Not a variable in Windows
        ("inner", "D:\\base\\inner"),
        ("..", "D:\\"),
        ("\\other", "D:\\other"),
    ):
        assert paths.from_input(text, "D:\\base") == expected


# --- entries ---


def test_link_that_leads_nowhere_does_not_hide_the_folder(tree):
    try:
        os.symlink(tree / "loop", tree / "loop")
    except OSError:
        pytest.skip("Windows does not allow this user to create links")
    found = {e.name: e.is_dir for e in read_dir(str(tree))}
    assert found == {"a.mp4": False, "sub": True, "loop": False}


# --- listing ---


def test_natural_order_and_dirs_first():
    listing = Listing([entry("f10"), entry("f2"), entry("z", is_dir=True), entry("F1")])
    assert names(listing, Column.NAME, False) == ["z", "F1", "f2", "f10"]
    assert names(listing, Column.NAME, True) == ["z", "f10", "f2", "F1"]


def test_equal_values_stay_in_name_order():
    listing = Listing([entry("b", 5), entry("a", 5), entry("c", 9)])
    assert names(listing, Column.SIZE, True) == ["c", "a", "b"]


def test_sorting_in_advance(monkeypatch):
    files = [entry("a", size=2), entry("b", size=1), entry("c", size=1)]
    listing = Listing(files, sorting=(Column.SIZE, True))
    monkeypatch.setattr(Listing, "_sort", None)
    assert names(listing, Column.SIZE, True) == ["a", "b", "c"]


def test_sorting_by_folder():
    listing = Listing([entry("b", parent="D:\\f10"), entry("a", parent="D:\\f10"), entry("c", parent="D:\\f2")])
    assert names(listing, Column.FOLDER, False) == ["c", "a", "b"]
    assert names(listing, Column.FOLDER, True) == ["a", "b", "c"]


def test_filter():
    listing = Listing([entry("Foo Bar.txt"), entry("foo.txt"), entry("bar.txt")])
    assert names(listing, Column.NAME, False, "BAR foo") == ["Foo Bar.txt"]
    assert names(listing, Column.NAME, False, r"^\w+\.txt$", True) == ["bar.txt", "foo.txt"]
    with pytest.raises(re.error):
        listing.view(Column.NAME, False, "(", True)


def test_filter_can_match_folder():
    entries = [entry("a", parent="D:\\movies"), entry("b", parent="D:\\music")]
    listing = Listing(entries, match_path=True)
    assert names(listing, Column.NAME, False, "movies") == ["a"]


def test_format_size():
    assert [format_size(n) for n in (0, 1023, 1536, 5 * 1024**4)] == ["0 B", "1023 B", "1.5 KB", "5,120.0 GB"]


# --- fileops ---


def test_copy_move_and_delete(tree):
    sub = str(tree / "sub")
    a = str(tree / "a.mp4")
    assert fileops.transfer([a], sub, copy=True)
    assert os.path.exists(a) and os.path.exists(tree / "sub" / "a.mp4")

    assert fileops.transfer([str(tree / "sub" / "b.txt")], str(tree), copy=False)
    assert (tree / "b.txt").exists() and not (tree / "sub" / "b.txt").exists()

    assert fileops.delete_permanently([a, sub])
    assert [p.name for p in tree.iterdir()] == ["b.txt"]


def test_copy_into_same_folder_keeps_both(tree):
    assert fileops.transfer([str(tree / "a.mp4")], str(tree), copy=True)
    assert len(list(tree.glob("*.mp4"))) == 2


def test_transfer_rejects_itself(tree):
    sub = str(tree / "sub")
    assert not fileops.can_transfer([sub], str(tree / "sub" / "deep"), copy=True)
    assert not fileops.can_transfer([sub], sub, copy=False)
    assert not fileops.can_transfer([sub], str(tree), copy=False)


def test_rename(tree):
    a = str(tree / "a.mp4")
    for bad in ("x:y", "a\\b", "", ".."):
        with pytest.raises(ValueError):
            fileops.rename(a, bad)
    (tree / "taken").write_text("")
    with pytest.raises(FileExistsError):
        fileops.rename(a, "taken")
    assert fileops.rename(a, "A.mp4") == str(tree / "A.mp4")


def test_launch_passes_files_as_single_arguments(tree):
    import time

    out = tree / "out.txt"
    bat = tree / "run me.bat"
    bat.write_text('@echo off\r\n>"%~dp0out.tmp" echo [%1][%2][%3]\r\nren "%~dp0out.tmp" out.txt\r\n')
    fileops.launch_with(str(bat), ["C:\\a&echo b.txt", "C:\\c d.txt"])
    deadline = time.time() + 10
    text = ""
    while not text and time.time() < deadline:
        time.sleep(0.05)
        try:
            text = out.read_text().strip()
        except OSError:
            pass  # Still being written
    assert text == '["C:\\a&echo b.txt"]["C:\\c d.txt"][]'
