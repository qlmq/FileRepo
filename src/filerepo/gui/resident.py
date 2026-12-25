"""The resident process. It holds the only repository and opens all windows.

Every start of the program ends up here: if a resident process exists already, the new one
passes its request on and exits.
"""

import ctypes
import hashlib
import json
import os
import subprocess
import sys
import time

from PySide6.QtCore import QLockFile, QObject, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon, QWidget

from filerepo.core import log, paths, settings
from filerepo.core.entries import Entry
from filerepo.core.index import Index
from filerepo.core.instances import Instance, InstanceStore
from filerepo.core.repository import Repository
from filerepo.core.thumbnails import ThumbnailStore
from filerepo.gui import icon_files, symbols, tasks
from filerepo.gui.app import create_app, literal, show_error
from filerepo.gui.dock.window import DockWindow
from filerepo.gui.grid.window import GridWindow
from filerepo.gui.i18n import tr
from filerepo.gui.icons import IconProvider
from filerepo.gui.instance_window import InstanceWindow, Services
from filerepo.gui.mix.window import MixWindow
from filerepo.gui.operations import FileOperations
from filerepo.gui.settings_dialog import SettingsDialog
from filerepo.gui.taskbar import app_icon
from filerepo.gui.thumbnails import DEFAULT_LIMIT, DEFAULT_SIZE, ThumbnailProvider

_WINDOWS: dict[str, type[InstanceWindow]] = {"mix": MixWindow, "dock": DockWindow, "grid": GridWindow}
_TIMEOUT_MS = 2000
_AUTOSAVE_MS = 60_000
_REMEMBER_MS = 2000


def _server_name() -> str:
    return "FileRepo-" + hashlib.sha256(str(settings.data_dir()).lower().encode()).hexdigest()[:16]


def run(kind: str | None, name: str | None = None) -> int:
    """Open a window of this kind, see Resident.open.

    None: show the windows that were open last time, or the one used last if FileRepo is running already.
    """
    lock = QLockFile(str(settings.data_dir() / "resident.lock"))
    lock.setStaleLockTime(0)  # Never expires, but the lock of a dead process is ignored
    deadline = time.monotonic() + 10
    while not lock.tryLock(0):
        if _send(kind, name):
            return 0
        if time.monotonic() > deadline:
            create_app()
            show_error(None, tr("The running FileRepo does not respond."))
            return 1
        time.sleep(0.2)  # It may be starting up or exiting

    log.start()
    app = create_app()
    app.setQuitOnLastWindowClosed(False)
    resident = Resident(app)
    if kind:
        resident.open(kind, name)
    else:
        resident.restore_windows()
    code = app.exec()
    lock.unlock()
    if resident.restarting:
        _start_new_process()
    return code


def _start_new_process() -> None:
    ctypes.windll.user32.AllowSetForegroundWindow(-1)  # As in _send
    # Not filerepo-tray.exe, which may be missing after an update that failed
    subprocess.Popen(
        [sys.executable, "-P", "-m", "filerepo", "tray"], creationflags=subprocess.CREATE_NO_WINDOW
    )


def _send(kind: str | None, name: str | None) -> bool:
    socket = QLocalSocket()
    socket.connectToServer(_server_name())
    if not socket.waitForConnected(_TIMEOUT_MS):
        return False
    # Let the resident process bring its window to the front. It would only flash otherwise
    ctypes.windll.user32.AllowSetForegroundWindow(-1)
    socket.write(json.dumps([kind, name]).encode() + b"\n")
    return socket.waitForReadyRead(_TIMEOUT_MS) and socket.readAll().data() == b"ok\n"


class Resident(QObject):
    # Bring notifications from the repository's threads to the GUI thread
    _files_changed = Signal(object)
    _state_changed = Signal()

    def __init__(self, app: QApplication) -> None:
        super().__init__(app)
        self._app = app
        self._windows: dict[str, InstanceWindow] = {}  # By instance ID
        self.repository = Repository(
            Index(), self._files_changed.emit, self._state_changed.emit, settings.get("follow_network", True)
        )
        self.instances = InstanceStore()
        self._operations = FileOperations(self)
        store = ThumbnailStore(settings.get("thumbnail_limit", DEFAULT_LIMIT))
        self._thumbnails = ThumbnailProvider(store, settings.get("thumbnail_size", DEFAULT_SIZE), self)
        self._services = Services(
            self.repository, self.instances, IconProvider(self), IconProvider(self, large=True),
            self._thumbnails, self._operations, self.show_settings,
        )
        self._settings: SettingsDialog | None = None
        self.restarting = False  # Whether to start again after quitting
        self._quitting = False
        self._ending = False  # The user is signing out
        self._files_changed.connect(self._notify_files)
        self._state_changed.connect(self._notify_state)
        self._operations.folders_changed.connect(self.repository.refresh)
        self._operations.renamed.connect(self._renamed)

        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._accept)
        self._server.listen(_server_name())

        self._menu = QMenu(objectName="trayMenu")  # For style/app.qss
        self._menu.aboutToShow.connect(self._fill_menu)
        self._tray = QSystemTrayIcon(app.windowIcon(), self)
        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._tray_activated)
        self._tray.show()
        self._fill_menu()

        app.commitDataRequest.connect(lambda _: self._session_ending())
        autosave = QTimer(self, interval=_AUTOSAVE_MS)
        autosave.timeout.connect(self._save_windows)
        autosave.start()

        # Also keeps track while running, in case the process does not end regularly
        self._remember = QTimer(self, interval=_REMEMBER_MS, singleShot=True)
        self._remember.timeout.connect(self._remember_windows)
        app.aboutToQuit.connect(self._remember.stop)

        self._notify_state()
        self.repository.start()

    # --- Windows ---

    def open(self, kind: str, name: str | None = None) -> None:
        """Open the instance with this name, creating it if necessary. Without a name, open a new one."""
        self.show((name and self.instances.find(kind, name)) or self.instances.create(kind, name))

    def show(self, instance: Instance) -> None:
        self._ending = False  # Signing out was cancelled if this happens after it
        window = self._window(instance)
        if window is None:
            window = self._windows[instance.id] = _WINDOWS[instance.kind](instance, self._services)
            window.destroyed.connect(lambda: self._closed(instance, window))
            is_new = not instance.state
            self._remember.start()
            window.show()
            if is_new:
                QTimer.singleShot(0, window, window.first_shown)
        elif window.isMinimized():
            window.showNormal()
        window.raise_()
        window.activateWindow()

    def _window(self, instance: Instance) -> InstanceWindow | None:
        window = self._windows.get(instance.id)
        return window if window and not window.closing else None

    def _closed(self, instance: Instance, window: InstanceWindow) -> None:
        if self._windows.get(instance.id) is window:  # It may have been opened again already
            del self._windows[instance.id]
            if settings.get("on_close") == "delete" and not self._quitting and not self._ending:
                self.instances.delete(instance)
        self._remember.start()

    def _open_windows(self) -> list[InstanceWindow]:
        return [w for w in self._windows.values() if not w.closing]

    def restore_windows(self) -> None:
        """Show the windows that were open when the previous resident process ended.

        The very first start opens a Dock window, as the tray icon alone is easy to miss.
        """
        ids = settings.get("open_windows")
        if ids is None:
            self.open("dock")
            return
        for instance in self.instances.all():
            if instance.id in ids:
                self.show(instance)

    def show_last_used(self) -> None:
        """Bring the window used last to the front. If all are closed, open the one used last again."""
        instances = [w.instance for w in self._open_windows()] or self.instances.all()
        if instances:
            self.show(max(instances, key=lambda i: i.last_used))
        else:
            self.open("dock")

    def _remember_windows(self) -> None:
        if not self._quitting and not self._ending:
            settings.put("open_windows", [w.instance.id for w in self._open_windows()])

    def _save_windows(self) -> None:
        for window in self._open_windows():
            window.save()

    def show_settings(self, window: InstanceWindow | None, page: type[QWidget] | None = None) -> QWidget | None:
        """Show the settings of the app, and of this window if there is one.

        page: the page to begin with, which is returned.
        """
        if self._settings:
            self._settings.close()
        self._save_windows()  # The dialog shows which folders are used
        dialog = self._settings = SettingsDialog(
            self._services, self.clean_up, self._set_follow_network, window
        )

        def closed() -> None:
            if self._settings is dialog:
                self._settings = None

        dialog.destroyed.connect(closed)
        opened = dialog.open_page(page) if page else None
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return opened

    def _session_ending(self) -> None:
        # Windows may end the process without closing the windows first. If it does close them,
        # this must neither delete nor forget them
        self._remember_windows()
        self._ending = True
        self._save_windows()

    def _set_follow_network(self, follow: bool) -> None:
        settings.put("follow_network", follow)
        self.repository.set_follow_network(follow)
        for window in self._open_windows():
            window.update_watching()

    def quit(self) -> None:
        if self._operations.is_busy():
            show_error(None, tr("A file operation is in progress. Try again after it has finished."))
            return
        self._remember_windows()
        self._quitting = True  # Closing them now is not recorded
        if self._settings:
            self._settings.close()
        for window in self._open_windows():
            window.close()
        self._tray.hide()
        self._server.close()
        self.repository.close()
        self._thumbnails.close()
        self._app.quit()

    def restart(self) -> None:
        self.quit()
        self.restarting = self._quitting  # Not if it was refused

    # --- Tray ---

    def _fill_menu(self) -> None:
        menu = self._menu
        menu.clear()
        for instance in self.instances.all():
            text = instance.name
            if not text.lower().startswith(instance.kind):
                text += f" ({instance.kind.capitalize()})"
            icon = icon_files.load(self.instances.icon_path(instance))
            act = menu.addAction(
                app_icon(instance.kind) if icon.isNull() else icon, literal(text),
                lambda instance=instance: self.show(instance),
            )
            act.setCheckable(True)
            act.setChecked(self._window(instance) is not None)
        menu.addSeparator()
        menu.addAction(app_icon("mix"), tr("New Mix Window"), lambda: self.show(self.instances.create("mix")))
        menu.addAction(app_icon("dock"), tr("New Dock Window"), lambda: self.show(self.instances.create("dock")))
        menu.addAction(app_icon("grid"), tr("New Grid Window"), lambda: self.show(self.instances.create("grid")))
        menu.addSeparator()
        menu.addAction(symbols.icon(symbols.RESCAN), tr("Rescan All"), self.repository.rescan)
        menu.addAction(symbols.icon(symbols.SETTINGS), tr("Settings..."), lambda: self.show_settings(None))
        menu.addSeparator()
        menu.addAction(symbols.icon(symbols.RESTART), tr("Restart FileRepo"), self.restart)
        menu.addAction(symbols.icon(symbols.QUIT), tr("Quit"), self.quit)

    def _tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            closed = [i for i in self.instances.all("mix") if not self._window(i)]
            self.show(max(closed, key=lambda i: i.last_used) if closed else self.instances.create("mix"))

    def clean_up(self) -> None:
        """Offer to drop the folders that no instance uses, open or closed, from the index.

        Thumbnails of files that are not in the index are dropped without asking.
        """
        self._save_windows()
        used = self.instances.used_folders()
        unused = [r for r in self.repository.roots() if not any(paths.same(r, u) for u in used)]
        if not unused:
            self._clean_up_thumbnails()
            QMessageBox.information(None, "FileRepo", tr("There are no unused folders."))
            return
        answer = QMessageBox.question(
            None,
            tr("Clean Up Unused Folders"),
            tr("No window uses these folders. Remove them from the index? Your files are not affected.")
            + "\n\n" + "\n".join(unused),
        )
        if answer == QMessageBox.StandardButton.Yes:
            tasks.start(
                self, lambda: self.repository.set_roots(used), lambda _: self._clean_up_thumbnails(),
                lambda e: show_error(None, tr("The index could not be cleaned up."), str(e)),
            )

    def _clean_up_thumbnails(self) -> None:
        repository, store = self.repository, self._thumbnails.store
        tasks.start(
            self, lambda: store.keep_only(repository.files()), lambda _: None,
            lambda e: show_error(None, tr("The thumbnails could not be cleaned up."), str(e)),
        )

    def _renamed(self, path: str, old_name: str) -> None:
        """Keep the thumbnail of the file that has this path now."""
        try:
            info = os.stat(path)
        except OSError:
            return
        folder, name = os.path.split(path)
        self._thumbnails.store.rename(Entry(folder, old_name, False, info.st_size, info.st_mtime_ns), name)

    # --- Notifications ---

    def _notify_files(self, root: str | None) -> None:
        for window in self._open_windows():
            window.files_changed(root)
        self._notify_settings()

    def _notify_state(self) -> None:
        for window in self._open_windows():
            window.repository_state_changed()
        self._notify_settings()
        self._tray.setToolTip(
            "FileRepo - " + tr("Scanning...") if self.repository.scanning() else "FileRepo"
        )

    def _notify_settings(self) -> None:
        if self._settings:
            self._settings.repository_changed()

    # --- Requests from other processes ---

    def _accept(self) -> None:
        while socket := self._server.nextPendingConnection():
            socket.disconnected.connect(socket.deleteLater)
            socket.readyRead.connect(lambda socket=socket: self._receive(socket))
            self._receive(socket)  # What arrived along with the connection

    def _receive(self, socket: QLocalSocket) -> None:
        if not socket.canReadLine():
            return
        try:
            kind, name = json.loads(socket.readLine().data())
        except (TypeError, ValueError):
            return
        if kind not in (None, *_WINDOWS):
            return
        socket.write(b"ok\n")
        socket.flush()
        if kind:
            self.open(kind, str(name) if name else None)
        else:
            self.show_last_used()
