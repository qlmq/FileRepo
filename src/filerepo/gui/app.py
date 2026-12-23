"""QApplication setup and small helpers shared by all GUIs."""

import base64
import ctypes
import logging
import sys
import traceback
from collections.abc import Callable, Iterable

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QWidget

from filerepo.core import settings
from filerepo.core.fileops import InvalidName
from filerepo.gui import i18n, symbols, theme
from filerepo.gui.i18n import tr
from filerepo.gui.taskbar import app_icon


def create_app() -> QApplication:
    # Otherwise the taskbar groups us with other Python apps
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FileRepo")
    app = QApplication(sys.argv[:1])
    app.setApplicationName("FileRepo")
    app.setStyle("Fusion")  # The base of our style sheet. The Windows 11 style has too much padding
    app.setWindowIcon(app_icon("tray"))
    theme.install()
    i18n.install(settings.get("language", "en"))
    sys.excepthook = _show_exception
    return app


def _show_exception(kind, value, tb) -> None:
    # There is no console, so unexpected errors must be shown on screen
    text = "".join(traceback.format_exception(kind, value, tb))
    logging.getLogger(__name__).error("Unexpected error", exc_info=(kind, value, tb))
    if sys.stderr:
        sys.stderr.write(text)
    show_error(None, tr("An unexpected error occurred."), text)


def show_error(parent: QWidget | None, message: str, detail: str = "") -> None:
    box = QMessageBox(QMessageBox.Icon.Warning, "FileRepo", message, parent=parent)
    if detail:
        box.setDetailedText(detail)
    box.exec()


def attempt(parent: QWidget, func: Callable, *args) -> bool:
    """Run func. On failure, show the reason and return False."""
    try:
        func(*args)
    except InvalidName:
        show_error(parent, tr('A name cannot be empty or contain any of these characters: \\ / : * ? " < > |'))
        return False
    except (OSError, ValueError) as e:
        show_error(parent, str(e))
        return False
    return True


def action(
    owner: QWidget,
    text: str,
    slot: Callable[[], None],
    *shortcuts: str | QKeySequence.StandardKey,
    symbol: str = "",
) -> QAction:
    """Create a QAction whose shortcuts work only while owner has the focus."""
    act = QAction(text, owner)
    if symbol:
        act.setIcon(symbols.icon(symbol))
    act.setShortcuts([QKeySequence(s) for s in shortcuts])
    act.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
    act.triggered.connect(lambda: slot())
    owner.addAction(act)
    return act


def literal(text: str) -> str:
    """For menus and buttons, where a single "&" would mark the access key instead of being shown."""
    return text.replace("&", "&&")


def hint(text: str = "") -> QLabel:
    """An explanation in the settings, less prominent than what it is about."""
    return QLabel(text, enabled=False)


def copy_lines(lines: Iterable[str]) -> None:
    """Put lines on the clipboard as text. Without any, the clipboard stays as it is."""
    if text := "\n".join(lines):
        QApplication.clipboard().setText(text)


def encode(data: QByteArray) -> str:
    return base64.b64encode(data.data()).decode("ascii")


def decode(text: str) -> QByteArray:
    return QByteArray(base64.b64decode(text))
