"""The settings: pages about one window, if opened from one, and pages about the whole app.

Every change takes effect at once, so there is no OK or Cancel.
"""

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QListWidget, QListWidgetItem, QPushButton, QStackedWidget,
    QVBoxLayout, QWidget,
)

from filerepo.gui import fonts, theme
from filerepo.gui.colors_page import ColorsPage
from filerepo.gui.fonts_page import FontsPage
from filerepo.gui.general_page import GeneralPage
from filerepo.gui.i18n import tr
from filerepo.gui.index_page import IndexPage
from filerepo.gui.instance_window import InstanceWindow, Services
from filerepo.gui.thumbnails_page import ThumbnailsPage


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
        self._index_page = IndexPage(services, clean_up, set_follow_network)

        if window and (pages := window.settings_pages()):
            self._add_heading(window.instance.name)
            for page in pages:
                self._add_page(page)
        self._add_heading("FileRepo")
        self._add_page(GeneralPage())
        self._add_page(ColorsPage())
        self._add_page(FontsPage(fonts.PARTS, fonts.chosen(), theme.choose_fonts, window=False))
        self._add_page(self._index_page)
        self._add_page(ThumbnailsPage(services.thumbnails))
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
        self._index_page.repository_changed()

    def _add_heading(self, text: str) -> None:
        item = QListWidgetItem(text)
        item.setFlags(Qt.ItemFlag.NoItemFlags)
        self._names.addItem(item)

    def _add_page(self, page: QWidget) -> None:
        item = QListWidgetItem("   " + page.windowTitle())
        item.setData(Qt.ItemDataRole.UserRole, self._pages.addWidget(page))
        self._names.addItem(item)
