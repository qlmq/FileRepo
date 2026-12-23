"""The fonts of the parts of the windows.

The user chooses them for the whole app, and a window can have its own. What is not chosen comes from
the next of these: the part in the window, all text in the window, the part in the app, all text in
the app, Windows. The style sheets of the app and of the windows do most of that: that of a window wins.
"""

from typing import TypedDict

from PySide6.QtWidgets import QApplication

from filerepo.core import settings


class Font(TypedDict, total=False):
    """What is missing is taken over from elsewhere."""

    family: str
    size: float  # Points
    bold: bool


type Fonts = dict[str, Font]  # By part

ALL = "all"
_SELECTORS = {  # Later ones win
    ALL: "QWidget",
    "menus": "TitleBar, QMenuBar, QMenu",
    "list": "FileList, FileList QLineEdit",
    "header": "FileList QHeaderView",
    "grid": "FileGrid",
    "tabs": "ads--CDockWidgetTab QLabel",
    "tree": "FolderTree",
    "bars": "#addressBar QWidget, FilterBar QWidget, StatusBar, StatusBar QWidget",
}
PARTS = tuple(_SELECTORS)


def chosen() -> Fonts:
    """The fonts that the user has chosen for the whole app."""
    return settings.get("fonts", {})


def inherited(part: str, window: Fonts | None = None) -> Font:
    """The font of a part if none is chosen for it, in a window with these fonts or in the whole app."""
    app = chosen()
    layers = [_system()]
    if window is not None:
        layers += [app.get(ALL, {}), app.get(part, {})]
        app = window
    if part != ALL:
        layers.append(app.get(ALL, {}))
    result: Font = {}
    for layer in layers:
        result |= layer
    return result


def app_style_sheet() -> str:
    # The font of all text is always complete: Qt does not reliably go back to a font that no rule sets
    fonts = chosen()
    return style_sheet({**fonts, ALL: _system() | fonts.get(ALL, {})})


def style_sheet(fonts: Fonts) -> str:
    return "\n".join(
        f"{selector} {{ {_rules(font)} }}"
        for part, selector in _SELECTORS.items() if (font := fonts.get(part))
    )


def _rules(font: Font) -> str:
    rules = []
    if "family" in font:
        rules.append(f'font-family: "{font["family"]}";')
    if "size" in font:
        rules.append(f"font-size: {font['size']:g}pt;")
    if "bold" in font:
        rules.append(f"font-weight: {'bold' if font['bold'] else 'normal'};")
    return " ".join(rules)


def _system() -> Font:
    font = QApplication.font()
    return {"family": font.family(), "size": font.pointSizeF(), "bold": font.bold()}
