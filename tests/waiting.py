"""Waiting while Qt keeps working. QTest.qWait would hold up the other threads."""

from PySide6.QtCore import QElapsedTimer, QEventLoop, QTimer


def pause(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def wait(condition, timeout=8000):
    timer = QElapsedTimer()
    timer.start()
    while not condition():
        assert timer.elapsed() < timeout, "timed out"
        pause(20)
