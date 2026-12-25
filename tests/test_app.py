import sys
from types import SimpleNamespace

from PySide6.QtWidgets import QMessageBox

from filerepo.gui import app


def test_errors_that_keep_coming_are_shown_once(qt_app, monkeypatch):
    now = 1000.0
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: now))
    shown = []

    def fail(name="a"):
        try:
            raise ValueError(f"{name} is broken")
        except ValueError:
            app._show_exception(*sys.exc_info())

    def exec_(box):
        nonlocal now
        shown.append(box.detailedText())
        now += 60
        fail()  # As when painting fails again below the message

    monkeypatch.setattr(QMessageBox, "exec", exec_)
    fail()
    assert len(shown) == 1 and "ValueError: a is broken" in shown[0]
    for name in ("a", "b", "c"):  # Painting goes on after the message is closed
        now += app._QUIET - 1
        fail(name)
    assert len(shown) == 1
    now += app._QUIET + 1
    fail()
    assert len(shown) == 2
