"""Custom Copy: a menu with the parts of the selected names that the user's rules find, and its settings."""

from collections.abc import Callable

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QScrollArea, QToolButton, QVBoxLayout,
    QWidget,
)

from filerepo.core.copy_rules import CopyRule
from filerepo.core.entries import Entry
from filerepo.gui import symbols
from filerepo.gui.app import copy_lines, hint, literal
from filerepo.gui.i18n import tr
from filerepo.gui.listing_view import ListingView

_MAX_LABEL = 60  # Characters
_SAMPLE = "example-1.0.exe"


class CopyMenu(QMenu):
    """Opens beside the action that copies the names. Looks for the parts only then.

    By default, clicking an item with a submenu does no more than open that. So that it still copies
    the names, install this as an event filter on the context menu.
    """

    def __init__(
        self,
        parent: QWidget,
        action: QAction,
        view: ListingView,
        rules: Callable[[], list[CopyRule]],
        edit: Callable[[Entry | None], None],
    ) -> None:
        """edit: opens the settings to try the rules with this file."""
        super().__init__(parent)
        self._action = action
        action.setMenu(self)
        self._view = view
        self._rules = rules
        self._edit = edit
        self.aboutToShow.connect(self._fill)

    def eventFilter(self, menu, event) -> bool:
        match event.type():
            case QEvent.Type.MouseButtonRelease if event.button() == Qt.MouseButton.LeftButton:
                chosen = menu.actionAt(event.position().toPoint())
            case QEvent.Type.KeyPress if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                chosen = menu.activeAction()
            case _:
                chosen = None
        if chosen != self._action:
            return super().eventFilter(menu, event)
        self.close()
        menu.close()
        self._action.trigger()
        return True

    def _fill(self) -> None:
        self.clear()
        rules, entries = self._rules(), self._view.selected()
        for rule in rules:
            if found := rule.apply(entries):
                for texts in found:
                    self.addAction(_label(rule.name, texts), lambda texts=texts: copy_lines(texts))
                self.addSeparator()
        if rules and not self.actions():
            self.addAction(tr("No rule matches")).setEnabled(False)
            self.addSeparator()
        sample = entries[0] if entries else None
        self.addAction(symbols.icon(symbols.SETTINGS), tr("Edit Rules..."), lambda: self._edit(sample))


def _label(name: str, texts: list[str]) -> str:
    text = texts[0] if len(texts[0]) <= _MAX_LABEL else texts[0][:_MAX_LABEL] + "..."
    if len(texts) > 1:
        text = tr("{text} and {count} more").format(text=text, count=len(texts) - 1)
    return literal(f"{name}:  {text}" if name else text)


class CopyRulesPage(QWidget):
    """The settings page for the rules of a window."""

    def __init__(self, rules: list[CopyRule], changed: Callable[[list[CopyRule]], None]) -> None:
        super().__init__()
        self.setWindowTitle(tr("Custom Copy"))
        self._changed = changed
        self._saved = list(rules)
        self._rows: list[_Row] = []
        about = hint(tr(
            "Copies the parts of file names that match a regular expression, or only what its ( ) match. "
            "In the context menu of the files, only for this window."
        ))
        about.setWordWrap(True)
        self._sample = QLineEdit(_SAMPLE)
        self._sample_folder = ""  # The sample if it is a folder, whose name has no extension
        self._sample.textChanged.connect(self._update)
        sample = QHBoxLayout()
        sample.addWidget(QLabel(tr("Try with this name:")))
        sample.addWidget(self._sample, 1)

        content = QWidget()
        self._layout = QVBoxLayout(content)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(6)
        self._layout.addStretch()
        area = QScrollArea(objectName="plainArea", widgetResizable=True)  # For style/app.qss
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(content)
        add = QPushButton(tr("Add Rule"))
        add.clicked.connect(lambda: self.add(CopyRule()).name.setFocus())
        bottom = QHBoxLayout()
        bottom.addWidget(add)
        bottom.addStretch()

        layout = QVBoxLayout(self)
        layout.addWidget(about)
        layout.addSpacing(4)
        layout.addLayout(sample)
        layout.addSpacing(4)
        layout.addWidget(area, 1)
        layout.addLayout(bottom)
        for rule in rules or [CopyRule()]:
            self.add(rule)

    def set_sample(self, entry: Entry) -> None:
        self._sample_folder = entry.name if entry.is_dir else ""
        self._sample.setText(entry.name)
        self._update()

    def add(self, rule: CopyRule) -> _Row:
        row = _Row(rule)
        self._rows.append(row)
        self._layout.insertWidget(self._layout.count() - 1, row)
        row.name.textChanged.connect(self._update)
        row.pattern.textChanged.connect(self._update)
        row.extension.toggled.connect(self._update)
        row.up.clicked.connect(lambda: self._move(row, -1))
        row.down.clicked.connect(lambda: self._move(row, 1))
        row.remove.clicked.connect(lambda: self._remove(row))
        self._update()
        return row

    def _move(self, row: _Row, step: int) -> None:
        """The menu has the same order."""
        position = self._rows.index(row) + step
        self._rows.remove(row)
        self._rows.insert(position, row)
        self._layout.insertWidget(position, row)  # Takes it from its old place
        self._update()

    def _remove(self, row: _Row) -> None:
        self._rows.remove(row)
        row.hide()
        row.deleteLater()
        self._update()

    def _update(self) -> None:
        name = self._sample.text()
        sample = Entry("", name, name == self._sample_folder, 0, 0)
        for row in self._rows:
            row.show_result(sample)
            row.up.setEnabled(row is not self._rows[0])
            row.down.setEnabled(row is not self._rows[-1])
        rules = [r for row in self._rows if (r := row.rule()).pattern]
        if rules != self._saved:
            self._saved = rules
            self._changed(rules)


class _Row(QWidget):
    def __init__(self, rule: CopyRule) -> None:
        super().__init__()
        self.name = QLineEdit(rule.name, placeholderText=tr("Name"))
        self.name.setFixedWidth(100)
        self.pattern = QLineEdit(rule.pattern, placeholderText=tr("Regular expression"))
        self.extension = QCheckBox(tr("Extension"), toolTip=tr("Also search the extension"))
        self.extension.setChecked(rule.extension)
        self._result = QLabel()
        self._result.setFixedWidth(120)
        self._result.setTextFormat(Qt.TextFormat.PlainText)
        self.up = QToolButton(icon=symbols.icon(symbols.UP), toolTip=tr("Move Up"), autoRaise=True)
        self.down = QToolButton(icon=symbols.icon(symbols.DOWN), toolTip=tr("Move Down"), autoRaise=True)
        self.remove = QToolButton(icon=symbols.icon(symbols.CLOSE), toolTip=tr("Remove"), autoRaise=True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self.name)
        layout.addWidget(self.pattern, 1)
        layout.addWidget(self.extension)
        layout.addSpacing(6)
        layout.addWidget(QLabel("→"))
        layout.addWidget(self._result)
        buttons = QHBoxLayout()
        buttons.setSpacing(0)
        for button in (self.up, self.down, self.remove):
            button.setIconSize(QSize(12, 12))
            buttons.addWidget(button)
        layout.addLayout(buttons)

    def rule(self) -> CopyRule:
        return CopyRule(self.name.text().strip(), self.pattern.text(), self.extension.isChecked())

    def show_result(self, sample: Entry) -> None:
        rule = self.rule()
        if error := rule.check():
            text, tip = tr("Error"), tr("Invalid regular expression: {error}").format(error=error)
        else:
            text = tip = " | ".join(texts[0] for texts in rule.apply([sample]))
        self._result.setText(self._result.fontMetrics().elidedText(text or "-", Qt.TextElideMode.ElideRight, 118))
        self._result.setToolTip(tip)
        self._result.setEnabled(bool(text) and not error)
