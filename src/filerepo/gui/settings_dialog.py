"""The settings: pages about one window, if opened from one, and pages about the whole app.

Every change takes effect at once, so there is no OK or Cancel.
"""

import os
from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QStackedWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from filerepo.core import fileops, log, media, paths, settings
from filerepo.core.listing import format_size
from filerepo.gui import autostart, fonts, i18n, tasks, theme
from filerepo.gui.app import attempt, hint, show_error
from filerepo.gui.colors_page import ColorsPage
from filerepo.gui.fonts_page import FontsPage
from filerepo.gui.i18n import tr
from filerepo.gui.instance_window import InstanceWindow, Services, describe_error
from filerepo.gui.thumbnails import ThumbnailProvider

DEFAULT_SIZE = 256  # Longest side of the stored thumbnails in pixels
DEFAULT_LIMIT = 512 * 1024 ** 2  # Bytes on disk for all thumbnails
_SIZES = (128, 256, 384, 512)
_LIMITS = (256, 512, 1024, 2048, 5120, 10240)  # MB


class SettingsDialog(QDialog):
    def __init__(
        self,
        services: Services,
        clean_up: Callable[[], None],
        set_follow_network: Callable[[bool], None],
        window: InstanceWindow | None,
    ) -> None:
        super().__init__(window)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(tr("Settings"))
        self.resize(680, 440)
        self._names = QListWidget()
        self._names.setFixedWidth(150)
        self._names.ensurePolished()  # Otherwise the rows keep the height they have without the style sheet
        self._pages = QStackedWidget()
        self._index_page = _IndexPage(services, clean_up, set_follow_network)

        if window and (pages := window.settings_pages()):
            self._add_heading(window.instance.name)
            for page in pages:
                self._add_page(page)
        self._add_heading("FileRepo")
        self._add_page(_GeneralPage())
        self._add_page(ColorsPage())
        self._add_page(FontsPage(fonts.PARTS, fonts.chosen(), theme.choose_fonts, window=False))
        self._add_page(self._index_page)
        self._add_page(_ThumbnailsPage(services.thumbnails))
        self._names.currentItemChanged.connect(
            lambda item: self._pages.setCurrentIndex(item.data(Qt.ItemDataRole.UserRole))
        )
        self._names.setCurrentRow(1)  # 0 is a heading

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.close)
        row = QHBoxLayout()
        row.addWidget(self._names)
        row.addWidget(self._pages, 1)
        layout = QVBoxLayout(self)
        layout.addLayout(row, 1)
        layout.addWidget(buttons)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)  # Return in a text field must not press any button

    def open_page(self, kind: type[QWidget]) -> QWidget | None:
        for row in range(self._names.count()):
            index = self._names.item(row).data(Qt.ItemDataRole.UserRole)
            if index is not None and isinstance(page := self._pages.widget(index), kind):
                self._names.setCurrentRow(row)
                return page
        return None

    def repository_changed(self) -> None:
        self._index_page.refresh()

    def _add_heading(self, text: str) -> None:
        item = QListWidgetItem(text)
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        self._names.addItem(item)

    def _add_page(self, page: QWidget) -> None:
        item = QListWidgetItem("   " + page.windowTitle())
        item.setData(Qt.ItemDataRole.UserRole, self._pages.addWidget(page))
        self._names.addItem(item)


class _GeneralPage(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(tr("General"))
        language = QComboBox()
        for code, name in i18n.languages().items():
            language.addItem(name, code)
        language.setCurrentIndex(language.findData(settings.get("language", "en")))
        language.activated.connect(lambda: settings.put("language", language.currentData()))
        closing = QComboBox()
        closing.addItem(tr("Hide it, and keep it in the tray menu"), "hide")
        closing.addItem(tr("Delete it and its settings"), "delete")
        closing.setCurrentIndex(closing.findData(settings.get("on_close", "hide")))
        closing.activated.connect(lambda: settings.put("on_close", closing.currentData()))

        self._autostart = QCheckBox(tr("Start with Windows"))
        self._autostart.setChecked(autostart.is_enabled())
        self._autostart.clicked.connect(self._set_autostart)
        data = QPushButton(tr("Open Data Folder"))
        data.clicked.connect(lambda: attempt(self, fileops.open_path, str(settings.data_dir())))
        self._log = QPushButton(tr("Open Error Log"))
        self._log.setEnabled(log.path().exists() and log.path().stat().st_size > 0)
        self._log.clicked.connect(lambda: attempt(self, fileops.open_path, str(log.path())))
        files = QHBoxLayout()
        files.setSpacing(6)
        files.addWidget(data)
        files.addWidget(self._log)
        files.addStretch()

        layout = QFormLayout(self)
        layout.setVerticalSpacing(10)
        layout.addRow(tr("Language"), language)
        layout.addRow("", hint(tr("Changes the next time FileRepo starts.")))
        layout.addRow(tr("Closing a window"), closing)
        layout.addRow("", self._autostart)
        layout.addRow(tr("Files"), files)

    def _set_autostart(self, on: bool) -> None:
        attempt(self, autostart.set_enabled, on)
        self._autostart.setChecked(autostart.is_enabled())


class _IndexPage(QWidget):
    def __init__(
        self,
        services: Services,
        clean_up: Callable[[], None],
        set_follow_network: Callable[[bool], None],
    ) -> None:
        super().__init__()
        self.setWindowTitle(tr("Index"))
        self._services = services
        self._generation = 0  # Tells results that are out of date
        self._tree = QTreeWidget()
        self._tree.setRootIsDecorated(False)
        self._tree.setHeaderLabels([tr("Folder"), tr("Files"), tr("Used by"), tr("State")])
        header = self._tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        rescan = QPushButton(tr("Rescan All"))
        rescan.clicked.connect(lambda: services.repository.rescan())
        clean = QPushButton(tr("Clean Up Unused Folders..."))
        clean.clicked.connect(lambda: clean_up())
        row = QHBoxLayout()
        row.addWidget(rescan)
        row.addWidget(clean)
        row.addStretch()
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("Folders in the index:")))
        layout.addWidget(self._tree)
        layout.addLayout(row)
        follow = QCheckBox(tr("Follow changes on network drives"))
        follow.setChecked(settings.get("follow_network", True))
        follow.clicked.connect(set_follow_network)
        layout.addSpacing(8)
        layout.addWidget(follow)
        layout.addWidget(hint(tr("If off, they are only read when FileRepo starts and when you rescan (F5).")))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh()

    def refresh(self) -> None:
        if not self.isVisible():
            return
        self._generation += 1
        generation, repository = self._generation, self._services.repository

        def count() -> list[tuple[str, int]]:
            return [(root, len(repository.files([root]))) for root in repository.roots()]

        def done(counts: list[tuple[str, int]]) -> None:
            if generation == self._generation:
                self._fill(counts)

        tasks.start(self, count, done, lambda _: None)

    def _fill(self, counts: list[tuple[str, int]]) -> None:
        repository = self._services.repository
        errors, scanning = repository.errors(), repository.scanning()
        self._tree.clear()
        for root, count in counts:
            users = [
                i.name for i in self._services.instances.all() if any(paths.same(root, f) for f in i.folders)
            ]
            # A folder inside another one is scanned along with that
            error = next((e for r, e in errors.items() if paths.is_under(root, r)), "")
            if any(paths.is_under(root, r) for r in scanning):
                state = tr("Scanning...")
            else:
                state = describe_error(error) if error else tr("OK")
            item = QTreeWidgetItem([root, f"{count:,}", ", ".join(users) or "-", state])
            item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            item.setToolTip(0, root)
            self._tree.addTopLevelItem(item)


class _ThumbnailsPage(QWidget):
    def __init__(self, thumbnails: ThumbnailProvider) -> None:
        super().__init__()
        self.setWindowTitle(tr("Thumbnails"))
        self._thumbnails = thumbnails
        self._size = QComboBox()
        for size in _SIZES:
            self._size.addItem(f"{size} px", size)
        self._size.setCurrentIndex(self._size.findData(settings.get("thumbnail_size", DEFAULT_SIZE)))
        self._size.activated.connect(self._set_size)
        self._limit = QComboBox()
        for limit in _LIMITS:
            self._limit.addItem(f"{limit} MB" if limit < 1024 else f"{limit // 1024} GB", limit * 1024 ** 2)
        self._limit.addItem(tr("Unlimited"), 0)
        self._limit.setCurrentIndex(self._limit.findData(settings.get("thumbnail_limit", DEFAULT_LIMIT)))
        self._limit.activated.connect(self._set_limit)

        self._program = QLineEdit(settings.get("ffmpeg", ""), placeholderText=tr("Search in PATH"))
        self._program.editingFinished.connect(self._set_program)
        browse = QPushButton(tr("Browse..."))
        browse.clicked.connect(self._browse)
        program = QHBoxLayout()
        program.setSpacing(6)
        program.addWidget(self._program)
        program.addWidget(browse)
        self._found = hint()
        self._usage = QLabel()
        clear = QPushButton(tr("Delete All Thumbnails"))
        clear.clicked.connect(self._clear)
        usage = QHBoxLayout()
        usage.setSpacing(6)
        usage.addWidget(self._usage)
        usage.addWidget(clear)
        usage.addStretch()

        layout = QFormLayout(self)
        layout.setVerticalSpacing(10)
        layout.addRow(tr("Size"), self._size)
        layout.addRow("", hint(tr("The longest side. Larger ones stay sharp when enlarged, but take more space.")))
        layout.addRow(tr("Maximum space"), self._limit)
        layout.addRow("", hint(tr("Those not used for the longest time are deleted first.")))
        layout.addRow("FFmpeg", program)
        layout.addRow("", self._found)
        layout.addRow(tr("In use"), usage)
        self._show_program()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._show_usage()

    def _show_usage(self) -> None:
        def done(usage: tuple[int, int]) -> None:
            count, size = usage
            self._usage.setText(f"{format_size(size)} ({tr('Items: {count}').format(count=f'{count:,}')})")

        tasks.start(self, self._thumbnails.store.usage, done, lambda _: None)

    def _set_size(self) -> None:
        settings.put("thumbnail_size", self._size.currentData())
        self._thumbnails.set_size(self._size.currentData())

    def _set_limit(self) -> None:
        limit, store = self._limit.currentData(), self._thumbnails.store
        settings.put("thumbnail_limit", limit)
        tasks.start(self, lambda: store.set_limit(limit), lambda _: self._show_usage(), lambda _: None)

    def _clear(self) -> None:
        tasks.start(
            self, self._thumbnails.clear, lambda _: self._show_usage(),
            lambda e: show_error(self, tr("The thumbnails could not be cleaned up."), str(e)),
        )

    def _browse(self) -> None:
        path = QFileDialog.getOpenFileName(self, "FFmpeg", self._program.text(), "ffmpeg.exe (*.exe)")[0]
        if path:
            self._program.setText(os.path.normpath(path))
            self._set_program()

    def _set_program(self) -> None:
        path = self._program.text().strip().strip('"')
        if path != settings.get("ffmpeg", ""):
            settings.put("ffmpeg", path)
            self._thumbnails.retry()
        self._show_program()

    def _show_program(self) -> None:
        found = media.find_ffmpeg()
        self._found.setText(
            tr("Found: {path}").format(path=found) if found
            else tr("Not found. Without it, videos and some image formats have no thumbnails.")
        )
