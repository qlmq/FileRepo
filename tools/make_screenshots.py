"""Takes the screenshots of the README and writes docs/images/<kind>[.<language>].png.

Run this after changing the look of the windows: .venv\\Scripts\\python.exe tools\\make_screenshots.py [folder]
Needs FFmpeg in PATH. With a folder, the pictures are written there instead.

Nothing appears on the screen: the windows open on a window station of their own. It has no screen and
a separate clipboard, but unlike with the "offscreen" platform of Qt, fonts and sizes are the real ones.
The windows show sample files on a drive letter that exists only in the meantime.
"""

import argparse
import contextlib
import ctypes
import os
import shutil
import subprocess
import sys
import time
import traceback
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path

import win32con
import win32event
import win32process
import win32security
import win32service

PROJECT = Path(__file__).resolve().parents[1]
WORK = PROJECT / "build" / "screenshots"  # Deleted at the end
LANGUAGES = {"en": "Segoe UI", "ja": "Yu Gothic UI"}  # With the fonts that Windows uses for them
DRIVES = "MPQRSTUVWXYZ"  # The first free one is used, and can be seen in the pictures
TIMEOUT_MS = 60_000


# --- Starting a process per language ---

def main() -> None:
    parser = argparse.ArgumentParser(description="Takes the screenshots of the README.")
    parser.add_argument("folder", nargs="?", type=Path, default=PROJECT / "docs" / "images")
    parser.add_argument("--take", nargs=2, metavar=("LANGUAGE", "DRIVE"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    folder = args.folder.resolve()
    if args.take:
        sys.exit(take(*args.take, folder))

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        sys.exit("FFmpeg is not in PATH")
    used = {drive[0].upper() for drive in os.listdrives()}
    drive = next(letter for letter in DRIVES if letter not in used) + ":"
    folder.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(WORK, ignore_errors=True)
    try:
        create_files(WORK / "files", ffmpeg)
        subprocess.run(["subst", drive, str(WORK / "files")], check=True)
        try:
            failed = run_all(drive, folder)
        finally:
            subprocess.run(["subst", drive, "/d"], check=True)
        for language in LANGUAGES:
            print((WORK / f"{language}.log").read_text("utf-8"), end="")
    finally:
        shutil.rmtree(WORK, ignore_errors=True)
        with contextlib.suppress(OSError):
            WORK.parent.rmdir()  # Unless something else is in it
    if failed:
        sys.exit(f"Failed: {', '.join(failed)}")


def create_files(folder: Path, ffmpeg: str) -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtGui import QGuiApplication

    import sample_files

    _app = QGuiApplication([])
    sample_files.create(folder, ffmpeg)


def run_all(drive: str, folder: Path) -> list[str]:
    """Returns the languages that failed."""
    station, desktops = _create_station(list(LANGUAGES))
    processes = {}
    for language, desktop in desktops.items():
        info = win32process.STARTUPINFO()
        info.lpDesktop = desktop
        command = [sys.executable, "-X", "utf8", __file__, str(folder), "--take", language, drive]
        environment = {**os.environ, "FILEREPO_HOME": str(WORK / f"home-{language}"), "QT_SCALE_FACTOR": "2"}
        del environment["QT_QPA_PLATFORM"]
        processes[language], *_ = win32process.CreateProcess(
            None, subprocess.list2cmdline(command), None, None, False, win32con.CREATE_NO_WINDOW, environment,
            str(PROJECT), info,
        )
    failed = []
    for language, process in processes.items():
        if win32event.WaitForSingleObject(process, TIMEOUT_MS) != win32event.WAIT_OBJECT_0:
            win32process.TerminateProcess(process, 1)
            win32event.WaitForSingleObject(process, 5000)
        if win32process.GetExitCodeProcess(process):
            failed.append(language)
    del station  # Had to live until here
    return failed


def _create_station(names: list[str]) -> tuple[object, dict[str, str]]:
    """A window station with a desktop per name, so that every process can have the active window."""
    security = win32security.SECURITY_ATTRIBUTES()
    security.bInheritHandle = True
    own = win32service.GetProcessWindowStation()
    station = win32service.CreateWindowStation(None, 0, win32con.MAXIMUM_ALLOWED, security)
    title = win32service.GetUserObjectInformation(station, win32con.UOI_NAME)
    station.SetProcessWindowStation()  # Desktops are created on the current one
    try:
        desktops = [win32service.CreateDesktop(name, 0, win32con.MAXIMUM_ALLOWED, security) for name in names]
    finally:
        own.SetProcessWindowStation()
    return (station, desktops), {name: f"{title}\\{name}" for name in names}


# --- Taking the pictures of one language ---

def take(language: str, drive: str, folder: Path) -> int:
    with open(WORK / f"{language}.log", "w", encoding="utf-8", buffering=1) as log:
        sys.stdout = sys.stderr = log
        try:
            _take(language, drive, folder)
        except Exception:
            traceback.print_exc()
            return 1
        return 0


def _take(language: str, drive: str, folder: Path) -> None:
    import PySide6QtAds as ads
    from PySide6.QtCore import QEventLoop, Qt, QTimer
    from PySide6.QtWidgets import QSystemTrayIcon

    from filerepo.core import settings
    from filerepo.core.listing import Column
    from filerepo.gui import resident, theme
    from filerepo.gui.app import create_app
    from filerepo.gui.dock.pane import ViewMode
    from filerepo.gui.icons import IconProvider
    from filerepo.gui.listing_view import ListingView, column_title

    def path(*parts: str) -> str:
        return "\\".join((drive, *parts))

    def pause(milliseconds: int) -> None:
        loop = QEventLoop()
        QTimer.singleShot(milliseconds, loop.quit)
        loop.exec()

    def wait(what: str, condition: Callable[[], bool]) -> None:
        end = time.monotonic() + 15
        while not condition():
            if time.monotonic() > end:
                raise TimeoutError(what)
            pause(20)

    def save(window, kind: str) -> None:
        window.activateWindow()
        wait("active window", window.isActiveWindow)
        pause(300)
        suffix = "" if language == "en" else f".{language}"
        target = folder / f"{kind}{suffix}.png"
        if not _add_frame(window.grab().toImage()).save(str(target)):
            raise OSError(f"Could not write {target}")
        print(f"Created {target}")

    def set_widths(view: ListingView, **widths: int) -> None:
        model = view.model()
        titles = [model.headerData(i, Qt.Orientation.Horizontal) for i in range(model.columnCount())]
        for column, width in widths.items():
            view.header().resizeSection(titles.index(column_title(Column[column])), width)

    settings.put("language", language)
    settings.put("accent", theme.PRESETS[0])  # Not the one of this computer
    settings.put("fonts", {"all": {"family": LANGUAGES[language]}})
    os.path.expanduser = lambda _: path("")  # New panes begin in the home folder, which must not be shown
    IconProvider.get = _stock_icon
    QSystemTrayIcon.show = lambda _: None
    theme.is_dark = lambda: False
    resident.Resident.show_settings = lambda *_: None  # Opens for new windows without folders
    app = create_app()
    app.setQuitOnLastWindowClosed(False)
    app.styleHints().setColorScheme(Qt.ColorScheme.Light)
    theme.update()
    main_process = resident.Resident(app)

    def open_window(kind: str, name: str, width: int, height: int):
        main_process.open(kind, name)
        window = next(w for w in main_process._open_windows() if w.instance.name == name)
        window.resize(width, height)
        return window

    grid = open_window("grid", "Photos", 1100, 700)
    view = grid._list
    view.set_layout(200, True)
    grid._set_folders([path("Photos")])
    wait("files", lambda: len(view._model.rows) == 28)
    view.select_path(path("Photos", "Coast", "Last Ferry.jpg"))
    view.verticalScrollBar().setValue(0)
    grid.grab()  # Thumbnails are made once they are painted, which does not happen without a screen
    wait("thumbnails", lambda: all(view._thumbnails.get(view._model.entry(r), view._box()) for r in range(20)))
    save(grid, "grid")
    grid.close()

    mix = open_window("mix", "Media", 1100, 640)
    mix._set_folders([path("Videos"), path("Music"), path("Downloads")])
    wait("files", lambda: mix._list.visible_count() == 42)
    mix._tree.expandAll()
    set_widths(mix._list, NAME=300, EXT=76)
    mix._list.select_path(path("Videos", "Travel", "Iceland", "Geyser.mp4"))
    mix._list.verticalScrollBar().setValue(0)
    save(mix, "mix")
    mix.close()

    dock = open_window("dock", "Work", 1100, 640)
    left, right = dock._docks
    left.widget().navigate(path("Videos"))
    left.widget()._change_mode(ViewMode.RECURSIVE)
    dock._open_tab(path("Downloads"), left)
    dock._activate(right)
    right.widget().navigate(path("Projects", "Website"))
    dock._split(ads.BottomDockWidgetArea)
    below = dock._docks[-1]
    below.widget().navigate(path("Photos", "Coast"))
    dock._activate(left)  # Shows it instead of the new tab
    dock._manager.setSplitterSizes(left.dockAreaWidget(), [610, 490])
    dock._activate(right)
    counts = {left: 27, right: 6, below: 5}
    wait("files", lambda: all(d.widget()._list.visible_count() == count for d, count in counts.items()))
    set_widths(left.widget()._list, NAME=205, MTIME=122, SIZE=70, FOLDER=200)
    for pane in (right, below):
        set_widths(pane.widget()._list, NAME=225, MTIME=122, SIZE=70)
    right.widget()._list.select_path(path("Projects", "Website", "gallery.html"))
    save(dock, "dock")
    dock.close()
    main_process.quit()


class _StockIconInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD), ("hIcon", wintypes.HICON), ("iSysImageIndex", ctypes.c_int),
        ("iIcon", ctypes.c_int), ("szPath", wintypes.WCHAR * 260),
    ]


def _stock_icon(provider, entry):
    """Replaces IconProvider.get. The usual icons often are the logos of the programs installed here."""
    from PySide6.QtGui import QImage, QPixmap

    from filerepo.core import media

    if entry.is_dir:
        number = 3  # From SHSTOCKICONID
    elif entry.ext in media.VIDEOS:
        number = 73
    elif entry.ext in media.IMAGES:
        number = 72
    else:
        number = {"wav": 71, "flac": 71, "zip": 105}.get(entry.ext, 1)
    if number not in provider._shared:
        info = _StockIconInfo(cbSize=ctypes.sizeof(_StockIconInfo))
        ctypes.windll.shell32.SHGetStockIconInfo(number, 0x100, ctypes.byref(info))  # SHGSI_ICON, 32 pixels
        pixmap = QPixmap.fromImage(QImage.fromHICON(info.hIcon))
        pixmap.setDevicePixelRatio(pixmap.width() / 16)
        provider._shared[number] = pixmap
    return provider._shared[number]


def _add_frame(image):
    """Add the round corners and the thin line that Windows draws around windows."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPainterPath, QPen

    radius = 8 * image.devicePixelRatio()
    image.setDevicePixelRatio(1)
    result = QImage(image.size(), QImage.Format.Format_ARGB32_Premultiplied)
    result.fill(Qt.GlobalColor.transparent)
    outline = QPainterPath()
    outline.addRoundedRect(QRectF(result.rect()).adjusted(1, 1, -1, -1), radius, radius)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.fillPath(outline, QBrush(image))
    painter.setPen(QPen(QColor("#a9adb5"), 2))
    painter.drawPath(outline)
    painter.end()
    return result


if __name__ == "__main__":
    main()
