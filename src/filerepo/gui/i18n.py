"""Translation of the user interface.

The English text in the code is the key. translations/<language>.json maps it to the
translation, and "@language" to the name shown in the language menu. Texts without a
translation stay in English. Fill in values after translating, so that the key is constant:
tr("Delete {count} items?").format(count=n)
"""

import json
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QLibraryInfo, QTranslator

FOLDER = Path(__file__).parent / "translations"
NAME_KEY = "@language"

_texts: dict[str, str] = {}


def tr(text: str) -> str:
    return _texts.get(text, text)


def read(code: str) -> dict[str, str]:
    return json.loads((FOLDER / f"{code}.json").read_text("utf-8"))


def languages() -> dict[str, str]:
    """Language codes and their names."""
    found = {path.stem: read(path.stem)[NAME_KEY] for path in sorted(FOLDER.glob("*.json"))}
    return {"en": "English", **found}


def install(code: str) -> None:
    """Switch to a language. Call this before creating any window."""
    if code == "en" or code not in languages():
        return
    _texts.update(read(code))
    # Standard buttons and the like are translated by Qt
    app = QCoreApplication.instance()
    translator = QTranslator(app)
    if translator.load(f"qtbase_{code}", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
        app.installTranslator(translator)
