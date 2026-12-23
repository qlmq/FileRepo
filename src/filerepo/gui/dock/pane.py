"""A pane showing one folder. Every pane has its own options."""

import os
from enum import StrEnum
from typing import Any

from PySide6.QtCore import QElapsedTimer, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QFocusEvent, QKeyEvent, QKeySequence
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from filerepo.core import fileops, paths
from filerepo.core.entries import Entry, read_dir
from filerepo.core.listing import Column, Listing
from filerepo.core.repository import reason
from filerepo.gui import symbols, tasks
from filerepo.gui.app import action, attempt
from filerepo.gui.dock.folder_watch import FolderWatch
from filerepo.gui.file_list import FileList
from filerepo.gui.filter_bar import FilterBar, StatusBar
from filerepo.gui.i18n import tr
from filerepo.gui.instance_window import InstanceWindow, Services, describe_error
from filerepo.gui.listing_view import count_text
from filerepo.gui.operations import set_clipboard

_COLUMNS = (Column.NAME, Column.MTIME, Column.SIZE, Column.EXT, Column.FOLDER)
_Key = QKeySequence.StandardKey
_SETTLE_MS = 200  # After a change, to handle a burst of changes at once
_RELOAD_MS = 1000  # Between reloads while changes keep coming, as from a file being written


class ViewMode(StrEnum):
    ALL = "all"  # Files and subfolders
    FILES = "files"  # Files only
    RECURSIVE = "recursive"  # Files in the folder and all subfolders, from the repository


class _AddressEdit(QLineEdit):
    left = Signal()  # The focus went elsewhere in the window
    canceled = Signal()

    def focusOutEvent(self, event: QFocusEvent) -> None:
        super().focusOutEvent(event)
        if event.reason() not in (Qt.FocusReason.PopupFocusReason, Qt.FocusReason.ActiveWindowFocusReason):
            self.left.emit()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.canceled.emit()
        else:
            super().keyPressEvent(event)


class FolderPane(QWidget):
    folder_changed = Signal(str)
    new_tab_requested = Signal(str)
    share_widths_requested = Signal()

    def __init__(self, services: Services, owner: InstanceWindow) -> None:
        """owner: self.window() differs from it while the pane floats."""
        super().__init__()
        self._services = services
        self._owner = owner
        self._folder = ""
        self._mode = ViewMode.ALL
        self._show_hidden = False
        self._back: list[str] = []
        self._forward: list[str] = []
        self._generation = 0  # Tells results that are out of date
        self._error = ""

        self._address = _AddressEdit()
        self._list = FileList(_COLUMNS, services.icons)
        self._list.enable_file_operations()
        self._list.set_column_visible(Column.EXT, False)
        self._list.set_column_visible(Column.FOLDER, False)
        self._filter = FilterBar()
        self._status = QLabel()
        self._status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)  # The button goes first

        self._address_bar = QWidget(objectName="addressBar")  # For fonts.py
        bar = QHBoxLayout(self._address_bar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(0)
        for text, tip, slot in (
            ("←", tr("Back (Alt+Left)"), self.go_back),
            ("→", tr("Forward (Alt+Right)"), self.go_forward),
            ("↑", tr("Up (Alt+Up)"), self.go_up),
        ):
            button = QToolButton(text=text, toolTip=tip, autoRaise=True)
            button.clicked.connect(lambda _=False, slot=slot: slot())
            bar.addWidget(button)
        bar.addWidget(self._address)
        self.options = self._create_options_menu()
        options = QToolButton(text=tr("View"), toolTip=tr("Options of this pane"), autoRaise=True)
        options.setObjectName("paneOptions")  # Flat enough for the status bar, see style/app.qss
        options.setIcon(symbols.icon(symbols.VIEW))
        options.setIconSize(QSize(14, 14))
        options.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        options.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        options.setMenu(self.options)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)
        layout.addWidget(self._address_bar)
        layout.addWidget(self._list)
        layout.addWidget(self._filter)
        layout.addWidget(StatusBar(2, self._status, options))
        self.setFocusProxy(self._list)

        # Follow changes made elsewhere. In recursive mode the repository does this instead
        self._watch = FolderWatch(self)
        self._unwatchable = ""  # The folder, if watching it has failed
        self._last_load = QElapsedTimer()
        self._reload_timer = QTimer(self, singleShot=True)
        self._watch.changed.connect(self._reload_soon)
        self._watch.lost.connect(self._watch_lost)
        self._reload_timer.timeout.connect(self.reload)

        self._address.returnPressed.connect(self._go_to_address)
        self._address.left.connect(self._update_address_bar)
        self._address.canceled.connect(self._cancel_address)
        self._filter.changed.connect(self._list.set_filter)
        self._filter.left.connect(self._list.setFocus)
        self._list.filter_failed.connect(self._filter.show_error)
        self._list.view_changed.connect(self._update_status)
        self._list.opened.connect(self._open)
        self._list.middle_clicked.connect(self._middle_clicked)
        self._list.files_dropped.connect(self._dropped)
        self._list.rename_requested.connect(self._rename)
        self._create_actions()

    def _create_options_menu(self) -> QMenu:
        menu = QMenu(tr("View"), self)
        menu.setIcon(symbols.icon(symbols.VIEW))
        group = QActionGroup(self)
        self._mode_actions = {
            ViewMode.ALL: menu.addAction(tr("Files and Folders")),
            ViewMode.FILES: menu.addAction(tr("Files Only")),
            ViewMode.RECURSIVE: menu.addAction(tr("Files in All Subfolders")),
        }
        for mode, act in self._mode_actions.items():
            act.setCheckable(True)
            act.setChecked(mode is self._mode)
            group.addAction(act)
            act.triggered.connect(lambda _=False, mode=mode: self._change_mode(mode))
        menu.addSeparator()
        self._hidden_action = action(self._list, tr("Show Hidden Files"), self._toggle_hidden, "Ctrl+H")
        self._hidden_action.setCheckable(True)
        menu.addAction(self._hidden_action)
        self._address_action = action(self, tr("Show Address Bar"), self._update_address_bar, "Ctrl+Shift+L")
        self._address_action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._address_action.setCheckable(True)
        self._address_action.setChecked(True)
        menu.addAction(self._address_action)
        return menu

    def _create_actions(self) -> None:
        owner = self._list
        separator = QAction(owner, separator=True)
        separator2 = QAction(owner, separator=True)
        self._tab_action = action(owner, tr("Open in New Tab"), self._open_in_tabs, symbol=symbols.ADD)
        copy_name = action(owner, tr("Copy Name"), owner.copy_names, "Ctrl+Shift+C", symbol=symbols.COPY_NAME)
        self._copy_menu = self._owner.create_copy_menu(self, copy_name, owner)
        self._item_actions = [
            action(owner, tr("Open"), self._open_selected, symbol=symbols.OPEN),
            self._tab_action,
            action(owner, tr("Show in Explorer"), owner.reveal, "Ctrl+E", symbol=symbols.REVEAL),
            separator,
            action(owner, tr("Cut"), lambda: self._copy(cut=True), _Key.Cut, symbol=symbols.CUT),
            action(owner, tr("Copy"), lambda: self._copy(cut=False), _Key.Copy, symbol=symbols.COPY),
            copy_name,
            action(owner, tr("Copy Full Path"), owner.copy_paths, symbol=symbols.COPY_PATH),
            separator2,
            action(owner, tr("Rename"), owner.edit_name, "F2", symbol=symbols.RENAME),
            action(owner, tr("Move to Recycle Bin"), self._recycle, "Del", symbol=symbols.DELETE),
            action(owner, tr("Delete Permanently"), self._delete, "Shift+Del", symbol=symbols.CLOSE),
        ]
        share = QAction(symbols.icon(symbols.COLUMN_WIDTHS), tr("Apply Column Widths to Other Panes"), owner)
        share.triggered.connect(lambda: self.share_widths_requested.emit())
        owner.header_actions.append(share)
        self._paste_action = action(owner, tr("Paste"), self._paste, _Key.Paste, symbol=symbols.PASTE)
        action(owner, tr("Up"), self.go_up, "Backspace")
        owner.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        owner.customContextMenuRequested.connect(self._show_menu)

        for text, slot, key in (
            (tr("Back"), self.go_back, "Alt+Left"),
            (tr("Forward"), self.go_forward, "Alt+Right"),
            (tr("Up"), self.go_up, "Alt+Up"),
            (tr("Reload"), self._reload_from_disk, "F5"),
            (tr("Filter"), self._filter.focus, "Ctrl+F"),
            (tr("Address"), self._focus_address, "Ctrl+L"),
        ):
            act = action(self, text, slot, key)
            act.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)

    # --- State ---

    @property
    def folder(self) -> str:
        return self._folder

    def indexed_folder(self) -> str | None:
        """The folder this pane needs in the repository, if any."""
        return self._folder if self._mode is ViewMode.RECURSIVE else None

    def save_state(self) -> dict[str, Any]:
        return {
            "folder": self._folder,
            "mode": self._mode.value,
            "hidden": self._show_hidden,
            "address_bar": self._address_action.isChecked(),
            "columns": self._list.save_columns(),
        }

    def restore_state(self, state: dict[str, Any]) -> None:
        self._mode = ViewMode(state.get("mode", ViewMode.ALL))
        self._mode_actions[self._mode].setChecked(True)
        self._show_hidden = state.get("hidden", False)
        self._hidden_action.setChecked(self._show_hidden)
        self._hidden_action.setEnabled(self._mode is not ViewMode.RECURSIVE)
        self._address_action.setChecked(state.get("address_bar", True))
        self._update_address_bar()
        if "columns" in state:
            self._list.restore_columns(state["columns"])

    def set_multiple(self, multiple: bool) -> None:
        self._list.set_multiple(multiple)

    def copy_widths(self, other: FolderPane) -> None:
        self._list.copy_widths(other._list)

    def _change_mode(self, mode: ViewMode) -> None:
        if mode is ViewMode.RECURSIVE and not self._confirm_indexing(self._folder):
            mode = self._mode
        self._mode_actions[mode].setChecked(True)
        if mode is self._mode:
            return
        self._list.set_column_visible(Column.FOLDER, mode is ViewMode.RECURSIVE)
        self._hidden_action.setEnabled(mode is not ViewMode.RECURSIVE)  # The index has no hidden files
        self._mode = mode
        self._unwatch()
        self._load()

    def _toggle_hidden(self) -> None:
        self._show_hidden = self._hidden_action.isChecked()
        self.reload()

    def _confirm_indexing(self, folder: str) -> bool:
        """Ask before a whole drive is added to the index by accident."""
        if os.path.dirname(folder) != folder or self._services.repository.covers(folder):
            return True
        answer = QMessageBox.question(
            self,
            tr("Files in All Subfolders"),
            tr("Add the whole drive {folder} to the index? This can take a while.").format(folder=folder),
        )
        return answer == QMessageBox.StandardButton.Yes

    # --- Navigation ---

    def navigate(self, folder: str) -> None:
        if self._folder and not paths.same(folder, self._folder):
            self._back.append(self._folder)
            self._forward.clear()
        self._show(folder)

    def go_back(self) -> None:
        if self._back:
            self._forward.append(self._folder)
            self._show(self._back.pop(), select=self._folder)

    def go_forward(self) -> None:
        if self._forward:
            self._back.append(self._folder)
            self._show(self._forward.pop())

    def go_up(self) -> None:
        parent = os.path.dirname(self._folder)
        if parent != self._folder:
            child = self._folder
            self._back.append(child)
            self._forward.clear()
            self._show(parent, select=child)

    def _go_to_address(self) -> None:
        if self._address.text().strip():
            self.navigate(paths.normalize(self._address.text()))
            self._list.setFocus()

    def _update_address_bar(self) -> None:
        self._address_bar.setVisible(self._address_action.isChecked())

    def _cancel_address(self) -> None:
        self._address.setText(self._folder)
        self._list.setFocus()

    def _focus_address(self) -> None:
        self._address_bar.show()  # If it is turned off, only until the focus leaves it
        self._address.setFocus()
        self._address.selectAll()

    # --- Contents ---

    def _show(self, folder: str, select: str | None = None) -> None:
        self._unwatch()
        self._unwatchable = ""
        self._folder = folder
        self._error = ""
        self._address.setText(folder)
        self._list.set_drop_folder(folder)
        self._filter.dismiss()
        self.folder_changed.emit(folder)
        if self._mode is ViewMode.RECURSIVE and not self._confirm_indexing(folder):
            self._change_mode(ViewMode.ALL)
        # What the repository knows can be shown without waiting for the drive
        known = [] if self._mode is ViewMode.RECURSIVE else self._services.repository.children(folder)
        self._list.set_listing(Listing(self._visible(known)), keep_position=False)
        self._load(select)

    def _visible(self, entries: list[Entry]) -> list[Entry]:
        return [e for e in entries if not e.is_dir] if self._mode is ViewMode.FILES else entries

    def _reload_soon(self) -> None:
        # Do not start the timer again if it is running, or steady changes would put off reloading forever
        if not self._reload_timer.isActive():
            since = self._last_load.elapsed() if self._last_load.isValid() else _RELOAD_MS
            self._reload_timer.start(max(_RELOAD_MS - since, _SETTLE_MS))

    def _watch_lost(self) -> None:
        self._unwatchable = self._folder  # Trying again at once might go on forever
        self._reload_soon()

    def _is_in_use(self) -> bool:
        """Whether new contents would get in the way of the user."""
        return self._list.is_editing() or self._list.is_selecting()

    def reload(self) -> None:
        if self._is_in_use():
            self._reload_timer.start(_SETTLE_MS)
        elif self._folder:
            self._load()

    def _reload_from_disk(self) -> None:
        self._unwatchable = ""
        if self._mode is ViewMode.RECURSIVE:
            self._services.repository.rescan([self._folder])
        self.reload()

    def _load(self, select: str | None = None) -> None:
        self._generation += 1
        self._last_load.start()
        generation, folder, hidden = self._generation, self._folder, self._show_hidden
        recursive, repository = self._mode is ViewMode.RECURSIVE, self._services.repository

        def read() -> Listing:
            if recursive:
                repository.add_roots([folder])
                return Listing(repository.files([folder]), match_path=True)
            return Listing(self._visible(read_dir(folder, hidden)))

        def done(listing: Listing) -> None:
            if generation != self._generation:
                return
            if self._is_in_use():
                self._reload_timer.start(_SETTLE_MS)
                return
            self._error = ""
            if set(listing.entries) != set(self._list.entries()):
                self._list.set_listing(listing)
            if select:
                self._list.select_path(select)
            if not recursive and repository.follows(folder) and folder not in (self._watch.folder(), self._unwatchable):
                self._watch.start(folder)
            self._update_status()

        def failed(error: Exception) -> None:
            if generation == self._generation:
                self._error = reason(error)
                self._list.set_listing(Listing([]))
                self._update_status()

        tasks.start(self, read, done, failed)

    def files_changed(self, root: str | None) -> None:
        if self._mode is ViewMode.RECURSIVE and (root is None or paths.overlaps(root, self._folder)):
            self.reload()

    def repository_state_changed(self) -> None:
        if self._mode is ViewMode.RECURSIVE:
            self._update_status()

    def _update_status(self) -> None:
        text, error = count_text(self._list), self._error
        if self._mode is ViewMode.RECURSIVE:
            repository = self._services.repository
            if any(paths.overlaps(r, self._folder) for r in repository.scanning()):
                text = tr("Scanning...") + "  " + text
            errors = repository.errors()
            error = next((describe_error(e) for r, e in errors.items() if paths.is_under(self._folder, r)), "")
        self._status.setText(tr("Unavailable: {reason}").format(reason=error) if error else text)

    def _unwatch(self) -> None:
        self._watch.stop()

    def update_watching(self) -> None:
        """Apply a change of the setting for network drives."""
        if not self._services.repository.follows(self._folder):
            self._unwatch()
        elif not self.is_watching():
            self.reload()

    def release(self, targets: list[str]) -> None:
        """Stop watching if in one of targets: Windows does not let the parent of a watched folder move."""
        if any(paths.is_under(self._folder, t) for t in targets):
            self._unwatch()

    def is_watching(self) -> bool:
        return bool(self._watch.folder())

    # --- Commands ---

    def _open(self, entry: Entry) -> None:
        if entry.is_dir:
            self.navigate(entry.path)
        else:
            attempt(self, fileops.open_path, entry.path)

    def _open_selected(self) -> None:
        for entry in self._list.selected():
            self._open(entry)

    def _open_in_tabs(self) -> None:
        for folder in [e.path for e in self._list.selected() if e.is_dir]:
            self.new_tab_requested.emit(folder)

    def _middle_clicked(self, entry: Entry) -> None:
        if entry.is_dir:
            self.new_tab_requested.emit(entry.path)
        else:
            fileops.reveal(entry.path)

    def _copy(self, cut: bool) -> None:
        if files := self._list.selected_paths():
            set_clipboard(files, cut)

    def _paste(self) -> None:
        self._services.operations.paste(self._owner, self._folder)

    def _recycle(self) -> None:
        if files := self._list.selected_paths():
            self._services.operations.recycle(self._owner, files)

    def _delete(self) -> None:
        if files := self._list.selected_paths():
            self._services.operations.delete_permanently(self._owner, files)

    def _rename(self, entry: Entry, name: str) -> None:
        # Let the editor close first, so that it does not stay open behind an error message
        def run() -> None:
            if self._services.operations.rename(self._owner, entry.path, name):
                self._load(select=paths.join(entry.parent, name))

        QTimer.singleShot(0, self, run)

    def _dropped(self, files: list[str], target: Entry | None, copy: bool) -> None:
        if target and not target.is_dir:
            attempt(self, fileops.launch_with, target.path, files)
        else:
            dest = target.path if target else self._folder
            self._services.operations.transfer(self._owner, files, dest, copy)

    def _show_menu(self, pos) -> None:
        menu = QMenu(self)
        self._tab_action.setVisible(any(e.is_dir for e in self._list.selected()))
        menu.addActions(self._item_actions if self._list.indexAt(pos).isValid() else [self._paste_action])
        menu.installEventFilter(self._copy_menu)
        menu.exec(self._list.viewport().mapToGlobal(pos))
        menu.deleteLater()

    def mousePressEvent(self, event) -> None:
        match event.button():
            case Qt.MouseButton.BackButton:
                self.go_back()
            case Qt.MouseButton.ForwardButton:
                self.go_forward()
            case _:
                super().mousePressEvent(event)
