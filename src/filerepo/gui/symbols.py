"""Icons for menus and buttons, from the icon font that comes with Windows 11 or 10."""

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QFont, QIcon, QIconEngine, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QApplication

FONTS = ["Segoe Fluent Icons", "Segoe MDL2 Assets"]

# Both fonts use the same codes
ADD = "\ue710"
CLOSE = "\ue711"
COLUMN_WIDTHS = "\ue8ab"
COPY = "\ue8c8"
COPY_NAME = "\ue8ec"
COPY_PATH = "\ue71b"
CUT = "\ue8c6"
DELETE = "\ue74d"
DOWN = "\ue70d"
DRIVE = "\ueda2"
FOLDER = "\ue8b7"
OPEN = "\ue8a7"
PANE = "\ue90c"
PASTE = "\ue77f"
QUIT = "\ue7e8"
RENAME = "\ue8ac"
RESCAN = "\ue72c"
RESTART = "\ue777"
REVEAL = "\ue838"
SETTINGS = "\ue713"
SPLIT_DOWN = "\ue90e"
SPLIT_RIGHT = "\ue90d"
SUBFOLDERS = "\uf003"
UP = "\ue70e"
VIEW = "\ue890"
WINDOW = "\ue737"
ZOOM_IN = "\ue8a3"
ZOOM_OUT = "\ue71f"


def font(size: int) -> QFont:
    """size is in pixels."""
    result = QFont()
    result.setFamilies(FONTS)
    result.setPixelSize(size)
    return result


def icon(symbol: str) -> QIcon:
    return QIcon(_Engine(symbol))


class _Engine(QIconEngine):
    """Draws the symbol whenever it is needed, so that it follows the colors of the app and stays sharp."""

    def __init__(self, symbol: str) -> None:
        super().__init__()
        self._symbol = symbol

    def clone(self) -> QIconEngine:
        return _Engine(self._symbol)

    def paint(self, painter: QPainter, rect: QRect, mode: QIcon.Mode, state: QIcon.State) -> None:
        Group = QPalette.ColorGroup
        group = Group.Disabled if mode == QIcon.Mode.Disabled else Group.Active
        painter.save()
        painter.setPen(QApplication.palette().color(group, QPalette.ColorRole.Text))
        painter.setFont(font(min(rect.width(), rect.height())))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._symbol)
        painter.restore()

    def pixmap(self, size: QSize, mode: QIcon.Mode, state: QIcon.State) -> QPixmap:
        pixmap = QPixmap(size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        self.paint(painter, pixmap.rect(), mode, state)
        painter.end()
        return pixmap
