"""Loads the contents of a view on another thread, and again when they have changed."""

import time
from collections.abc import Callable
from functools import partial
from typing import Any

from PySide6.QtCore import QObject, QTimer

from filerepo.gui import tasks

_IN_USE_MS = 200  # Between looking whether the view is still in use


class Loader(QObject):
    """Only the last request counts. The results of earlier ones are dropped.

    Changes may keep coming, for example while a file is being written. So they do not make it start over,
    or nothing would ever be shown. And after loading for them, it pauses for twice the time that this took.
    """

    def __init__(
        self, owner: QObject, reload: Callable[[], None], is_in_use: Callable[[], bool] = lambda: False
    ) -> None:
        """reload: has to call load.

        is_in_use: whether new contents would get in the way of the user at the moment, and have to wait.
        """
        super().__init__(owner)
        self._reload = reload
        self._is_in_use = is_in_use
        self._generation = 0  # Tells results that are out of date
        self._loading = False
        self._outdated = False  # Something has changed while loading
        self._cost = 0.0  # Seconds that loading took
        self._pause_end = 0.0
        self._timer = QTimer(self, singleShot=True)
        self._timer.timeout.connect(self.reload)

    def load(
        self, func: Callable[[], Any], done: Callable[[Any], None], failed: Callable[[Exception], None]
    ) -> None:
        """Run func on another thread, then done with the result or failed with the error."""
        self._generation += 1
        self._timer.stop()
        self._loading, self._outdated = True, False
        finish = partial(self._finish, self._generation)

        def work() -> Any:
            started = time.monotonic()
            try:
                return func()
            finally:
                self._cost = time.monotonic() - started

        tasks.start(self, work, partial(finish, done), partial(finish, failed))

    def reload(self) -> None:
        """Load again now, or as soon as the view is not in use."""
        if self._is_in_use():
            self._timer.start(_IN_USE_MS)
        else:
            self._reload()

    def changed(self) -> None:
        """Load again soon."""
        if self._loading:
            self._outdated = True
        elif not self._timer.isActive():
            self._timer.start(max(round((self._pause_end - time.monotonic()) * 1000), 0))

    def _finish(self, generation: int, show: Callable[[Any], None], result: Any) -> None:
        if generation != self._generation:
            return
        self._loading = False
        if self._is_in_use():
            self._timer.start(_IN_USE_MS)
            return
        started = time.monotonic()
        show(result)
        now = time.monotonic()
        self._pause_end = now + 2 * (self._cost + now - started)
        if self._outdated:
            self.changed()
