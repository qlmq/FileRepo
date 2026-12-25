"""Opening windows on the invisible screen, and looking at what they show."""

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from waiting import pause


def open_mix(r, *folders, name=None):
    r.open("mix", name)
    window = list(r._windows.values())[-1]
    if folders:
        window._folders = [str(f) for f in folders]
        window._register_folders()
        window._reload()
    return window


def open_dock(r, *folders, name=None):
    r.open("dock", name)
    window = list(r._windows.values())[-1]
    panes = [d.widget() for d in window._docks]
    for pane, folder in zip(panes, folders):
        pane.navigate(str(folder))
    return window, panes


def names(files):
    return {files._model.entry(row).name for row in range(files.visible_count())}


ALL = {"a.mp4", "b.txt", "c.MP4"}


def open_settings(r, window=None):
    r.show_settings(window)
    dialog = r._settings
    pages = [dialog._pages.widget(i) for i in range(dialog._pages.count())]
    return dialog, {page.windowTitle(): page for page in pages}


def click(widget, button=Qt.MouseButton.LeftButton):
    QTest.mouseClick(widget, button, pos=QPoint(10, 5))
    pause(20)


def tabs(dock):
    """The panes in the same area as dock, from left to right."""
    return dock.dockAreaWidget().dockWidgets()
