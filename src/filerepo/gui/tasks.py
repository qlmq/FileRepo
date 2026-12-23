"""Runs slow work on another thread and delivers the result on the GUI thread."""

import logging
import threading
from collections.abc import Callable
from typing import Any

import shiboken6
from PySide6.QtCore import QObject, Qt, Signal


class _Task(QObject):
    finished = Signal(object, object)  # (result, exception)


_running: set[_Task] = set()


def start(
    owner: QObject,
    func: Callable[[], Any],
    done: Callable[[Any], None],
    failed: Callable[[Exception], None],
) -> None:
    """Run func on another thread. The result is dropped if owner is destroyed meanwhile."""
    task = _Task()
    _running.add(task)

    def finish(result: Any, error: Exception | None) -> None:
        _running.discard(task)
        if not shiboken6.isValid(owner):
            return
        if error is None:
            done(result)
        else:
            failed(error)

    def work() -> None:
        try:
            result, error = func(), None
        except Exception as e:
            result, error = None, e
            logging.getLogger(__name__).error("A task failed", exc_info=e)
        try:
            task.finished.emit(result, error)
        except RuntimeError:
            pass  # Finished after the app exited

    task.finished.connect(finish, Qt.ConnectionType.QueuedConnection)
    # Daemon, so that a drive that does not respond cannot keep the app from exiting
    threading.Thread(target=work, daemon=True).start()
