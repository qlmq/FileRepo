"""The settings page about the folders in the index."""

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from filerepo.core import paths, settings
from filerepo.gui.app import hint
from filerepo.gui.i18n import tr
from filerepo.gui.instance_window import Services, describe_error
from filerepo.gui.loader import Loader


class IndexPage(QWidget):
    def __init__(
        self,
        services: Services,
        clean_up: Callable[[], None],
        set_follow_network: Callable[[bool], None],
    ) -> None:
        super().__init__()
        self.setWindowTitle(tr("Index"))
        self._services = services
        self._loader = Loader(self, self._load)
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
        self._load()

    def repository_changed(self) -> None:
        if self.isVisible():
            self._loader.changed()

    def _load(self) -> None:
        repository = self._services.repository

        def count() -> list[tuple[str, int]]:
            return [(root, len(repository.files([root]))) for root in repository.roots()]

        self._loader.load(count, self._fill, lambda _: None)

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
