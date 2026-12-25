"""The bars below a file list: the status bar, and above it the quick filter, hidden until it is needed."""

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QToolButton, QWidget

from filerepo.gui import theme
from filerepo.gui.i18n import tr


class FilterBar(QWidget):
    changed = Signal(str, bool)  # (text, is it a regular expression?)
    left = Signal()  # The user wants to go back to the list

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._text = QLineEdit(placeholderText=tr("Filter (spaces mean AND, Esc closes)"))
        self._text.setClearButtonEnabled(True)
        self._regex = QToolButton(text=".*", checkable=True, toolTip=tr("Regular expression"))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)
        layout.addWidget(self._text)
        layout.addWidget(self._regex)
        self._text.textChanged.connect(self._emit)
        self._regex.toggled.connect(self._emit)
        self.hide()

    def focus(self) -> None:
        self.show()
        self._text.setFocus()
        self._text.selectAll()

    def dismiss(self) -> None:
        """Hide the bar. This also clears it, so that no filter is active unnoticed."""
        self._text.clear()
        if self._text.hasFocus():
            self.left.emit()
        self.hide()

    def show_error(self, message: str) -> None:
        if message == self._text.toolTip():
            return
        colors = theme.current_colors()
        self._text.setStyleSheet(
            f"background: {colors['error']}; color: {colors['error_text']}" if message else ""
        )
        self._text.setToolTip(message)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        match event.key():
            case Qt.Key.Key_Escape:
                self.dismiss()
            case Qt.Key.Key_Return | Qt.Key.Key_Enter | Qt.Key.Key_Down:
                if self._text.text():
                    self.left.emit()
                else:
                    self.dismiss()
            case _:
                super().keyPressEvent(event)

    def _emit(self) -> None:
        self.changed.emit(self._text.text(), self._regex.isChecked())


class StatusBar(QWidget):
    """QStatusBar would add space above and below."""

    def __init__(self, space: int, *widgets: QWidget) -> None:
        """space: added to the height of the text. With 2, the bar is as high as a row of FileList."""
        super().__init__()
        self._space = space
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 0)
        for widget in widgets:
            layout.addWidget(widget)
        self.setAutoFillBackground(True)  # Panes have the color of the list
        self._update_height()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._update_height()

    def _update_height(self) -> None:
        self.setFixedHeight(max(self.fontMetrics().height() + self._space, 18))
