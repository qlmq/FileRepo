from filerepo.core.copy_rules import CopyRule
from filerepo.core.entries import Entry


def apply(pattern, *names, extension=False, is_dir=False):
    return CopyRule("", pattern, extension).apply([Entry("D:\\", n, is_dir, 0, 0) for n in names])


def test_what_is_found():
    assert apply(r"\-([0-9\.]+)", "example-1.0.exe") == [["1.0"]]  # Without the dot of the extension
    assert apply(r"\d+", "a1 b22 c1.txt") == [["1"], ["22"]]  # Every match, but nothing twice
    assert apply(r"(\w+)-(\d+)", "example-1.0.exe") == [["example"], ["1"]]
    assert apply(r"\.(\w+)$", "example.exe") == [] and apply(r"\.(\w+)$", "example.exe", extension=True) == [["exe"]]
    assert apply(r"\d\.\d", "folder 1.2", is_dir=True) == [["1.2"]]  # Folders have no extension
    assert apply("", "a") == apply("(", "a") == apply("x*", "a") == []


def test_several_files():
    assert apply(r"-(\d+)", "a-1.txt", "none.txt", "b-2-3.txt", "c-1.txt") == [["1", "2", "1"], ["3"]]
    assert apply(r"(a)?(\d)", "a1", "2", "a3") == [["a", "a"], ["1", "2", "3"]]  # A group that took no part
