from typing import Any

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QSplitter, QToolButton, QVBoxLayout, QWidget

from filerepo.core.instances import Instance
from filerepo.core.listing import Column
from filerepo.gui import fonts, symbols
from filerepo.gui.app import decode, encode
from filerepo.gui.collection_window import CollectionWindow
from filerepo.gui.file_list import FileList
from filerepo.gui.i18n import tr
from filerepo.gui.instance_window import Services

_COLUMNS = (Column.NAME, Column.SIZE, Column.MTIME, Column.FOLDER, Column.EXT)


class MixWindow(CollectionWindow):
    font_parts = (fonts.ALL, "menus", "list", "header", "tree", "bars")

    def __init__(self, instance: Instance, services: Services) -> None:
        super().__init__(instance, services, FileList(_COLUMNS, services.icons))
        self.resize(1000, 700)
        right = QWidget()
        layout = QVBoxLayout(right)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)
        layout.addWidget(self._list)
        layout.addWidget(self._filter)
        self._splitter = QSplitter(Qt.Orientation.Horizontal)
        self._splitter.addWidget(self._tree)
        self._splitter.addWidget(right)
        self._splitter.setStretchFactor(1, 1)
        self._splitter.setSizes([220, 780])

        self.restore_geometry()
        if "splitter" in instance.state:
            self._splitter.restoreState(decode(instance.state["splitter"]))
        if "columns" in instance.state:
            self._list.restore_columns(instance.state["columns"])
        self._subfolders = instance.state.get("subfolders", True)
        self._subfolders_button = QToolButton(
            text=tr("Include Subfolders"), toolTip=tr("Also show the files in the subfolders of the selected folder"),
            checkable=True, checked=self._subfolders, enabled=False, autoRaise=True,
        )
        self._subfolders_button.setIcon(symbols.icon(symbols.SUBFOLDERS))  # Shown instead of the text
        self._subfolders_button.setIconSize(QSize(14, 14))
        self._subfolders_button.setObjectName("subfolders")  # For style/app.qss
        self._subfolders_button.toggled.connect(self._set_subfolders)
        self._tree.folder_changed.connect(self._folder_changed)
        self._start(self._splitter, right=[self._subfolders_button])

    def collect_state(self) -> dict[str, Any]:
        return {
            **super().collect_state(),
            "splitter": encode(self._splitter.saveState()),
            "columns": self._list.save_columns(),
            "subfolders": self._subfolders,
        }

    def _set_subfolders(self, on: bool) -> None:
        self._subfolders = on
        self._reload()

    def _folder_changed(self) -> None:
        self._subfolders_button.setEnabled(self._tree.folder() is not None)  # "All" always shows everything
