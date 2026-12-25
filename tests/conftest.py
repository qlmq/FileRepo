import os
import sys
import tempfile
import traceback

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"  # Tests never show windows
_home = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # Deleted at the end
os.environ["FILEREPO_HOME"] = _home.name  # or touch the real settings


@pytest.fixture(autouse=True)
def errors(monkeypatch):
    """Errors in Qt's callbacks and messages to the user. Any that are left in the end fail the test.

    It would not notice them otherwise: Qt goes on after an error, and a message waits for a click forever.
    """
    from PySide6.QtWidgets import QMessageBox

    found = []
    monkeypatch.setattr(sys, "excepthook", lambda *error: found.append("".join(traceback.format_exception(*error))))
    monkeypatch.setattr(QMessageBox, "exec", lambda box: found.append(f"{box.text()} {box.detailedText()}".strip()))
    yield found
    assert not found, "\n".join(found)


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "root"
    (root / "sub" / "deep").mkdir(parents=True)
    (root / "a.mp4").write_bytes(b"12345")
    (root / "sub" / "b.txt").write_text("b")
    (root / "sub" / "deep" / "c.MP4").write_text("c")
    return root


@pytest.fixture(scope="session")
def qt_app():
    from filerepo.gui.app import create_app

    app = create_app()
    app.setQuitOnLastWindowClosed(False)
    return app


@pytest.fixture
def start(qt_app, monkeypatch, tmp_path):
    """Call it to start a resident process, within this one and with settings of its own."""
    from PySide6.QtWidgets import QApplication, QMessageBox

    from filerepo.core import fileops, repository
    from filerepo.gui.collection_window import CollectionWindow
    from filerepo.gui.resident import Resident
    from waiting import pause

    monkeypatch.setenv("FILEREPO_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(repository, "_SETTLE", 0.05)
    monkeypatch.setattr(CollectionWindow, "first_shown", lambda self: None)  # Opens the settings
    perform = fileops._perform  # Window IDs of the invisible screen mean nothing to Windows
    monkeypatch.setattr(fileops, "_perform", lambda queue, flags, hwnd: perform(queue, flags, 0))
    for name in ("question", "warning"):
        monkeypatch.setattr(QMessageBox, name, lambda *_: QMessageBox.StandardButton.Yes)
    running = []

    def start_():
        running.append(Resident(qt_app))
        return running[-1]

    monkeypatch.setattr(qt_app, "quit", lambda: None, raising=False)
    yield start_
    for r in running:
        r.quit()
    pause(50)
    QApplication.clipboard().clear()  # Qt's invisible screen crashes at exit if files are left there
