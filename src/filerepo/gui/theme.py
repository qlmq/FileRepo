"""The look of the app: the palette and the style sheet, which also has the fonts (see fonts.py).

All colors come from here. They are made from the accent color, unless the user has chosen them.
Light or dark follows Windows, and so does the accent color if none is set.
"""

import winreg
from pathlib import Path
from string import Template

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

from filerepo.core import settings
from filerepo.gui import fonts

PRESETS = ("#2f6fd0", "#0f7b8a", "#2e7d32", "#b26a00", "#c0392b", "#b83280", "#7048c8", "#5f6b7a")

_FILES = Path(__file__).parent / "style"
_LIGHT = {
    "window": "#f5f6f8", "base": "#ffffff", "field": "#ffffff", "hover": "#e9ecf1",
    "line": "#e1e4e8", "handle": "#c9ced6", "unfocused": "#d5d9e0",
    "text": "#1f2328", "dim": "#6b7280",
}
_DARK = {
    "window": "#1f2023", "base": "#18191b", "field": "#26282c", "hover": "#33363c",
    "line": "#34363b", "handle": "#4a4d54", "unfocused": "#3d4047",
    "text": "#e8e9eb", "dim": "#9a9da3",
}
_applied: tuple | None = None  # What the colors in use were made from
_sheet = ""  # In use


def install() -> None:
    """Call once at the start."""
    app = QApplication.instance()
    app.styleHints().colorSchemeChanged.connect(lambda _: update())
    # There is no signal for the accent color of Windows, but the user has to come back from its settings
    app.applicationStateChanged.connect(lambda _: update())
    update()


def update() -> None:
    """Apply the settings."""
    global _applied, _sheet
    accent = QColor(settings.get("accent", ""))  # "" stands for the one of Windows
    if not accent.isValid():
        accent = _windows_accent()
    source = accent, is_dark(), chosen_colors()
    if source != _applied:
        _applied = source
        QApplication.setPalette(_palette(current_colors()))
    sheet = _style_sheet(current_colors()) + fonts.app_style_sheet()
    if sheet != _sheet:
        _sheet = sheet
        QApplication.instance().setStyleSheet(sheet)


def current_colors() -> dict[str, str]:
    return _colors(*_applied)


def chosen_colors() -> dict[str, str]:
    """The colors that the user has set, for light or dark, whichever is in use."""
    return settings.get("colors", {}).get(_mode(), {})


def choose_colors(colors: dict[str, str]) -> None:
    """The rest is made from the accent color. The names are those of current_colors."""
    settings.put("colors", {**settings.get("colors", {}), _mode(): colors})
    update()


def choose_fonts(chosen: fonts.Fonts) -> None:
    settings.put("fonts", chosen)
    update()


def _mode() -> str:
    return "dark" if is_dark() else "light"


def is_dark() -> bool:
    return QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark


def _windows_accent() -> QColor:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\DWM") as key:
            value = winreg.QueryValueEx(key, "AccentColor")[0]  # 0xAABBGGRR
    except OSError:
        return QColor(PRESETS[0])
    return QColor(value & 0xFF, value >> 8 & 0xFF, value >> 16 & 0xFF)


def _colors(accent: QColor, dark: bool, chosen: dict[str, str]) -> dict[str, str]:
    colors = {**(_DARK if dark else _LIGHT), **chosen}
    base = QColor(colors["base"])
    # Thin lines have to stand out, whatever the accent color is
    target = text_on(base)
    while _contrast(accent, base) < 3:
        accent = _mix(accent, target, 0.1)
    # The background of selected files: pale, but easy to see
    amount = 0.4 if dark else 0.2
    while _contrast(selection := _mix(base, accent, amount), base) < 1.5:
        amount += 0.05
    colors = {"accent": accent.name(), "selection": selection.name(), **colors}
    colors["error"] = _mix(QColor(colors["field"]), QColor("#e03131"), 0.25).name()
    for name in ("selection", "unfocused", "error"):
        readable = _contrast(QColor(colors["text"]), QColor(colors[name])) >= 4.5
        colors[f"{name}_text"] = colors["text"] if readable else text_on(QColor(colors[name])).name()
    return colors


def _palette(colors: dict[str, str]) -> QPalette:
    palette = QPalette()
    Role, Group = QPalette.ColorRole, QPalette.ColorGroup
    for name, roles in {
        "window": (Role.Window,),
        "base": (Role.Base, Role.Light),
        "field": (Role.Button, Role.ToolTipBase),
        "hover": (Role.AlternateBase, Role.Midlight),
        "line": (Role.Mid, Role.Dark),
        "text": (Role.WindowText, Role.Text, Role.ButtonText, Role.ToolTipText),
        "dim": (Role.PlaceholderText,),
        "selection": (Role.Highlight,),
        "selection_text": (Role.HighlightedText,),
        "accent": (Role.Accent, Role.Link),
    }.items():
        for role in roles:
            palette.setColor(role, QColor(colors[name]))
    palette.setColor(Group.Inactive, Role.Highlight, QColor(colors["unfocused"]))
    palette.setColor(Group.Inactive, Role.HighlightedText, QColor(colors["unfocused_text"]))
    for role in (Role.WindowText, Role.Text, Role.ButtonText):
        palette.setColor(Group.Disabled, role, QColor(colors["dim"]))
    return palette


def _style_sheet(colors: dict[str, str]) -> str:
    template = Template((_FILES / "app.qss").read_text("utf-8"))
    check = "check-white" if text_on(QColor(colors["accent"])) == QColor("white") else "check-black"
    suffix = "_dark" if QColor(colors["window"]).lightness() < 128 else ""
    return template.substitute(colors, files=_FILES.as_posix(), check=check, suffix=suffix)


def text_on(color: QColor) -> QColor:
    """Black or white, whichever is easier to read on this color."""
    black, white = QColor("black"), QColor("white")
    return black if _contrast(color, black) > _contrast(color, white) else white


def _mix(color: QColor, other: QColor, amount: float) -> QColor:
    parts = zip(color.getRgb()[:3], other.getRgb()[:3])
    return QColor(*(round(a + (b - a) * amount) for a, b in parts))


def _contrast(a: QColor, b: QColor) -> float:
    """The contrast ratio of WCAG 2, from 1 to 21."""

    def luminance(color: QColor) -> float:
        parts = (color.redF(), color.greenF(), color.blueF())
        r, g, b = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    dark, light = sorted((luminance(a), luminance(b)))
    return (light + 0.05) / (dark + 0.05)
