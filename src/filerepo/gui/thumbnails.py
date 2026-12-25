"""Provides thumbnails. Views say which ones they want, and the rest happens in the background.

One thread loads stored thumbnails, which is fast. Others make those that do not exist yet, so that
slow videos do not hold up what is already there.
"""

import logging
import os
import sqlite3
import threading
from collections import OrderedDict
from collections.abc import Callable
from enum import Enum, auto

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QSize, Qt, Signal
from PySide6.QtGui import QImage, QImageReader, QPixmap

from filerepo.core import media
from filerepo.core.entries import Entry
from filerepo.core.thumbnails import ThumbnailStore

_log = logging.getLogger(__name__)

# For the settings
DEFAULT_SIZE = 256  # Longest side of the stored thumbnails in pixels
DEFAULT_LIMIT = 512 * 1024 ** 2  # Bytes on disk for all thumbnails

_MAX_MEMORY = 256 * 1024 * 1024  # Of the thumbnails kept ready to be shown
_QUALITY = 85

type _Box = tuple[int, int]  # Width and height in pixels that the thumbnail has to fit into
type _Key = tuple[Entry, _Box]


class _State(Enum):
    BUSY = auto()
    READY = auto()
    MISSING = auto()  # Not stored, has to be made
    FAILED = auto()


class ThumbnailProvider(QObject):
    updated = Signal()
    _finished = Signal(object, QImage)  # (_Key, null if there is no thumbnail)

    def __init__(self, store: ThumbnailStore, size: int, parent: QObject | None = None) -> None:
        """size: longest side of the stored thumbnails in pixels."""
        super().__init__(parent)
        self.store = store
        self._size = size
        self._cache: OrderedDict[_Key, QPixmap] = OrderedDict()  # Last used at the end
        self._memory = 0
        self._boxes: list[_Box] = []  # Last used at the end
        self._changed = threading.Condition()  # Guards the variables below
        self._wanted: dict[QObject, list[_Key]] = {}  # What each view shows, most urgent first
        self._states: dict[_Key, _State] = {}
        self._making: set[Entry] = set()
        self._threads: list[threading.Thread] = []
        self._closed = False
        self._finished.connect(self._store, Qt.ConnectionType.QueuedConnection)
        QImageReader.setAllocationLimit(1024)  # MB. The default is too little for panoramas

    # --- For views ---

    def want(self, view: QObject, entries: list[Entry], box: _Box) -> None:
        """Load these, in this order. Replaces what the view wanted before."""
        with self._changed:
            if entries:
                self._wanted[view] = [(e, box) for e in entries]
            else:
                self._wanted.pop(view, None)
            self._changed.notify_all()
        if box in self._boxes:
            self._boxes.remove(box)
        self._boxes = [*self._boxes[-3:], box]
        if not self._threads and entries:
            # FFmpeg does most of the work in a process of its own
            makers = max(2, min(8, (os.cpu_count() or 4) // 4))
            for target in (self._load, *[self._make] * makers):
                thread = threading.Thread(target=self._work, args=(target,), daemon=True)
                self._threads.append(thread)
                thread.start()

    def get(self, entry: Entry, box: _Box) -> QPixmap | None:
        """The thumbnail, if it is ready. May have the size for another box until it is."""
        for wanted in (box, *reversed(self._boxes)):
            if pixmap := self._cache.get((entry, wanted)):
                self._cache.move_to_end((entry, wanted))
                return pixmap
        return None

    # --- For the settings ---

    def set_size(self, size: int) -> None:
        self._size = size
        self._forget(lambda _: True)

    def retry(self) -> None:
        """Try again to make the thumbnails that could not be made."""
        self.store.forget_failures()
        self._forget(lambda state: state is _State.FAILED)

    def clear(self) -> None:
        """May take a while. Can be called from any thread."""
        self.store.clear()
        self._forget(lambda _: True)

    def close(self) -> None:
        with self._changed:
            self._closed = True
            self._changed.notify_all()
        self.store.close()

    def _forget(self, which: Callable[[_State], bool]) -> None:
        # The pixmaps stay until new ones replace them
        with self._changed:
            self._states = {k: s for k, s in self._states.items() if s is _State.BUSY or not which(s)}
            self._changed.notify_all()

    def _store(self, key: _Key, image: QImage) -> None:
        if image.isNull():
            self.updated.emit()
            return
        if old := self._cache.pop(key, None):
            self._memory -= _bytes(old)
        pixmap = self._cache[key] = QPixmap.fromImage(image)
        self._memory += _bytes(pixmap)
        if self._memory > _MAX_MEMORY:
            self._evict()
        self.updated.emit()

    def _evict(self) -> None:
        with self._changed:
            shown = {key for keys in self._wanted.values() for key in keys}
            for key in list(self._cache):
                if self._memory <= _MAX_MEMORY * 3 // 4:
                    break
                if key not in shown:
                    self._memory -= _bytes(self._cache.pop(key))
                    self._states.pop(key, None)

    # --- On worker threads ---

    def _work(self, task: Callable[[], None]) -> None:
        while not self._closed:
            try:
                task()
            except RuntimeError:
                if not self._closed:  # Otherwise the app is exiting
                    raise

    def _next(self, state: _State | None) -> _Key | None:
        """Wait for a wanted thumbnail in this state and mark it as busy. None: the app is exiting."""
        with self._changed:
            while not self._closed:
                for keys in self._wanted.values():
                    for key in keys:
                        if self._states.get(key) is state and key[0] not in self._making:
                            self._states[key] = _State.BUSY
                            if state is _State.MISSING:
                                self._making.add(key[0])
                            return key
                self._changed.wait()
            return None

    def _finish(self, key: _Key, state: _State, image: QImage | None = None) -> None:
        with self._changed:
            self._states[key] = state
            if key[0] in self._making:
                self._making.discard(key[0])
                # It may be wanted for another box as well, and can be loaded for that now
                for other in [k for k in self._states if k[0] == key[0]]:
                    if self._states[other] is _State.MISSING:
                        del self._states[other]
                        self._changed.notify_all()
            if state is _State.MISSING:
                self._changed.notify_all()
        if state is not _State.MISSING:
            self._finished.emit(key, image or QImage())

    def _load(self) -> None:
        if (key := self._next(None)) is None:
            return
        size = self._size
        state, image = _State.MISSING, None
        try:
            if stored := self.store.get(key[0], size):
                state = _State.FAILED
                image = QImage.fromData(stored.data) if stored.data else QImage()
                if not image.isNull():
                    state, image = _State.READY, _fit(image, stored.box, key[1])
        except (sqlite3.DatabaseError, OSError) as e:
            if not self._closed:  # Otherwise the store is closed already
                _log.warning("Could not read a thumbnail: %s", e)
        self._finish(key, state, image)

    def _make(self) -> None:
        if (key := self._next(_State.MISSING)) is None:
            return
        entry, size = key[0], self._size
        state, image = _State.FAILED, None
        try:
            made = _make_thumbnail(entry, size)
            if made is not None:
                if not made.isNull():
                    state, image = _State.READY, _fit(made, size, key[1])
                self.store.put(entry, size, _encode(made))  # Last, as it can be shown even if this fails
        except OSError:
            pass  # Tried again later. Not logged, as a disconnected drive would fill the log
        except Exception as e:
            if not self._closed:  # Otherwise the store is closed already
                _log.warning("Could not make a thumbnail of %s", entry.path, exc_info=e)
        self._finish(key, state, image)


def _bytes(pixmap: QPixmap) -> int:
    return pixmap.width() * pixmap.height() * 4


def _make_thumbnail(entry: Entry, size: int) -> QImage | None:
    """Null if the file has none. None: this may change, e.g. once FFmpeg is installed."""
    video = entry.ext in media.VIDEOS
    if not video and entry.ext not in media.IMAGES:
        return None
    if not video:
        reader = QImageReader(entry.path)
        reader.setAutoTransform(True)  # Photos can be stored rotated
        full = reader.size()
        if max(full.width(), full.height()) > size:
            reader.setScaledSize(full.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio))
        image = reader.read()
        if not image.isNull():
            return _shrink(image, QSize(size, size))  # In case the size was not known before
    with open(entry.path, "rb"):
        pass  # Raises an error if the file is not available now
    program = media.find_ffmpeg()
    if program is None:
        return None
    data = (media.video_frame if video else media.picture)(program, entry.path, size)
    return _shrink(QImage.fromData(data), QSize(size, size))


def _shrink(image: QImage, box: QSize) -> QImage:
    if image.width() <= box.width() and image.height() <= box.height():
        return image
    return image.scaled(box, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


def _fit(image: QImage, stored_box: int, box: _Box) -> QImage:
    """Scale to the box, but do not enlarge pictures that were smaller to begin with."""
    if max(image.width(), image.height()) < stored_box - 1:
        return _shrink(image, QSize(*box))
    return image.scaled(
        QSize(*box), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
    )


def _encode(image: QImage) -> bytes:
    if image.isNull():
        return b""
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    # WebP is smaller, but takes several times as long. JPEG has no transparency
    image.save(buffer, "WEBP" if image.hasAlphaChannel() else "JPEG", _QUALITY)
    return data.data()
