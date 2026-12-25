"""Colors, fonts and icons."""

import gc

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPalette, QShowEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QMenu

from filerepo.core import settings
from filerepo.gui import colors_page, icon_files, symbols, theme
from filerepo.gui.fonts_page import FontsPage
from waiting import pause, wait
from windows import open_dock, open_mix, open_settings


def test_icons_have_several_sizes(qt_app, tmp_path):
    def images(*sizes):
        for size in sizes:
            image = QImage(size, size, QImage.Format.Format_ARGB32)
            image.fill(QColor(size, 0, 0))
            yield image

    source, target = tmp_path / "a.ico", tmp_path / "b.ico"
    icon_files.save(source, images(16, 48))
    assert icon_files.convert(str(source), target)
    result = {i.width(): i.pixelColor(5, 5).red() for i in icon_files._read(str(target))}
    assert result == {16: 16, 20: 48, 24: 48, 32: 48, 40: 48, 48: 48}  # The best one for each size
    assert icon_files.load(tmp_path / "missing.ico").isNull()
    (tmp_path / "c.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>')
    assert icon_files.convert(str(tmp_path / "c.svg"), target)
    assert max(i.width() for i in icon_files._read(str(target))) == 256


def test_accent_color(start, qt_app):
    r = start()
    _, pages = open_settings(r)
    picker = pages["Colors"].findChild(colors_page.AccentPicker)
    default = qt_app.palette().accent().color().name()
    picker._set("#2f6fd0")
    assert settings.get("accent") == "#2f6fd0" and not picker._custom.isChecked()
    assert qt_app.palette().accent().color().name() == "#2f6fd0" in qt_app.styleSheet()
    picker._set("")
    assert qt_app.palette().accent().color().name() == default


def test_colors_follow_windows(start, tree, qt_app, monkeypatch):
    r = start()
    window, _ = open_dock(r, tree)
    for dark in (True, False, True):
        monkeypatch.setattr(theme, "is_dark", lambda: dark)
        qt_app.styleHints().colorSchemeChanged.emit(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)
        pause(20)
        assert (qt_app.palette().base().color().lightness() < 128) == dark
        assert not window._manager.styleSheet()  # Only ours is used
    monkeypatch.setattr(theme, "_windows_accent", lambda: QColor("#2e7d32"))
    qt_app.applicationStateChanged.emit(Qt.ApplicationState.ApplicationActive)
    assert qt_app.palette().accent().color().name() == "#2e7d32"
    monkeypatch.undo()
    theme.update()


def test_any_accent_color_is_readable():
    for dark in (False, True):
        for name in (*theme.PRESETS, "#ffe000", "#ffffff", "#000000", "#808080"):
            colors = {k: QColor(v) for k, v in theme._colors(QColor(name), dark, {}).items()}
            assert theme._contrast(colors["accent"], colors["base"]) >= 3
            assert theme._contrast(colors["selection"], colors["base"]) >= 1.5
            assert theme._contrast(colors["selection_text"], colors["selection"]) >= 4.5
            assert theme._contrast(colors["error_text"], colors["error"]) >= 4.5


def test_choosing_colors(start, qt_app, monkeypatch):
    r = start()
    _, pages = open_settings(r)
    page, palette = pages["Colors"], qt_app.palette
    color, automatic = page._buttons["selection"]
    before = palette().highlight().color().name()
    assert automatic.isChecked() and color.text() == before and not page._reset.isEnabled()

    monkeypatch.setattr(colors_page.QColorDialog, "getColor", lambda *_: QColor("#203040"))
    color.click()
    assert palette().highlight().color().name() == "#203040" == color.text() and not automatic.isChecked()
    assert palette().highlightedText().color().name() == "#ffffff"
    page._buttons["base"][0].click()  # Dark lists in the light mode
    assert palette().base().color().name() == "#203040" in qt_app.styleSheet()

    monkeypatch.setattr(theme, "is_dark", lambda: not light)
    for light in (False, True):  # Each has its own
        qt_app.styleHints().colorSchemeChanged.emit(Qt.ColorScheme.Light if light else Qt.ColorScheme.Dark)
        assert (palette().highlight().color().name() == "#203040") == light == (not automatic.isChecked())

    automatic.click()
    assert automatic.isChecked() and theme.chosen_colors() == {"base": "#203040"}
    page._reset.click()
    assert palette().highlight().color().name() == before and theme.chosen_colors() == {}
    assert all(automatic.isChecked() for _, automatic in page._buttons.values())


def test_symbols_follow_the_colors(qt_app):
    icon = symbols.icon(symbols.DELETE)
    gc.collect()
    for mode in (QIcon.Mode.Normal, QIcon.Mode.Disabled):
        image = QIcon(icon).pixmap(QSize(32, 32), mode).toImage()
        drawn = max((image.pixelColor(x, y) for x in range(32) for y in range(32)), key=QColor.alpha)
        assert drawn.alpha() > 200
        group = QPalette.ColorGroup.Disabled if mode is QIcon.Mode.Disabled else QPalette.ColorGroup.Active
        wanted = qt_app.palette().color(group, QPalette.ColorRole.Text)
        assert abs(drawn.lightness() - wanted.lightness()) < 20


def test_tab_under_the_mouse_is_highlighted(start, tree):
    r = start()
    window, _ = open_dock(r, tree, tree)
    window.activateWindow()
    first = window._docks[0]
    window._open_tab(str(tree), first)
    window._activate(first)
    pause(50)
    tab = next(d for d in window._docks if d not in (first, window._docks[1])).tabWidget()

    def background(widget):
        return widget.grab().toImage().pixelColor(4, widget.height() // 2).name()

    hover = QColor(theme.current_colors()["hover"]).name()
    active = background(first.tabWidget())
    plain = background(tab)
    assert hover not in (plain, active)
    QTest.mouseMove(tab, tab.rect().center())
    wait(lambda: background(tab) == hover)
    QTest.mouseMove(first.tabWidget(), first.tabWidget().rect().center())
    wait(lambda: background(tab) == plain)
    assert background(first.tabWidget()) == active  # Already stands out


def test_fonts(start, tree):
    r = start()
    mix, (dock, (pane, *_)) = open_mix(r, tree), open_dock(r, tree)
    files, tab = pane._list, dock._docks[0].tabWidget().findChild(QLabel, "dockWidgetTabLabel")
    wait(lambda: files.visible_count() and mix._list.visible_count())
    plain, row = files.font(), files.rowHeight(0)

    def sizes(*widgets):
        return [w.font().pointSizeF() for w in widgets]

    theme.choose_fonts({"all": {"size": 12}, "list": {"size": 20, "bold": True}})
    assert sizes(files, mix._list, files.header(), tab, pane._address, mix._tree) == [20, 20, 12, 12, 12, 12]
    assert files.font().bold() and not tab.font().bold() and files.font().family() == plain.family()
    assert files.rowHeight(0) == files.fontMetrics().height() + 2 == files.header().height() > row

    # The window comes first, with all of its settings
    dock._set_fonts({"all": {"size": 8}, "header": {"size": 24}})
    assert sizes(files, files.header(), tab, mix._list) == [8, 24, 8, 20]
    assert files.font().bold() and files.header().height() > files.rowHeight(0)
    menu = QMenu(pane)
    menu.ensurePolished()
    assert sizes(menu) == [8]
    dock.close()
    dock, (pane, *_) = open_dock(r, name="Dock")
    assert sizes(pane._list, pane._list.header()) == [8, 24]

    theme.choose_fonts({})
    dock._set_fonts({})
    assert pane._list.font() == mix._list.font() == plain and pane._list.rowHeight(0) == row


def test_fonts_page(start, tree):
    r = start()
    window = open_mix(r, tree)
    r.show_settings(window)
    own, app = sorted(r._settings.findChildren(FontsPage), key=lambda page: not page._window)
    assert ("grid", "size") in app._boxes and ("grid", "size") not in own._boxes

    def choose(page, part, key, value):
        box = page._boxes[part, key]
        box.setCurrentIndex(box.findData(value) if value else 0)
        box.activated.emit(box.currentIndex())

    def default(page, part):
        return page._boxes[part, "size"].itemText(0)

    choose(app, "all", "size", 11)
    assert default(app, "list") == "Default (11 pt)" != default(app, "all")
    own.showEvent(QShowEvent())
    assert default(own, "all") == default(own, "list") == "Default (11 pt)"
    choose(own, "all", "size", 14)
    assert default(own, "list") == "Default (14 pt)" and window._list.font().pointSizeF() == 14
    choose(own, "list", "bold", True)
    window.save()
    assert window.instance.state["fonts"] == {"all": {"size": 14}, "list": {"bold": True}}
    choose(own, "all", "size", None)
    assert window._list.font().pointSizeF() == 11
    own._reset.click()
    assert not window._list.font().bold() and not own._reset.isEnabled()
    app._reset.click()
    assert settings.get("fonts") == {}
