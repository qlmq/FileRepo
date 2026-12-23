"""The settings page for the colors: the accent color, and the colors made from it."""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup, QColorDialog, QFormLayout, QHBoxLayout, QPushButton, QToolButton, QVBoxLayout,
    QWidget,
)

from filerepo.core import settings
from filerepo.gui import theme
from filerepo.gui.app import hint
from filerepo.gui.i18n import tr


class ColorsPage(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(tr("Colors"))
        self._hint = hint()
        self._buttons: dict[str, tuple[QToolButton, QToolButton]] = {}  # Name -> (color, automatic)
        form = QFormLayout()
        form.setVerticalSpacing(2)
        form.addRow(tr("Accent color"), AccentPicker())
        form.addRow("", self._hint)
        self._hint.setContentsMargins(0, 2, 0, 4)
        for name, label in (
            ("selection", tr("Selected files")),
            ("unfocused", tr("Selected files without the focus")),
            ("accent", tr("Current tab and frames")),
            ("base", tr("Background of lists")),
            ("window", tr("Background of windows")),
            ("field", tr("Buttons and menus")),
            ("hover", tr("Below the mouse")),
            ("line", tr("Lines")),
            ("handle", tr("Scroll bars")),
            ("text", tr("Text")),
            ("dim", tr("Less important text")),
        ):
            form.addRow(label, self._create_row(name, label))
        self._reset = QPushButton(tr("Set All from the Accent Color"))
        self._reset.clicked.connect(lambda: theme.choose_colors({}))
        bottom = QHBoxLayout()
        bottom.addWidget(self._reset)
        bottom.addStretch()
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addSpacing(4)
        layout.addLayout(bottom)
        layout.addStretch()
        self._refresh()

    def _create_row(self, name: str, label: str) -> QWidget:
        color = QToolButton(toolTip=tr("Choose a color"))
        color.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        color.clicked.connect(lambda: self._choose(name, label))
        automatic = QToolButton(text=tr("Automatic"), checkable=True)
        automatic.clicked.connect(lambda: self._set(name, None))
        self._buttons[name] = color, automatic
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(color)
        layout.addWidget(automatic)
        layout.addStretch()
        return row

    def _choose(self, name: str, label: str) -> None:
        color = QColorDialog.getColor(QColor(theme.current_colors()[name]), self, label)
        if color.isValid():
            self._set(name, color.name())

    def _set(self, name: str, color: str | None) -> None:
        colors = {k: v for k, v in theme.chosen_colors().items() if k != name}
        if color:
            colors[name] = color
        theme.choose_colors(colors)
        self._refresh()  # The button is checked or not, even if no color has changed

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.FontChange):
            self._refresh()

    def _refresh(self) -> None:
        colors, chosen = theme.current_colors(), theme.chosen_colors()
        for name, (color, automatic) in self._buttons.items():
            color.setFixedWidth(color.fontMetrics().horizontalAdvance("#dddddd") + 40)
            color.setIcon(_swatch(colors[name]))
            color.setText(colors[name])
            automatic.setChecked(name not in chosen)
        self._reset.setEnabled(bool(chosen))
        self._hint.setText(
            tr("The colors below are for the dark mode of Windows. The light mode has its own.") if theme.is_dark()
            else tr("The colors below are for the light mode of Windows. The dark mode has its own.")
        )


class AccentPicker(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._group = QButtonGroup(self)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        current = settings.get("accent", "")

        windows = self._add(layout, "")
        windows.setText(tr("Windows"))
        for color in theme.PRESETS:
            self._add(layout, color)
        self._custom = QToolButton(text=tr("Custom..."), checkable=True)
        self._custom.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._custom.clicked.connect(self._choose)
        self._group.addButton(self._custom)
        layout.addWidget(self._custom)
        layout.addStretch()
        self._show(current)

    def _add(self, layout: QHBoxLayout, color: str) -> QToolButton:
        button = QToolButton(checkable=True)
        button.setProperty("color", color)
        if color:
            button.setIcon(_swatch(color))
        button.clicked.connect(lambda: self._set(color))
        self._group.addButton(button)
        layout.addWidget(button)
        return button

    def _set(self, color: str) -> None:
        settings.put("accent", color)
        theme.update()
        self._show(color)

    def _show(self, color: str) -> None:
        button = next((b for b in self._group.buttons() if b.property("color") == color), self._custom)
        button.setChecked(True)
        self._custom.setIcon(_swatch(color) if button is self._custom else QIcon())

    def _choose(self) -> None:
        current = settings.get("accent", "")
        color = QColorDialog.getColor(QColor(current or theme.PRESETS[0]), self, tr("Accent color"))
        if color.isValid():
            self._set(color.name())
        else:
            self._show(current)


def _swatch(color: str) -> QIcon:
    pixmap = QPixmap(16, 16)
    pixmap.fill(QColor(color))
    painter = QPainter(pixmap)
    painter.setPen(QColor(128, 128, 128, 120))  # Or a color like the background would be invisible
    painter.drawRect(0, 0, 15, 15)
    painter.end()
    return QIcon(pixmap)
