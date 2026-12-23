"""The base of the windows that show all files below a set of folders at once."""

from collections.abc import Sequence
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QLabel, QMenu, QSizePolicy, QVBoxLayout, QWidget

from filerepo.core import fileops, paths
from filerepo.core.instances import Instance
from filerepo.core.listing import Listing
from filerepo.gui import symbols, tasks
from filerepo.gui.app import action, attempt, show_error
from filerepo.gui.contents_page import ContentsPage
from filerepo.gui.filter_bar import FilterBar, StatusBar
from filerepo.gui.folder_tree import FolderTree
from filerepo.gui.i18n import tr
from filerepo.gui.instance_window import InstanceWindow, Services, describe_error
from filerepo.gui.listing_view import ListingView, count_text
from filerepo.gui.operations import set_clipboard


class CollectionWindow(InstanceWindow):
    """Subclasses create their view, arrange the widgets and call _start."""

    default_exts: frozenset[str] = frozenset()  # Shown if the user has not chosen any. Empty: all files

    def __init__(self, instance: Instance, services: Services, view: ListingView) -> None:
        super().__init__(instance, services)
        self._folders: list[str] = list(instance.folders)
        self._exts: list[str] = instance.state.get("exts", [])
        self._shown_tree: tuple = ()  # (top folders, folders) currently in the tree
        self._subfolders = True  # Show what is below the folder selected in the tree, not only in it?
        self._generation = 0  # Tells results that are out of date
        self._list = view
        self._list.setDragEnabled(instance.state.get("drag", True))
        self.update_multiple()
        self._tree = FolderTree(services.icons)
        self._filter = FilterBar()
        self._count = QLabel()
        self._state = QLabel()

    def _start(self, content: QWidget, left: Sequence[QWidget] = (), right: Sequence[QWidget] = ()) -> None:
        """content fills the window, above a status bar with the number of files between left and right."""
        self._count.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)
        layout.addWidget(content, 1)
        layout.addWidget(StatusBar(6, *left, self._count, self._state, *right))
        self.setCentralWidget(central)

        self._create_actions()
        self._tree.folder_changed.connect(lambda: self._reload(keep_position=False))
        self._tree.middle_clicked.connect(lambda p: attempt(self, fileops.open_path, p))
        self._filter.changed.connect(self._list.set_filter)
        self._filter.left.connect(self._list.setFocus)
        self._list.filter_failed.connect(self._filter.show_error)
        self._list.opened.connect(lambda e: attempt(self, fileops.open_path, e.path))
        self._list.middle_clicked.connect(lambda e: fileops.reveal(e.path))
        self._list.view_changed.connect(lambda: self._count.setText(count_text(self._list)))

        self._register_folders()
        self._reload()
        self.repository_state_changed()
        self._list.setFocus()

    def _create_actions(self) -> None:
        self._open_action = action(self._list, tr("Open"), self._open, symbol=symbols.OPEN)
        self._reveal_action = action(
            self._list, tr("Show in Explorer"), self._list.reveal, "Ctrl+E", symbol=symbols.REVEAL
        )
        self._copy_action = action(
            self._list, tr("Copy"), self._copy, QKeySequence.StandardKey.Copy, symbol=symbols.COPY
        )
        self._copy_name_action = action(
            self._list, tr("Copy Name"), self._list.copy_names, "Ctrl+Shift+C", symbol=symbols.COPY_NAME
        )
        self._copy_path_action = action(
            self._list, tr("Copy Full Path"), self._list.copy_paths, symbol=symbols.COPY_PATH
        )
        self._copy_menu = self.create_copy_menu(self, self._copy_name_action, self._list)
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list.customContextMenuRequested.connect(self._show_menu)

        rescan = QAction(tr("&Rescan"), self, shortcut="F5")
        rescan.triggered.connect(lambda: self._rescan())
        self.menu_bar.add(symbols.RESCAN, rescan)
        self.add_menus()
        self.add_common_menus()
        self.add_window_option(tr("Allow Dragging Files"), self._list.dragEnabled(), self._list.setDragEnabled)
        find = action(self, tr("Filter"), self._filter.focus, QKeySequence.StandardKey.Find)
        find.setShortcutContext(Qt.ShortcutContext.WindowShortcut)

    # --- For subclasses ---

    def add_menus(self) -> None:
        """Add menus that only this kind of window has."""

    # --- InstanceWindow ---

    def collect_state(self) -> dict[str, Any]:
        return {"folders": self._folders, "exts": self._exts, "drag": self._list.dragEnabled()}

    def update_multiple(self) -> None:
        self._list.set_multiple(self.multiple)

    def first_shown(self) -> None:
        if not self._folders:
            self.services.show_settings(self)

    def settings_pages(self) -> list[QWidget]:
        page = ContentsPage(self._folders, self._exts, self.services.repository, bool(self.default_exts))
        page.folders_changed.connect(self._set_folders)
        page.exts_changed.connect(self._set_exts)
        return [page, *super().settings_pages()]

    def files_changed(self, root: str | None) -> None:
        if root is None or any(paths.overlaps(root, f) for f in self._folders):
            self._reload()

    def repository_state_changed(self) -> None:
        repository = self.services.repository

        def mine(root: str) -> bool:
            return any(paths.overlaps(root, f) for f in self._folders)

        errors = {r: e for r, e in repository.errors().items() if mine(r)}
        text = tr("Scanning...") if any(map(mine, repository.scanning())) else ""
        if errors:
            text += "  " + tr("Unavailable folders: {count}").format(count=len(errors))
        self._state.setText(text.strip())
        self._state.setToolTip("\n".join(f"{r}: {describe_error(e)}" for r, e in errors.items()))

    # --- Contents ---

    def _reload(self, keep_position: bool = True) -> None:
        """Show what the repository holds now."""
        self._generation += 1
        generation, folder = self._generation, self._tree.folder()
        belongs = paths.is_under if self._subfolders else paths.same
        exts = frozenset(self._exts) or self.default_exts
        roots, repository = paths.top_level(self._folders), self.services.repository

        def build() -> tuple[set[str], Listing]:
            shown = repository.files(roots)
            if exts:
                shown = [e for e in shown if e.ext in exts]
            folders = {e.parent for e in shown}
            if folder is not None:
                inside = {f for f in folders if belongs(f, folder)}
                shown = [e for e in shown if e.parent in inside]
            return folders, Listing(shown, match_path=True)

        def done(result: tuple[set[str], Listing]) -> None:
            if generation != self._generation:
                return
            folders, listing = result
            if self._shown_tree != (roots, folders):
                self._shown_tree = (roots, folders)
                self._tree.rebuild(roots, folders)
                if folder is not None and self._tree.folder() is None:
                    self._reload()  # The selected folder is gone, so "All" got selected
                    return
            self._list.set_listing(listing, keep_position)

        tasks.start(self, build, done, lambda e: show_error(self, tr("The list could not be shown."), str(e)))

    def _register_folders(self) -> None:
        repository, folders = self.services.repository, list(self._folders)
        tasks.start(
            self, lambda: repository.add_roots(folders), lambda _: None,
            lambda e: show_error(self, tr("The folders could not be added to the index."), str(e)),
        )

    # --- Commands ---

    def _set_folders(self, folders: list[str]) -> None:
        self._folders = folders
        self.save()
        self._register_folders()
        self._reload()
        self.repository_state_changed()

    def _set_exts(self, exts: list[str]) -> None:
        self._exts = exts
        self._reload()

    def _rescan(self) -> None:
        self.services.repository.rescan(self._folders)

    def _open(self) -> None:
        for entry in self._list.selected():
            if not attempt(self, fileops.open_path, entry.path):
                break

    def _copy(self) -> None:
        if files := self._list.selected_paths():
            set_clipboard(files, cut=False)

    def _show_menu(self, pos) -> None:
        if not self._list.selected():
            return
        menu = QMenu(self)
        menu.addActions([self._open_action, self._reveal_action])
        menu.addSeparator()
        menu.addActions([self._copy_action, self._copy_name_action, self._copy_path_action])
        menu.installEventFilter(self._copy_menu)
        menu.exec(self._list.viewport().mapToGlobal(pos))
        menu.deleteLater()
