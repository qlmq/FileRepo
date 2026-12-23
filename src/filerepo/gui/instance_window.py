"""The base of all GUI windows. A window shows one instance and keeps its settings."""

import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QInputDialog, QMainWindow, QMenu, QMessageBox, QWidget

from filerepo.core.copy_rules import CopyRule
from filerepo.core.entries import Entry
from filerepo.core.instances import Instance, InstanceStore
from filerepo.core.repository import WATCH_LOST, Repository
from filerepo.gui import fonts, icon_files, symbols
from filerepo.gui.app import decode, encode, show_error
from filerepo.gui.copy_menu import CopyMenu, CopyRulesPage
from filerepo.gui.fonts import Fonts
from filerepo.gui.fonts_page import FontsPage
from filerepo.gui.i18n import tr
from filerepo.gui.icon_page import IconPage
from filerepo.gui.icons import IconProvider
from filerepo.gui.listing_view import ListingView
from filerepo.gui.operations import FileOperations
from filerepo.gui.taskbar import app_icon, app_id, set_window_id
from filerepo.gui.thumbnails import ThumbnailProvider
from filerepo.gui.title_bar import TitleBar


@dataclass
class Services:
    """What the resident process shares with every window."""

    repository: Repository
    instances: InstanceStore
    icons: IconProvider
    large_icons: IconProvider
    thumbnails: ThumbnailProvider
    operations: FileOperations
    show_settings: Callable[..., QWidget | None]  # See Resident.show_settings


def describe_error(error: str) -> str:
    """The text for an error reported by the repository. Those from Windows are translated already."""
    return tr("Watching was interrupted") if error == WATCH_LOST else error


class InstanceWindow(QMainWindow):
    font_parts: tuple[str, ...] = fonts.PARTS  # The parts of fonts.py that this kind of window has

    def __init__(self, instance: Instance, services: Services) -> None:
        super().__init__()
        self.instance = instance
        self.services = services
        self.closing = False
        self._used = False  # Activated since the last time it was saved
        self.multiple = instance.state.get("multiple", True)  # Whether several files can be selected at once
        self._fonts: Fonts = instance.state.get("fonts", {})  # Only those that differ from the app
        self._copy_rules = [CopyRule(**rule) for rule in instance.state.get("copy_rules", [])]
        self.setStyleSheet(fonts.style_sheet(self._fonts))
        self._icon_path = services.instances.icon_path(instance)
        self._has_icon = False  # Its own, instead of the one for this kind of window
        self._load_icon()
        self._title_bar = TitleBar(self)
        self.setMenuWidget(self._title_bar)
        self.menu_bar = self._title_bar.menu  # Not menuBar(), which would replace the title bar
        button = self._title_bar.settings
        button.setToolTip(tr("Settings (Ctrl+,)"))
        button.clicked.connect(lambda: self.services.show_settings(self))
        button.setShortcut("Ctrl+,")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._update_title()

    # --- For subclasses ---

    def collect_state(self) -> dict[str, Any]:
        """The settings to save. "folders" must list the folders needed in the repository."""
        raise NotImplementedError

    def files_changed(self, root: str | None) -> None:
        """Files changed in a registered folder (None: anywhere)."""

    def repository_state_changed(self) -> None:
        """A scan started or ended, or errors or registered folders changed."""

    def update_watching(self) -> None:
        """Following changes on network drives was turned on or off."""

    def update_multiple(self) -> None:
        """self.multiple changed."""
        raise NotImplementedError

    def first_shown(self) -> None:
        """Called once after a newly created instance is shown."""

    def settings_pages(self) -> list[QWidget]:
        """Pages for the settings dialog about this window. Their windowTitle is shown in the list."""
        return [
            FontsPage(self.font_parts, self._fonts, self._set_fonts, window=True),
            IconPage(self, self._has_icon, self._set_icon),
            CopyRulesPage(self._copy_rules, self._set_copy_rules),
        ]

    # --- Settings ---

    def restore_geometry(self) -> None:
        if geometry := self.instance.state.get("geometry"):
            self.restoreGeometry(decode(geometry))

    def save(self) -> None:
        state = {
            **self.collect_state(),
            "multiple": self.multiple,
            "fonts": self._fonts,
            "copy_rules": [asdict(rule) for rule in self._copy_rules],
            "geometry": encode(self.saveGeometry()),
        }
        if state != self.instance.state or self._used:
            self._used = False
            self.instance.state = state
            self.services.instances.save(self.instance)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self.instance.last_used = time.time()
            self._used = True

    def add_common_menus(self) -> None:
        menu = self.window_menu = self.add_menu(symbols.WINDOW, tr("&Window"))
        self.add_window_option(tr("Select Multiple Files"), self.multiple, self._set_multiple)
        menu.addSeparator()
        menu.addAction(symbols.icon(symbols.RENAME), tr("Rename..."), self._rename)
        delete = menu.addAction(symbols.icon(symbols.DELETE), tr("Close and Delete..."), self._delete)
        delete.setShortcut("Ctrl+Shift+Q")

    def add_menu(self, symbol: str, text: str) -> QMenu:
        """Add a menu to the menu bar."""
        menu = QMenu(text, self)
        self.menu_bar.add(symbol, menu)
        return menu

    def create_copy_menu(self, parent: QWidget, action: QAction, view: ListingView) -> CopyMenu:
        """Give action a menu with what the rules of this window find in the names of the files selected in view."""
        return CopyMenu(parent, action, view, lambda: self._copy_rules, self._edit_copy_rules)

    def add_window_option(self, text: str, checked: bool, changed: Callable[[bool], None]) -> None:
        """Add a check box to the top of the Window menu."""
        option = QAction(text, self, checkable=True, checked=checked)
        option.triggered.connect(lambda on: changed(on))
        actions = self.window_menu.actions()
        self.window_menu.insertAction(actions[0] if actions else None, option)

    def _set_multiple(self, multiple: bool) -> None:
        self.multiple = multiple
        self.update_multiple()

    def _edit_copy_rules(self, sample: Entry | None) -> None:
        page = self.services.show_settings(self, CopyRulesPage)
        if sample:
            page.set_sample(sample)

    def _set_copy_rules(self, rules: list[CopyRule]) -> None:
        self._copy_rules = rules

    def _set_fonts(self, chosen: Fonts) -> None:
        self._fonts = chosen
        self.setStyleSheet(fonts.style_sheet(chosen))

    def _load_icon(self) -> None:
        icon = icon_files.load(self._icon_path)
        self._has_icon = not icon.isNull()
        self.setWindowIcon(icon if self._has_icon else app_icon(self.instance.kind))

    def _set_icon(self, image: str | None) -> None:
        """Keeps a copy of the image. None: go back to the icon for this kind of window."""
        if image is None:
            self._icon_path.unlink(missing_ok=True)
        elif not icon_files.convert(image, self._icon_path):
            raise ValueError(tr("This file could not be read as an image."))
        self._load_icon()
        self._update_window_id()

    def _update_window_id(self) -> None:
        instance = self.instance
        set_window_id(int(self.winId()), app_id(instance.kind, instance.id if self._has_icon else ""))

    def _update_title(self) -> None:
        self.setWindowTitle(f"{self.instance.name} - FileRepo")

    def _rename(self) -> None:
        name, ok = QInputDialog.getText(
            self, tr("Rename Window"), tr("Name"), text=self.instance.name
        )
        name = name.strip()
        if not ok or not name:
            return
        other = self.services.instances.find(self.instance.kind, name)
        if other and other is not self.instance:
            show_error(self, tr("This name is already in use."))
            return
        self.instance.name = name
        self.services.instances.save(self.instance)
        self._update_title()

    def _delete(self) -> None:
        answer = QMessageBox.question(
            self,
            tr("Close and Delete"),
            tr('Close "{name}" and delete its settings? Your files are not affected.').format(name=self.instance.name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes and self.close():
            self.services.instances.delete(self.instance)

    def nativeEvent(self, event_type, message):
        return self._title_bar.native_event(message) or super().nativeEvent(event_type, message)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not event.spontaneous():
            self._update_window_id()

    def closeEvent(self, event) -> None:
        if self.services.operations.is_busy(self):
            show_error(self, tr("A file operation is in progress. Close the window after it has finished."))
            event.ignore()
            return
        self.save()
        self.services.instances.save(self.instance)  # Records when it was last used
        self.closing = True
        set_window_id(int(self.winId()), None)
        super().closeEvent(event)
