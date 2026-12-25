"""Runs slow work on another thread and delivers the result on the GUI thread."""

import functools
import logging
import threading
from collections.abc import Callable
from typing import Any

import shiboken6
from PySide6.QtCore import QObject, Qt, Signal


class _Courier(QObject):
    """Has functions called on the thread it was created on.

    There is only one. Connecting a signal per task to a function that refers to its sender would keep both,
    and with them the closed window that the task was for: Python does not find such cycles.
    """

    call = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.call.connect(lambda function: function(), Qt.ConnectionType.QueuedConnection)


_courier = functools.cache(_Courier)


def start(
    owner: QObject,
    func: Callable[[], Any],
    done: Callable[[Any], None],
    failed: Callable[[Exception], None],
) -> None:
    """Run func on another thread. The result is dropped if owner is destroyed meanwhile."""
    courier = _courier()

    def finish(result: Any, error: Exception | None) -> None:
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
            courier.call.emit(functools.partial(finish, result, error))
        except RuntimeError:
            pass  # Finished after the app exited

    # Daemon, so that a drive that does not respond cannot keep the app from exiting
    threading.Thread(target=work, daemon=True).start()
