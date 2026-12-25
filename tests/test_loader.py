import threading
import time

import pytest
from PySide6.QtCore import QObject

from filerepo.gui import loader as module
from filerepo.gui.loader import Loader
from waiting import pause, wait


class View(QObject):
    """Loads a number that rises every time. Loading takes some time."""

    def __init__(self, seconds):
        super().__init__()
        self.seconds = seconds
        self.in_use = False
        self.started, self.most_at_once = 0, 0
        self.times = []  # When loading began
        self.shown, self.failed = [], []
        self._running = 0
        self._lock = threading.Lock()
        self.loader = Loader(self, self.load, lambda: self.in_use)

    def load(self):
        self.started += 1
        self.times.append(time.monotonic())
        self.loader.load(lambda number=self.started: self._work(number), self.shown.append, self.failed.append)

    def _work(self, number):
        with self._lock:
            self._running += 1
            self.most_at_once = max(self.most_at_once, self._running)
        time.sleep(self.seconds)
        with self._lock:
            self._running -= 1
        if number < 0:
            raise ValueError
        return number


@pytest.fixture
def view(qt_app):
    return View(0.03)


def test_only_the_last_request_counts(view):
    view.load()
    view.load()
    wait(lambda: view.shown)
    pause(50)
    assert view.shown == [2] and not view.failed
    view.started = -5
    view.load()
    wait(lambda: view.failed)
    assert isinstance(view.failed[0], ValueError) and view.shown == [2]


def test_changes_that_keep_coming(view):
    for _ in range(60):
        view.loader.changed()
        pause(5)
    wait(lambda: view.shown and view.shown[-1] == view.started)
    assert len(view.shown) >= 3 and view.shown == sorted(view.shown)  # Shown in the meantime, too
    assert view.most_at_once == 1
    gaps = [b - a for a, b in zip(view.times, view.times[1:])]
    assert min(gaps) >= 0.08  # Three times as long as loading takes

    wait(lambda: not view.loader._loading and not view.loader._timer.isActive())
    pause(200)
    before = view.started
    view.loader.changed()  # The first one after a while does not have to wait
    view.loader.changed()
    pause(20)
    assert view.started == before + 1


def test_new_contents_wait_while_the_view_is_in_use(view, monkeypatch):
    monkeypatch.setattr(module, "_IN_USE_MS", 20)
    view.load()
    view.in_use = True  # While it is loading
    pause(100)
    assert view.started == 1 and not view.shown
    view.in_use = False
    wait(lambda: view.shown == [2])  # Loaded again, as that was a while ago
    view.in_use = True
    view.loader.changed()
    pause(100)
    assert view.started == 2
    view.in_use = False
    wait(lambda: view.shown == [2, 3])
