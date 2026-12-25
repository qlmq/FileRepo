"""The commands for the selected files that all windows have."""

from collections.abc import Callable, Sequence

from PySide6.QtCore import QPoint
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QMenu, QMessageBox, QWidget

from filerepo.core import fileops
from filerepo.core.copy_rules import CopyRule
from filerepo.core.entries import Entry
from filerepo.gui import symbols
from filerepo.gui.app import action, attempt
from filerepo.gui.copy_menu import CopyMenu
from filerepo.gui.i18n import tr
from filerepo.gui.listing_view import ListingView

_MANY = 15  # Opening more than this at once is probably a mistake


class FileActions:
    """The actions of one view."""

    def __init__(
        self,
        view: ListingView,
        rules: Callable[[], list[CopyRule]],
        edit_rules: Callable[[Entry | None], None],
    ) -> None:
        """rules, edit_rules: see CopyMenu."""
        self._view = view
        self.open = action(view, tr("Open"), view.open_selected, symbol=symbols.OPEN)
        self.reveal = action(view, tr("Show in Explorer"), view.reveal, "Ctrl+E", symbol=symbols.REVEAL)
        self.copy = action(view, tr("Copy"), view.copy_files, QKeySequence.StandardKey.Copy, symbol=symbols.COPY)
        self.copy_name = action(view, tr("Copy Name"), view.copy_names, "Ctrl+Shift+C", symbol=symbols.COPY_NAME)
        self.copy_path = action(view, tr("Copy Full Path"), view.copy_paths, symbol=symbols.COPY_PATH)
        self._copy_menu = CopyMenu(view, self.copy_name, view, rules, edit_rules)

    def show_menu(self, pos: QPoint, *groups: Sequence[QAction]) -> None:
        """Show a context menu at a place in the view, with lines between the groups of actions."""
        menu = QMenu(self._view)
        for group in groups:
            if menu.actions():
                menu.addSeparator()
            menu.addActions(group)
        menu.installEventFilter(self._copy_menu)
        menu.exec(self._view.viewport().mapToGlobal(pos))
        menu.deleteLater()


def confirm_opening(parent: QWidget, count: int) -> bool:
    """Ask before opening many files or folders at once."""
    if count <= _MANY:
        return True
    Button = QMessageBox.StandardButton
    question = tr("Open all {count} selected items?").format(count=f"{count:,}")
    return QMessageBox.question(parent, tr("Open"), question, Button.Yes | Button.Cancel, Button.Cancel) == Button.Yes


def open_files(parent: QWidget, files: Sequence[Entry]) -> None:
    """Open files with their programs, up to the first that fails. Otherwise there could be a message for each."""
    for entry in files:
        if not attempt(parent, fileops.open_path, entry.path):
            break
