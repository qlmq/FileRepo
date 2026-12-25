"""Custom Copy: a menu with the parts of the selected names that the user's rules find."""

from collections.abc import Callable

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QWidget

from filerepo.core.copy_rules import CopyRule
from filerepo.core.entries import Entry
from filerepo.gui import symbols
from filerepo.gui.app import copy_lines, literal
from filerepo.gui.i18n import tr
from filerepo.gui.listing_view import ListingView

_MAX_LABEL = 60  # Characters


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
