import os
from typing import Any

import PySide6QtAds as ads
from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu

from filerepo.core import paths
from filerepo.core.instances import Instance
from filerepo.gui import fonts, symbols
from filerepo.gui.app import copy_lines, decode, encode, literal
from filerepo.gui.dock.pane import FolderPane
from filerepo.gui.i18n import tr
from filerepo.gui.instance_window import InstanceWindow, Services

_Flag = ads.CDockManager.eConfigFlag
_Feature = ads.CDockWidget.DockWidgetFeature


def _is_locked(dock: ads.CDockWidget) -> bool:
    return not dock.features() & _Feature.DockWidgetClosable


def _set_locked(dock: ads.CDockWidget, locked: bool) -> None:
    """A locked pane has no close button, and nothing but closing the window closes it."""
    dock.setFeature(_Feature.DockWidgetClosable, not locked)


class DockWindow(InstanceWindow):
    font_parts = (fonts.ALL, "menus", "tabs", "list", "header", "bars")

    def __init__(self, instance: Instance, services: Services) -> None:
        super().__init__(instance, services)
        self.resize(1200, 750)
        self._docks: list[ads.CDockWidget] = []
        self._active: ads.CDockWidget | None = None
        self._next_id = 1
        services.operations.starting.connect(self._release_folders)
        services.operations.folders_changed.connect(self._reload_folders)

        ads.CDockManager.setConfigFlags(ads.CDockManager.DefaultOpaqueConfig)
        for flag in (_Flag.AllTabsHaveCloseButton, _Flag.AlwaysShowTabs, _Flag.FocusHighlighting,
                     _Flag.MiddleMouseButtonClosesTab, _Flag.EqualSplitOnInsertion):
            ads.CDockManager.setConfigFlag(flag, True)
        self._manager = ads.CDockManager(self)
        self._clear_style()
        self._manager.focusedDockWidgetChanged.connect(self._focus_changed)
        self._manager.dockAreaCreated.connect(lambda area: area.titleBar().installEventFilter(self))

        self._create_menu()
        self.restore_geometry()
        self._restore_panes()

    def _create_menu(self) -> None:
        menu = self._pane_menu = self.add_menu(symbols.PANE, tr("&Pane"))
        right, down = ads.RightDockWidgetArea, ads.BottomDockWidgetArea
        for symbol, text, slot, key in (
            (symbols.ADD, tr("New Tab"), self._new_tab, "Ctrl+T"),
            (symbols.SPLIT_RIGHT, tr("Split Right"), lambda: self._split(right), "Ctrl+Shift+Right"),
            (symbols.SPLIT_DOWN, tr("Split Down"), lambda: self._split(down), "Ctrl+Shift+Down"),
        ):
            menu.addAction(symbols.icon(symbol), text, slot).setShortcut(key)
        menu.addSeparator()
        menu.addAction(
            symbols.icon(symbols.COLUMN_WIDTHS), tr("Apply Column Widths to Other Panes"),
            lambda: self._share_widths(self._active),
        )
        self._lock_action = menu.addAction(tr("Lock"))
        self._lock_action.setCheckable(True)
        self._lock_action.triggered.connect(lambda locked: _set_locked(self._active, locked))
        menu.addAction(symbols.icon(symbols.CLOSE), tr("Close"), self._close_active).setShortcut("Ctrl+W")
        menu.aboutToShow.connect(self._update_menu)
        self._places = self.add_menu(symbols.FOLDER, tr("P&laces"))
        self._places.aboutToShow.connect(self._fill_places)
        self.add_common_menus()

    def _update_menu(self) -> None:
        locked = self._active is not None and _is_locked(self._active)
        self._lock_action.setEnabled(self._active is not None)
        self._lock_action.setChecked(locked)
        for act in self._pane_menu.actions():
            if act.menu():
                self._pane_menu.removeAction(act)  # The options of the pane that was active before
        if self._active:
            self._pane_menu.insertMenu(self._lock_action, self._active.widget().options)

    def _fill_places(self) -> None:
        self._places.clear()
        for symbol, group in (
            (symbols.FOLDER, self.services.repository.roots()),
            (symbols.DRIVE, os.listdrives()),
        ):
            for folder in group:
                self._places.addAction(symbols.icon(symbol), literal(folder), lambda folder=folder: self._go(folder))
            self._places.addSeparator()

    # --- InstanceWindow ---

    def collect_state(self) -> dict[str, Any]:
        panes = [dock.widget() for dock in self._docks]
        return {
            "folders": [f for pane in panes if (f := pane.indexed_folder())],
            "panes": [
                {"name": d.objectName(), "locked": _is_locked(d), **d.widget().save_state()} for d in self._docks
            ],
            "layout": encode(self._manager.saveState()),
        }

    def files_changed(self, root: str | None) -> None:
        for dock in self._docks:
            dock.widget().files_changed(root)

    def repository_state_changed(self) -> None:
        for dock in self._docks:
            dock.widget().repository_state_changed()

    def update_watching(self) -> None:
        for dock in self._docks:
            dock.widget().update_watching()

    def update_multiple(self) -> None:
        for dock in self._docks:
            dock.widget().set_multiple(self.multiple)

    # --- Panes ---

    def _create_dock(self, folder: str, state: dict[str, Any] | None = None, name: str = "") -> ads.CDockWidget:
        if not name:
            name = f"pane{self._next_id}"
        self._next_id = max(self._next_id, int(name.removeprefix("pane")) + 1)
        pane = FolderPane(self.services, self)
        pane.set_multiple(self.multiple)
        dock = ads.CDockWidget(self._manager, folder)
        dock.setObjectName(name)  # Identifies the pane when the layout is restored
        dock.setFeature(_Feature.DockWidgetDeleteOnClose, True)
        dock.setWidget(pane, ads.CDockWidget.ForceNoScrollArea)
        self._docks.append(dock)

        def folder_changed(path: str) -> None:
            dock.setWindowTitle(os.path.basename(path) or path)
            dock.setTabToolTip(path)

        pane.folder_changed.connect(folder_changed)
        pane.new_tab_requested.connect(lambda path: self._open_tab(path, dock))
        pane.share_widths_requested.connect(lambda: self._share_widths(dock))
        dock.closed.connect(lambda: self._closed(dock))
        dock.tabWidget().clicked.connect(lambda: QTimer.singleShot(0, pane, pane.setFocus))  # Once it is shown
        dock.tabWidget().installEventFilter(self)
        if state:
            pane.restore_state(state)
        pane.navigate(folder)
        return dock

    def _closed(self, dock: ads.CDockWidget) -> None:
        if dock in self._docks:
            self._docks.remove(dock)
        if self._active is dock:
            area = dock.dockAreaWidget()
            beside = area.currentDockWidget() if area else None
            if beside not in self._docks:
                beside = self._docks[-1] if self._docks else None
            self._active = beside

    def _focus_changed(self, _old, new: ads.CDockWidget | None) -> None:
        # The highlighted pane. Clicking a tab also highlights its pane, without moving the keyboard focus.
        if new in self._docks:
            self._active = new

    def _current(self) -> tuple[str, dict[str, Any] | None]:
        """The folder and options that a new pane takes over from the active one."""
        if self._active is None:
            return os.path.expanduser("~"), None
        pane = self._active.widget()
        return pane.folder, pane.save_state()

    def _open_tab(self, folder: str, beside: ads.CDockWidget | None) -> None:
        state = beside.widget().save_state() if beside else None
        dock = self._create_dock(folder, state)
        if beside:
            self._manager.addDockWidgetTabToArea(dock, beside.dockAreaWidget())
        else:
            self._manager.addDockWidget(ads.CenterDockWidgetArea, dock)
        self._activate(dock)

    def _new_tab(self) -> None:
        self._open_tab(self._current()[0], self._active)

    def _split(self, side) -> None:
        dock = self._create_dock(*self._current())
        self._manager.addDockWidget(side, dock, self._active.dockAreaWidget() if self._active else None)
        self._activate(dock)

    def _share_widths(self, source: ads.CDockWidget | None) -> None:
        """Give all panes of this window, also those in the background, the column widths of one."""
        for dock in self._docks:
            if source and dock is not source:
                dock.widget().copy_widths(source.widget())

    def _close_active(self) -> None:
        if self._active and not _is_locked(self._active):
            self._active.closeDockWidget()
            if self._active:
                self._activate(self._active)

    def _activate(self, dock: ads.CDockWidget) -> None:
        self._active = dock
        dock.setAsCurrentTab()
        dock.widget().setFocus()

    def _go(self, folder: str) -> None:
        if self._active:
            self._active.widget().navigate(folder)
        else:
            self._open_tab(folder, None)

    def _release_folders(self, targets: list[str]) -> None:
        for dock in self._docks:
            dock.widget().release(targets)

    def _reload_folders(self, folders: list[str]) -> None:
        for dock in self._docks:
            pane = dock.widget()
            if not pane.is_watching() or any(paths.same(pane.folder, f) for f in folders):
                pane.reload()

    def _restore_panes(self) -> None:
        state = self.instance.state
        for pane in state.get("panes", []):
            dock = self._create_dock(pane["folder"], pane, pane["name"])
            self._manager.addDockWidget(ads.RightDockWidgetArea, dock)
            _set_locked(dock, pane.get("locked", False))
        if self._docks:
            self._manager.restoreState(decode(state["layout"]))
        else:
            self._open_tab(os.path.expanduser("~"), None)
            self._split(ads.RightDockWidgetArea)
        self._activate(self._docks[0])

    def eventFilter(self, watched, event) -> bool:
        """Events of the tabs and of the bars that hold them."""
        match event.type():
            case QEvent.Type.MouseButtonDblClick if isinstance(watched, ads.CDockAreaTitleBar):
                # Only blank space lets this through to the bar, which would detach all its panes
                if event.button() == Qt.MouseButton.LeftButton:
                    dock = watched.dockAreaWidget().currentDockWidget()
                    self._open_tab(dock.widget().folder, dock)
                return True
            case QEvent.Type.ContextMenu if isinstance(watched, ads.CDockWidgetTab):
                menu = self._create_tab_menu(watched)
                menu.exec(event.globalPos())
                menu.deleteLater()
                return True
        return super().eventFilter(watched, event)

    def _create_tab_menu(self, tab: ads.CDockWidgetTab) -> QMenu:
        dock = tab.dockWidget()
        menu = tab.buildContextMenu(None)
        lock = QAction(tr("Lock"), menu, checkable=True, checked=_is_locked(dock))
        lock.triggered.connect(lambda locked: _set_locked(dock, locked))
        copy = QAction(symbols.icon(symbols.COPY_PATH), tr("Copy Full Path"), menu)
        copy.triggered.connect(lambda: copy_lines([dock.widget().folder]))
        first = menu.actions()[0]
        menu.insertActions(first, [copy, lock])
        menu.insertSeparator(first)
        return menu

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and not self.closing:
            QTimer.singleShot(0, self._manager, self._clear_style)

    def _clear_style(self) -> None:
        """Remove the style sheet that QtAds sets at the start and for other colors. Ours is in style/app.qss."""
        if self._manager.styleSheet():
            self._manager.setStyleSheet("")

    def closeEvent(self, event) -> None:
        super().closeEvent(event)
        if event.isAccepted():
            self._manager.deleteLater()  # Closes floating panes too
