"""Reading and writing .ico files with several sizes. Also used by tools/make_icons.py."""

import struct
from collections.abc import Iterable
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QPoint, QSize, Qt
from PySide6.QtGui import QIcon, QImage, QImageReader, QPainter, QPixmap

SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def save(path: Path, images: Iterable[QImage]) -> None:
    """Write square images as an .ico file."""
    entries = []
    for image in images:
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.save(buffer, "PNG")
        entries.append((image.width(), buffer.data().data()))
    header = struct.pack("<HHH", 0, 1, len(entries))
    offset = len(header) + 16 * len(entries)
    for size, data in entries:
        # A size of 256 is stored as 0
        header += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    tmp = path.with_suffix(".tmp-ico")
    tmp.write_bytes(header + b"".join(data for _, data in entries))
    tmp.replace(path)


def load(path: Path) -> QIcon:
    """The icon, or a null icon. Reads the whole file, as QIcon itself would come back to it later."""
    icon = QIcon()
    for image in _read(str(path)):
        icon.addPixmap(QPixmap.fromImage(image))
    return icon


def convert(source: str, target: Path) -> bool:
    """Save the image file source as an icon. False if it cannot be read as an image."""
    images = _read(source)
    if not images:
        return False
    images.sort(key=_longest)
    biggest = _longest(images[-1])
    sizes = [s for s in SIZES if s <= biggest] or SIZES[:1]
    save(target, (_fit(next((i for i in images if _longest(i) >= s), images[-1]), s) for s in sizes))
    return True


def _longest(image: QImage) -> int:
    return max(image.width(), image.height())


def _read(path: str) -> list[QImage]:
    """All images in the file: an .ico file usually has several sizes."""
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    if reader.format() == b"svg":
        reader.setScaledSize(reader.size().scaled(SIZES[-1], SIZES[-1], Qt.AspectRatioMode.KeepAspectRatio))
    count = reader.imageCount() if reader.format() == b"ico" else 1  # Others would be animations
    images = []
    for index in range(count):
        if index:
            reader.jumpToImage(index)
        if not (image := reader.read()).isNull():
            images.append(image)
    return images


def _fit(image: QImage, size: int) -> QImage:
    """Scale to a square, leaving the rest transparent."""
    result = QImage(size, size, QImage.Format.Format_ARGB32)
    result.fill(Qt.GlobalColor.transparent)
    if _longest(image) != size:
        image = image.scaled(
            QSize(size, size), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
    painter = QPainter(result)
    painter.drawImage(QPoint((size - image.width()) // 2, (size - image.height()) // 2), image)
    painter.end()
    return result
