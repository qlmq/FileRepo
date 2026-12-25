from typing import Any

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QFrame, QToolButton, QVBoxLayout, QWidget

from filerepo.core import media
from filerepo.core.instances import Instance
from filerepo.core.listing import Column
from filerepo.gui import fonts, symbols
from filerepo.gui.app import literal
from filerepo.gui.collection_window import CollectionWindow
from filerepo.gui.grid.file_grid import FileGrid
from filerepo.gui.i18n import tr
from filerepo.gui.instance_window import Services
from filerepo.gui.listing_view import column_title

_COLUMNS = (Column.NAME, Column.MTIME, Column.SIZE, Column.FOLDER, Column.EXT)


class GridWindow(CollectionWindow):
    default_exts = media.IMAGES | media.VIDEOS
    font_parts = (fonts.ALL, "menus", "grid", "tree", "bars")

    def __init__(self, instance: Instance, services: Services) -> None:
        super().__init__(instance, services, FileGrid(services.thumbnails, services.large_icons))
        self.resize(1100, 750)
        state = instance.state
        self._list.set_layout(state.get("thumbnail_width", self._list.thumbnail_width), state.get("names", True))
        self._list.sort(Column[state.get("sort", "NAME")], state.get("descending", False))

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)
        layout.addWidget(self._list)
        layout.addWidget(self._filter)

        # The tree of folders pops up from a button, to leave the window to the thumbnails
        self._popup = QFrame(self, Qt.WindowType.Popup)
        self._popup.setFrameShape(QFrame.Shape.StyledPanel)
        layout = QVBoxLayout(self._popup)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._tree)
        self._folder_button = QToolButton(autoRaise=True, toolTip=tr("Choose a folder (Ctrl+L)"))
        self._folder_button.setArrowType(Qt.ArrowType.UpArrow)
        self._folder_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._folder_button.clicked.connect(self._choose_folder)
        self._tree.folder_changed.connect(self._show_folder)
        self._tree.itemClicked.connect(lambda *_: self._popup.hide())
        self._tree.itemActivated.connect(lambda *_: self._popup.hide())

        self.restore_geometry()
        self._start(content, left=[self._folder_button])
        self._show_folder()

    def add_menus(self) -> None:
        grid = self._list
        column, descending = grid.sorting()
        menu = self.add_menu(symbols.VIEW, tr("&View"))
        group = QActionGroup(self)
        for choice in _COLUMNS:
            act = menu.addAction(tr("Sort by {column}").format(column=column_title(choice)))
            act.setCheckable(True)
            act.setChecked(choice is column)
            act.triggered.connect(lambda _=False, choice=choice: grid.sort(choice, grid.sorting()[1]))
            group.addAction(act)
        act = menu.addAction(tr("Descending"))
        act.setCheckable(True)
        act.setChecked(descending)
        act.triggered.connect(lambda on: grid.sort(grid.sorting()[0], on))
        menu.addSeparator()
        # The key for "+" needs Shift on some keyboards. Do not ask for it
        act = menu.addAction(symbols.icon(symbols.ZOOM_IN), tr("Larger Thumbnails"), lambda: grid.zoom(1))
        act.setShortcuts(["Ctrl++", "Ctrl+=", "Ctrl+;"])
        act = menu.addAction(symbols.icon(symbols.ZOOM_OUT), tr("Smaller Thumbnails"), lambda: grid.zoom(-1))
        act.setShortcut("Ctrl+-")
        act = menu.addAction(tr("Show Names"))
        act.setCheckable(True)
        act.setChecked(grid.shows_names)
        act.triggered.connect(lambda on: grid.set_layout(grid.thumbnail_width, on))
        menu.addSeparator()
        act = menu.addAction(symbols.icon(symbols.FOLDER), tr("Choose Folder..."), self._choose_folder)
        act.setShortcut("Ctrl+L")

    def collect_state(self) -> dict[str, Any]:
        column, descending = self._list.sorting()
        return {
            **super().collect_state(),
            "thumbnail_width": self._list.thumbnail_width,
            "names": self._list.shows_names,
            "sort": column.name,
            "descending": descending,
        }

    def _choose_folder(self) -> None:
        self._popup.resize(min(420, self.width()), min(500, self.height() * 2 // 3))
        self._popup.move(self._folder_button.mapToGlobal(QPoint(0, -self._popup.height())))
        self._popup.show()
        self._tree.setFocus()
        self._tree.scrollToItem(self._tree.currentItem())

    def _show_folder(self) -> None:
        item = self._tree.currentItem()
        self._folder_button.setText(literal(item.text(0)) if item else tr("All"))

    def _rescan(self) -> None:
        self.services.thumbnails.retry()
        super()._rescan()
