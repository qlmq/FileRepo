"""Gets icons with SHGetFileInfo and caches them."""

import ctypes
import queue
import threading
from ctypes import wintypes

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QImage, QPixmap

from filerepo.core.entries import Entry

_SHGFI_ICON = 0x100
_SHGFI_SMALLICON = 0x1  # 16 pixels instead of 32
_SHGFI_USEFILEATTRIBUTES = 0x10
_ATTR_DIRECTORY = 0x10
_ATTR_NORMAL = 0x80

# Kinds whose icon differs per file. All others share one per extension
_INDIVIDUAL = {"exe", "lnk", "ico", "cur", "ani", "url"}
_MAX_INDIVIDUAL = 5000


class _SHFILEINFOW(ctypes.Structure):
    _fields_ = [
        ("hIcon", wintypes.HICON),
        ("iIcon", ctypes.c_int),
        ("dwAttributes", wintypes.DWORD),
        ("szDisplayName", wintypes.WCHAR * 260),
        ("szTypeName", wintypes.WCHAR * 80),
    ]


_shell32 = ctypes.WinDLL("shell32")
_shell32.SHGetFileInfoW.argtypes = [
    wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(_SHFILEINFOW), wintypes.UINT, wintypes.UINT,
]
_shell32.SHGetFileInfoW.restype = ctypes.c_size_t
_user32 = ctypes.WinDLL("user32")
_user32.DestroyIcon.argtypes = [wintypes.HICON]


def _load(path: str, attributes: int, flags: int) -> QImage:
    info = _SHFILEINFOW()
    flags |= _SHGFI_ICON
    ok = _shell32.SHGetFileInfoW(path, attributes, ctypes.byref(info), ctypes.sizeof(info), flags)
    if not ok or not info.hIcon:
        return QImage()
    try:
        return QImage.fromHICON(info.hIcon)
    finally:
        _user32.DestroyIcon(info.hIcon)


class IconProvider(QObject):
    """Returns icons at once. File-specific ones load in the background, then updated is emitted."""

    updated = Signal()
    _loaded = Signal(object, QImage)

    def __init__(self, parent: QObject | None = None, large: bool = False) -> None:
        super().__init__(parent)
        self._size = 0 if large else _SHGFI_SMALLICON
        self._shared: dict[str, QPixmap] = {}
        self._individual: dict[tuple[str, int], QPixmap | None] = {}
        self._queue: queue.SimpleQueue[tuple[str, int]] = queue.SimpleQueue()
        self._loaded.connect(self._store, Qt.ConnectionType.QueuedConnection)
        self._thread: threading.Thread | None = None

    def get(self, entry: Entry) -> QPixmap:
        ext = entry.ext
        if ext in _INDIVIDUAL:
            key = (entry.path, entry.mtime_ns)
            if key not in self._individual:
                self._request(key)
            elif (pixmap := self._individual[key]) is not None:
                return pixmap
        kind = "\\" if entry.is_dir else ext
        pixmap = self._shared.get(kind)
        if pixmap is None:
            # The attributes and extension are enough: the name need not exist and the disk is not touched
            name, attr = ("folder", _ATTR_DIRECTORY) if entry.is_dir else (f"x.{ext}", _ATTR_NORMAL)
            pixmap = QPixmap.fromImage(_load(name, attr, _SHGFI_USEFILEATTRIBUTES | self._size))
            self._shared[kind] = pixmap
        return pixmap

    def _request(self, key: tuple[str, int]) -> None:
        if len(self._individual) >= _MAX_INDIVIDUAL:
            self._individual.clear()
        self._individual[key] = None
        self._queue.put(key)
        if self._thread is None:
            self._thread = threading.Thread(target=self._work, daemon=True)
            self._thread.start()

    def _work(self) -> None:
        ctypes.WinDLL("ole32").CoInitialize(None)  # Needed to resolve .lnk files
        while True:
            key = self._queue.get()
            image = _load(key[0], 0, self._size)
            try:
                self._loaded.emit(key, image)
            except RuntimeError:
                return  # The app is exiting

    def _store(self, key: tuple[str, int], image: QImage) -> None:
        if not image.isNull():
            self._individual[key] = QPixmap.fromImage(image)
            self.updated.emit()
