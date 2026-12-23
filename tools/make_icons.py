"""Draws the icons and writes src/filerepo/gui/app_icons/<kind>.ico.

Run this after changing a drawing: uv run python tools/make_icons.py
"""

import os
from collections.abc import Callable
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter  # noqa: E402

from filerepo.gui import icon_files  # noqa: E402

FOLDER = Path(__file__).resolve().parents[1] / "src/filerepo/gui/app_icons"

type Box = tuple[int, int, int, int]  # x, y, width, height


# The drawings consist of white boxes on whole pixels, as anything else blurs at small sizes

def draw_folder(size: int) -> list[Box]:
    left, top = round(size * 0.2), round(size * 0.24)
    width, height = size - 2 * left, size - 2 * top
    tab = max(1, round(size * 0.1))
    return [(left, top, round(width * 0.45), tab), (left, top + tab, width, height - tab)]


def draw_list(size: int) -> list[Box]:
    line, gap = max(2, round(size * 0.125)), max(1, round(size * 0.1))
    left = round(size * 0.2)
    top = (size - 3 * line - 2 * gap) // 2
    boxes = []
    for y in (top + row * (line + gap) for row in range(3)):
        boxes += [(left, y, line, line), (left + line + gap, y, size - 2 * left - line - gap, line)]
    return boxes


def draw_panes(size: int) -> list[Box]:
    edge, gap = round(size * 0.2), max(1, round(size * 0.07))
    full = size - 2 * edge
    width, height = (full - gap) // 2, (full - gap) // 2
    right, lower = edge + width + gap, edge + height + gap
    return [
        (edge, edge, width, full),
        (right, edge, full - width - gap, height),
        (right, lower, full - width - gap, full - height - gap),
    ]


def draw_tiles(size: int) -> list[Box]:
    edge, gap = round(size * 0.2), max(1, round(size * 0.07))
    tile = (size - 2 * edge - gap) // 2
    places = (edge, size - edge - tile)
    return [(x, y, tile, tile) for x in places for y in places]


ICONS: dict[str, tuple[str, Callable[[int], list[Box]]]] = {
    "tray": ("#2f6fd0", draw_folder),
    "mix": ("#0f8a6d", draw_list),
    "dock": ("#7048c8", draw_panes),
    "grid": ("#c8622a", draw_tiles),
}


def render(size: int, color: str, draw: Callable[[int], list[Box]]) -> QImage:
    """The drawing on a rounded square."""
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawRoundedRect(QRectF(0, 0, size, size), size * 0.18, size * 0.18)
    for box in draw(size):
        painter.fillRect(*box, Qt.GlobalColor.white)
    painter.end()

    return image


def main() -> None:
    _app = QGuiApplication([])
    FOLDER.mkdir(exist_ok=True)
    for kind, (color, draw) in ICONS.items():
        path = FOLDER / f"{kind}.ico"
        icon_files.save(path, [render(size, color, draw) for size in icon_files.SIZES])
        print(f"Created {path}")


if __name__ == "__main__":
    main()
