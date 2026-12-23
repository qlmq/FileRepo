"""The settings page for the fonts, of the whole app or of a window."""

from collections.abc import Callable, Iterable

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QComboBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QStyledItemDelegate, QVBoxLayout, QWidget,
)

from filerepo.gui import fonts
from filerepo.gui.app import hint
from filerepo.gui.fonts import Fonts
from filerepo.gui.i18n import tr

_SIZES = (6, 7, 7.5, 8, 8.5, 9, 9.5, 10, 10.5, 11, 11.5, 12, 13, 14, 16, 18, 20, 24)
_KEYS = ("family", "size", "bold")


class FontsPage(QWidget):
    def __init__(self, parts: Iterable[str], chosen: Fonts, changed: Callable[[Fonts], None], window: bool) -> None:
        """window: the fonts are those of a window, which take over from those of the app."""
        super().__init__()
        parts = list(parts)
        self.setWindowTitle(tr("Fonts"))
        self._chosen: Fonts = dict(chosen)
        self._changed = changed
        self._window = window
        self._boxes: dict[tuple[str, str], QComboBox] = {}  # (part, key)
        labels = {
            fonts.ALL: tr("All text"),
            "menus": tr("Title and menus"),
            "list": tr("Lists of files"),
            "header": tr("Column headers"),
            "grid": tr("Names below thumbnails"),
            "tabs": tr("Tabs"),
            "tree": tr("Folder tree"),
            "bars": tr("Address, filter and status bars") if "tabs" in parts else tr("Filter and status bars"),
        }
        about = hint(
            tr("Only for this window. Defaults come from the fonts of the whole app.") if window
            else tr("For all windows. Each window can have its own fonts in its settings.")
        )
        families = [f for f in QFontDatabase.families() if not QFontDatabase.isPrivateFamily(f) and f[0] != "@"]
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        for column, text in enumerate((tr("Font"), tr("Size"), tr("Style")), 1):
            grid.addWidget(QLabel(text), 0, column)
        for row, part in enumerate(parts, 1):
            grid.addWidget(QLabel(labels[part]), row, 0)
            for column, key in enumerate(_KEYS, 1):
                box = self._boxes[part, key] = QComboBox()
                box.addItem("")  # The default, see _refresh
                match key:
                    case "family":
                        box.setObjectName("fontFamilies")  # A long list, see style/app.qss
                        box.setMaxVisibleItems(20)
                        box.setItemDelegate(QStyledItemDelegate(box))  # Or the items look like those of a menu
                        box.view().setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
                        box.setMinimumContentsLength(16)
                        box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                        for family in families:
                            box.addItem(family, family)
                    case "size":
                        for size in _SIZES:
                            box.addItem(_text(key, size), size)
                    case _:
                        for bold in (False, True):
                            box.addItem(_text(key, bold), bold)
                box.activated.connect(lambda _, part=part, key=key: self._choose(part, key))
                grid.addWidget(box, row, column)
        self._reset = QPushButton(tr("Reset All to Default"))
        self._reset.clicked.connect(lambda: self._set({}))
        bottom = QHBoxLayout()
        bottom.addWidget(self._reset)
        bottom.addStretch()
        layout = QVBoxLayout(self)
        layout.addWidget(about)
        layout.addSpacing(4)
        layout.addLayout(grid)
        layout.addSpacing(4)
        layout.addLayout(bottom)
        layout.addStretch()
        self._refresh()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._refresh()  # The fonts of the app may have changed on the other page

    def _choose(self, part: str, key: str) -> None:
        font = {k: v for k, v in self._chosen.get(part, {}).items() if k != key}
        box = self._boxes[part, key]
        if box.currentIndex() > 0:
            font[key] = box.currentData()
        rest = {p: f for p, f in self._chosen.items() if p != part}
        self._set({**rest, part: font} if font else rest)

    def _set(self, chosen: Fonts) -> None:
        if chosen != self._chosen:
            self._chosen = chosen
            self._changed(chosen)
            self._refresh()

    def _refresh(self) -> None:
        for (part, key), box in self._boxes.items():
            default = fonts.inherited(part, self._chosen if self._window else None)[key]
            box.setItemText(0, tr("Default ({value})").format(value=_text(key, default)))
            value = self._chosen.get(part, {}).get(key)
            index = 0 if value is None else box.findData(value)
            if index < 0:  # For example a font that is no longer installed
                box.addItem(_text(key, value), value)
                index = box.count() - 1
            box.setCurrentIndex(index)
        self._reset.setEnabled(bool(self._chosen))


def _text(key: str, value: str | float | bool) -> str:
    match key:
        case "family":
            return value
        case "size":
            return f"{value:g} pt"
    return tr("Bold") if value else tr("Regular")
