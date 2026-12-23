"""Creates the files that the screenshots show, see make_screenshots.py.

The pictures are drawn here and the videos pan over them, so nothing belongs to anyone else. All other
files are empty, but have a size. The same files are created every time.
"""

import math
import os
import subprocess
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from random import Random

import win32con
import win32file
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QImage, QLinearGradient, QPainter, QPen, QPolygonF, QRadialGradient

_FSCTL_SET_SPARSE = 0x900C4


@dataclass
class Palette:
    sky: tuple[str, str, str]  # From the top to the horizon
    sun: str
    halo: str
    cloud: str
    far: str  # What is far away, and near
    near: str
    haze: str
    sea: str
    light: str  # Of windows


_DAWN = Palette(("#3b4f8a", "#b77fa3", "#ffc48c"), "#fff3d6", "#ffd59a", "#ffd9c4", "#9a86ad", "#1f2340", "#f3b99a",
                "#2c3f6b", "#ffd98a")
_DAY = Palette(("#2f79c4", "#7db6e3", "#dcecf5"), "#ffffff", "#fffbe6", "#ffffff", "#8fb0c9", "#1f4a3a", "#d8e6ee",
               "#0f5f86", "#fff3c4")
_DUSK = Palette(("#1c1b45", "#7a2f6b", "#ff7a4d"), "#ffe2a8", "#ff9a5a", "#ff9f8a", "#7a3f6e", "#120f26", "#e0705a",
                "#231a48", "#ffcf70")
_TEAL = Palette(("#0e3b4a", "#3f8f8f", "#f1dfb4"), "#fffbe0", "#ffeeb0", "#e8f0dc", "#6fa39b", "#0c2a2c", "#cfe0c8",
                "#0c4650", "#ffe9a8")
_NIGHT = Palette(("#050a1f", "#13275a", "#3b4a8c"), "#ffffff", "#8fa8ff", "#8b9be0", "#1c2a55", "#04060f", "#2b3a70",
                 "#08112e", "#ffd98a")
_AURORA = Palette(("#04121c", "#0d4a4a", "#1c6f58"), "#ffffff", "#6ff0b0", "#7fe0b0", "#0f3038", "#02080a", "#1c5f58",
                  "#062028", "#ffd98a")
_GOLD = Palette(("#6fa7d6", "#f3d7a6", "#ffe9c0"), "#fffdf0", "#ffeab0", "#ffffff", "#e8b878", "#a4532a", "#f3d0a0",
                "#2f6f8a", "#ffe9a8")
_RED = Palette(("#3a2350", "#c0523f", "#ffb765"), "#ffefc4", "#ffb066", "#ffb090", "#d8794a", "#5a1f24", "#f0a070",
               "#3a2350", "#ffcf70")
_AUTUMN = Palette(("#8a9fb0", "#e6cfa8", "#f6e3c0"), "#fffbe8", "#fff0c0", "#ffffff", "#c99a62", "#4a2414", "#ecd2a6",
                  "#40607a", "#ffe9a8")
_MIST = Palette(("#9fb4bd", "#cfdcdc", "#eef1ea"), "#ffffff", "#ffffff", "#ffffff", "#9db3b0", "#17332e", "#e0e8e4",
                "#48707a", "#fff3c4")


# --- Parts of the pictures ---

def _mix(first: str, second: str, share: float) -> QColor:
    """share: of the second color, from 0 to 1."""
    a, b = QColor(first), QColor(second)
    pairs = zip((a.red(), a.green(), a.blue()), (b.red(), b.green(), b.blue()), strict=True)
    return QColor(*(round(x + (y - x) * share) for x, y in pairs))


def _with_alpha(color: str, alpha: int) -> QColor:
    result = QColor(color)
    result.setAlpha(alpha)
    return result


def _ridge(random: Random, width: float, base: float, height: float, roughness: float = 0.55) -> list[QPointF]:
    """The upper edge of mountains. Halves the distance between the points again and again."""
    points = [random.uniform(-0.5, 0.5), random.uniform(-0.5, 0.5)]
    spread = 1.0
    for _ in range(9):
        finer = []
        for a, b in zip(points, points[1:], strict=False):
            finer += [a, (a + b) / 2 + random.uniform(-spread, spread) * 0.5]
        points = [*finer, points[-1]]
        spread *= roughness
    low, high = min(points), max(points)
    last = len(points) - 1
    return [QPointF(width * i / last, base - height * (p - low) / (high - low)) for i, p in enumerate(points)]


def _fill_below(painter: QPainter, line: list[QPointF], w: int, h: int, brush: QColor | QLinearGradient) -> None:
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(brush))
    painter.drawPolygon(QPolygonF([QPointF(0, h), *line, QPointF(w, h)]))


def _sky(painter: QPainter, w: int, h: float, palette: Palette) -> None:
    gradient = QLinearGradient(0, 0, 0, h)
    for i, color in enumerate(palette.sky):
        gradient.setColorAt(i / 2, QColor(color))
    painter.fillRect(QRectF(0, 0, w, h), gradient)


def _glow(painter: QPainter, x: float, y: float, radius: float, color: str, alpha: int) -> None:
    gradient = QRadialGradient(x, y, radius)
    gradient.setColorAt(0, _with_alpha(color, alpha))
    gradient.setColorAt(0.25, _with_alpha(color, alpha // 3))
    gradient.setColorAt(1, _with_alpha(color, 0))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(gradient)
    painter.drawEllipse(QPointF(x, y), radius, radius)


def _sun(painter: QPainter, x: float, y: float, size: float, palette: Palette) -> None:
    _glow(painter, x, y, size * 9, palette.halo, 170)
    painter.setBrush(QColor(palette.sun))
    painter.drawEllipse(QPointF(x, y), size, size)


def _clouds(
    painter: QPainter, random: Random, w: int, h: int, palette: Palette, count: int,
    top: float = 0.08, bottom: float = 0.4,
) -> None:
    for _ in range(count):
        x, y = random.uniform(0, w), h * random.uniform(top, bottom)
        size = random.uniform(0.5, 1.3) * w * 0.05
        for _ in range(14):
            _glow(
                painter, x + random.uniform(-3, 3) * size, y + random.uniform(-0.25, 0.25) * size,
                size * random.uniform(0.6, 1.5), palette.cloud, 60,
            )


# --- Pictures ---

def _mountains(painter: QPainter, random: Random, w: int, h: int, palette: Palette) -> None:
    _sky(painter, w, h * 0.75, palette)
    _sun(painter, w * random.uniform(0.2, 0.8), h * random.uniform(0.2, 0.4), w * 0.022, palette)
    _clouds(painter, random, w, h, palette, 6)
    for i in range(5):
        nearness = i / 4
        line = _ridge(random, w, h * (0.62 + 0.09 * i), h * (0.34 - 0.045 * i), 0.5 + 0.02 * i)
        color = _mix(palette.far, palette.near, nearness)
        gradient = QLinearGradient(0, h * (0.3 + 0.1 * i), 0, h * (0.75 + 0.08 * i))
        gradient.setColorAt(0, color)
        gradient.setColorAt(1, _mix(color.name(), palette.haze, 0.55 * (1 - nearness)))
        _fill_below(painter, line, w, h, gradient)


def _coast(painter: QPainter, random: Random, w: int, h: int, palette: Palette) -> None:
    horizon = h * random.uniform(0.45, 0.55)
    _sky(painter, w, horizon, palette)
    sun = w * random.uniform(0.25, 0.75)
    _sun(painter, sun, horizon - h * random.uniform(0.06, 0.22), w * 0.022, palette)
    _clouds(painter, random, w, h, palette, 5, 0.06, 0.3)
    gradient = QLinearGradient(0, horizon, 0, h)
    gradient.setColorAt(0, _mix(palette.sky[-1], palette.sea, 0.55))
    gradient.setColorAt(1, QColor(palette.sea))
    painter.fillRect(QRectF(0, horizon, w, h - horizon), gradient)

    for _ in range(700):  # Waves, more of them and brighter below the sun
        y = horizon + (h - horizon) * random.random() ** 1.6
        nearness = (y - horizon) / (h - horizon)
        glitter = random.random() < 0.6
        x = sun + random.gauss(0, w * (0.02 + 0.09 * nearness)) if glitter else random.uniform(0, w)
        color = _with_alpha(palette.sun, 120) if glitter else _with_alpha(palette.cloud, 45)
        painter.setPen(QPen(color, 1 + 3.5 * nearness))
        length = w * (0.006 + 0.035 * nearness) * random.uniform(0.5, 1.5)
        painter.drawLine(QPointF(x - length, y), QPointF(x + length, y))

    on_the_right = random.choice((0, 1))
    shore, width = horizon + h * 0.05, w * 0.55
    land = [
        QPointF(w - p.x() if on_the_right else p.x(), shore + p.y() * (1 - p.x() / width) ** 0.7)
        for p in _ridge(random, width, 0, h * 0.3, 0.5)
    ]
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(_mix(palette.near, palette.far, 0.25))
    painter.drawPolygon(QPolygonF([QPointF(w if on_the_right else 0, shore), *land, QPointF(land[-1].x(), shore)]))


def _night_sky(painter: QPainter, random: Random, w: int, h: int, palette: Palette) -> None:
    _sky(painter, w, h, palette)
    for i in range(170):  # The band across the sky
        along = i / 170
        _glow(
            painter, w * (0.05 + 0.9 * along) + random.gauss(0, w * 0.03),
            h * (0.75 - 0.75 * along) + random.gauss(0, h * 0.06), w * random.uniform(0.03, 0.1), palette.halo, 14,
        )
    painter.setPen(Qt.PenStyle.NoPen)
    for _ in range(1500):
        painter.setBrush(_with_alpha(random.choice(("#ffffff", "#cfe0ff", "#ffe9c9")), random.randint(60, 255)))
        size = random.random() ** 6 * 3.4 + 0.7
        painter.drawEllipse(QPointF(random.uniform(0, w), random.uniform(0, h * 0.9)), size, size)
    for i in range(3):
        line = _ridge(random, w, h * (0.86 + 0.06 * i), h * (0.2 - 0.04 * i))
        _fill_below(painter, line, w, h, _mix(palette.far, palette.near, i / 2))


def _city(painter: QPainter, random: Random, w: int, h: int, palette: Palette) -> None:
    _sky(painter, w, h, palette)
    _sun(painter, w * random.uniform(0.2, 0.8), h * 0.35, w * 0.02, palette)
    _clouds(painter, random, w, h, palette, 4)
    cell = w * 0.0085  # Size of a lit window
    for i in range(4):
        nearness = i / 3
        color = _mix(palette.far, palette.near, nearness)
        x = -random.uniform(0, w * 0.04)
        while x < w:
            width = w * random.uniform(0.035, 0.085)
            height = h * (random.uniform(0.25, 0.62) - 0.06 * i) * (1.25 if random.random() < 0.15 else 1)
            top = h - height
            painter.fillRect(QRectF(x, top, width + 1, height), color)
            if random.random() < 0.3:
                painter.fillRect(QRectF(x + width * 0.47, top - h * 0.05, width * 0.06, h * 0.05), color)
            for row in range(int(height / (cell * 1.7))):
                for column in range(int((width - cell) / (cell * 1.5))):
                    if random.random() < 0.1 + 0.28 * nearness:
                        light = _with_alpha(palette.light, int(70 + 150 * nearness * random.random()))
                        left = x + cell * 0.8 + column * cell * 1.5
                        painter.fillRect(QRectF(left, top + cell + row * cell * 1.7, cell * 0.8, cell), light)
            x += width + w * random.uniform(0, 0.012)


def _desert(painter: QPainter, random: Random, w: int, h: int, palette: Palette) -> None:
    _sky(painter, w, h * 0.6, palette)
    _sun(painter, w * random.uniform(0.2, 0.8), h * random.uniform(0.15, 0.3), w * 0.025, palette)
    for i in range(6):
        start, waves, bend = random.uniform(0, 6), random.uniform(0.6, 1.6), random.uniform(0, 6)
        base = h * (0.5 + 0.085 * i)
        line = []
        for x in range(0, w + 9, 8):
            crest = 1 - abs(math.sin(start + waves * math.pi * x / w)) ** 0.8  # Sharp at the top
            line.append(QPointF(x, base - h * 0.07 * crest * 1.6 - h * 0.02 * math.sin(bend + 3 * x / w)))
        color = _mix(palette.far, palette.near, i / 5)
        gradient = QLinearGradient(0, base - h * 0.1, w * 0.25, base + h * 0.22)
        gradient.setColorAt(0, color.lighter(122))
        gradient.setColorAt(1, color.darker(135))
        _fill_below(painter, line, w, h, gradient)


def _forest(painter: QPainter, random: Random, w: int, h: int, palette: Palette) -> None:
    _sky(painter, w, h, palette)
    _sun(painter, w * random.uniform(0.3, 0.7), h * 0.28, w * 0.02, palette)
    for i in range(6):
        nearness = i / 5
        color = _mix(palette.far, palette.near, nearness)
        base, size = h * (0.5 + 0.1 * i), h * (0.1 + 0.055 * i)
        _fill_below(painter, _ridge(random, w, base, h * 0.06, 0.4), w, h, color)
        x = -size
        while x < w + size:
            height = size * random.uniform(0.7, 1.35)
            width = height * 0.36
            y = base + h * 0.02
            for k in range(5):  # Branches, wider towards the ground
                part = k / 5
                top, bottom = y - height * (1 - part * 0.72), y - height * (0.72 - part * 0.72)
                half = width * (0.3 + 0.7 * part)
                painter.drawPolygon(QPolygonF([QPointF(x, top), QPointF(x - half, bottom), QPointF(x + half, bottom)]))
            x += width * random.uniform(0.7, 1.6)
        painter.fillRect(QRectF(0, 0, w, h), _with_alpha(palette.haze, int(50 * (1 - nearness))))


type _Draw = Callable[[QPainter, Random, int, int, Palette], None]

_PICTURES: tuple[tuple[str, str, _Draw, Palette], ...] = (
    ("Coast", "Lighthouse Bay", _coast, _DAWN),
    ("Coast", "Low Tide", _coast, _DAY),
    ("Coast", "Last Ferry", _coast, _DUSK),
    ("Coast", "Quiet Harbor", _coast, _TEAL),
    ("Coast", "Moonlit Sea", _coast, _NIGHT),
    ("Mountains", "Above the Clouds", _mountains, _DAWN),
    ("Mountains", "Blue Ridge", _mountains, _DAY),
    ("Mountains", "Evening Pass", _mountains, _DUSK),
    ("Mountains", "First Light", _mountains, _TEAL),
    ("Mountains", "Autumn Range", _mountains, _AUTUMN),
    ("City", "Downtown", _city, _DUSK),
    ("City", "Early Commute", _city, _DAWN),
    ("City", "Rooftops", _city, _DAY),
    ("City", "Midnight Lights", _city, _NIGHT),
    ("Desert", "Dunes at Noon", _desert, _GOLD),
    ("Desert", "Red Sand", _desert, _RED),
    ("Desert", "Long Shadows", _desert, _DAWN),
    ("Forest", "Foggy Morning", _forest, _MIST),
    ("Forest", "October Woods", _forest, _AUTUMN),
    ("Forest", "Pine Valley", _forest, _TEAL),
    ("Forest", "Summer Trail", _forest, _DAY),
    ("Night Sky", "Milky Way", _night_sky, _NIGHT),
    ("Night Sky", "Northern Lights", _night_sky, _AURORA),
    ("Night Sky", "Winter Stars", _night_sky, _NIGHT),
)
_UPRIGHT = {"Pine Valley", "Winter Stars"}
_VIDEOS = {  # Name -> the picture that it pans over
    "Waves": "Coast/Low Tide",
    "Night Drive": "City/Midnight Lights",
    "Drone Flight": "Mountains/Evening Pass",
    "Sandstorm": "Desert/Red Sand",
}
_EMPTY_FILES: tuple[tuple[str, str, float, tuple[str, ...]], ...] = (  # Folder, extension, size in MB, names
    ("Videos/Travel/Iceland", "mp4", 900,
     ("Black Beach", "Geyser", "Glacier Walk", "Ring Road - Day 1", "Ring Road - Day 2", "Ring Road - Day 3")),
    ("Videos/Travel/Kyoto", "mkv", 1400, ("Bamboo Path", "Lantern Festival", "Night Market", "River Cruise")),
    ("Videos/Family", "mov", 420, ("Birthday 2025", "Birthday 2026", "First Snow", "Garden Party", "School Play")),
    ("Videos/Tutorials", "mp4", 260,
     ("Bread Baking 01", "Bread Baking 02", "Bread Baking 03", "Guitar Basics 01", "Guitar Basics 02",
      "Watercolor 01", "Watercolor 02")),
    ("Videos/Projects/Short Film", "mov", 3100,
     ("Scene 01 - Take 1", "Scene 01 - Take 2", "Scene 02 - Take 1", "Scene 03 - Take 1", "Final Cut")),
    ("Music/Field Recordings", "wav", 180, ("Forest Birds", "Market Street", "Rain on the Roof", "Waves at Night")),
    ("Music/Piano", "flac", 34, ("Etude 1", "Etude 2", "Nocturne", "Waltz")),
    ("Downloads", "zip", 48, ("photo-frames-2.1", "icon-set-1.4", "fonts-pack-3.0")),
    ("Downloads", "pdf", 2.4, ("Camera Manual", "Hiking Map", "Train Timetable")),
    ("Downloads", "txt", 0.01, ("release-notes",)),
    ("Projects/Website", "html", 0.02, ("index", "about", "gallery")),
    ("Projects/Website", "css", 0.01, ("style",)),
    ("Projects/Website/images", "png", 0.8, ("banner", "logo", "map")),
    ("Projects/Website/articles", "md", 0.012, ("2026-03 Iceland", "2026-06 Kyoto", "2026-09 Desert Nights")),
    ("Projects/Garden Planner", "txt", 0.01, ("notes",)),
    ("Projects/Recipes", "txt", 0.006, ("Bread", "Soup")),
)


# --- Files ---

def _set_date(path: Path, random: Random) -> None:
    date = datetime(
        random.choice((2025, 2026, 2026)), random.randint(1, 11), random.randint(1, 28),
        random.randint(6, 22), random.randint(0, 59), random.randint(0, 59),
    ).timestamp()
    os.utime(path, (date, date))


def _create_empty(path: Path, size: int) -> None:
    """A sparse file takes no space on the disk, whatever its size."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = win32file.CreateFile(str(path), win32con.GENERIC_WRITE, 0, None, win32con.CREATE_ALWAYS, 0, None)
    try:
        win32file.DeviceIoControl(handle, _FSCTL_SET_SPARSE, None, 0)
        win32file.SetFilePointer(handle, size, win32con.FILE_BEGIN)
        win32file.SetEndOfFile(handle)
    finally:
        handle.close()


def create(root: Path, ffmpeg: str) -> None:
    """Needs a QGuiApplication."""
    random = Random(7)
    photos = root / "Photos"
    for i, (folder, name, draw, palette) in enumerate(_PICTURES):
        width, height = (1200, 1600) if name in _UPRIGHT else (1600, 1067 if i % 3 else 1200)
        image = QImage(width, height, QImage.Format.Format_RGB32)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw(painter, Random(100 + i), width, height, palette)
        painter.end()
        path = photos / folder / f"{name}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        image.save(str(path), quality=92)
        _set_date(path, random)

    clips = photos / "Clips"
    clips.mkdir()

    def create_video(name: str) -> None:
        path = clips / f"{name}.mp4"
        subprocess.run(
            [
                ffmpeg, "-v", "error", "-loop", "1", "-i", str(photos / f"{_VIDEOS[name]}.jpg"),
                "-vf", "crop=1120:630:x='30*t':y='120+4*t',scale=960:540,format=yuv420p",
                "-t", "13", "-r", "15", "-threads", "4", str(path),
            ],
            check=True, stdin=subprocess.DEVNULL,
        )
        _set_date(path, Random(name))

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(create_video, _VIDEOS))

    for folder, ext, megabytes, names in _EMPTY_FILES:
        for name in names:
            path = root / folder / f"{name}.{ext}"
            _create_empty(path, int(megabytes * 2**20 * random.uniform(0.9, 1.1)) + random.randint(1, 9999))
            _set_date(path, random)
    folders = sorted((p for p in root.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts))
    for folder in folders:  # The innermost first, as this changes the date of the one around it
        _set_date(folder, random)
