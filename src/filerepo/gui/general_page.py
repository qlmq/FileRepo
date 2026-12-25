"""The settings page about the whole app that has no other place."""

from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QPushButton, QWidget

from filerepo.core import fileops, log, settings
from filerepo.gui import autostart, i18n
from filerepo.gui.app import attempt, hint
from filerepo.gui.i18n import tr


class GeneralPage(QWidget):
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
