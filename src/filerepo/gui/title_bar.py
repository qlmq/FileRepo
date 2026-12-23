"""A title bar that has the menu in it.

The window keeps its native frame with the shadow, the resizing borders and snapping. Only the
caption at the top is given over to the contents, where TitleBar takes its place.
"""

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QEvent, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QGuiApplication, QPainter, QPalette
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QLabel, QMenu, QMenuBar, QSizePolicy, QWidget

from filerepo.gui import symbols

_WM_SETTINGCHANGE = 0x001A
_WM_DPICHANGED = 0x02E0
_WM_NCCALCSIZE = 0x0083
_WM_NCHITTEST = 0x0084
_WM_NCMOUSEMOVE = 0x00A0
_WM_NCLBUTTONDOWN = 0x00A1
_WM_NCLBUTTONUP = 0x00A2
_WM_NCLBUTTONDBLCLK = 0x00A3
_WM_NCMOUSELEAVE = 0x02A2
_HTCLIENT, _HTCAPTION, _HTMAXBUTTON, _HTTOP = 1, 2, 9, 12
_SM_CYCAPTION, _SM_CYSIZEFRAME, _SM_CXPADDEDBORDER = 4, 33, 92
_SWP_FRAMECHANGED = 0x0020 | 0x0001 | 0x0002 | 0x0004 | 0x0010  # Keeps size, position, order, focus
_TME_LEAVE, _TME_NONCLIENT = 0x02, 0x10

_HEIGHT = 30  # Of other title bars, if Windows does not tell
_LESS = 2  # How much lower ours is
_BUTTON_WIDTH = 46
_SYMBOL = 14  # Size of the symbols of the menus and the settings

# Characters of the icon font
_MINIMIZE, _MAXIMIZE, _RESTORE, _CLOSE = "\ue921", "\ue922", "\ue923", "\ue8bb"

# Blends in with the bar, without the line that the style draws below a menu bar
_MENU_STYLE = """
QMenuBar { background: transparent; border: none }
QMenuBar::item { background: transparent; padding: %dpx 8px %dpx 28px; border-radius: 4px }
QMenuBar::item:selected { background: rgba(128, 128, 128, 60) }
"""


class _TrackMouseEvent(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
        ("hwndTrack", wintypes.HWND), ("dwHoverTime", wintypes.DWORD),
    ]


_user32 = ctypes.WinDLL("user32")
_user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.DefWindowProcW.restype = ctypes.c_ssize_t
_user32.IsZoomed.argtypes = [wintypes.HWND]
_user32.GetDpiForWindow.argtypes = [wintypes.HWND]
_user32.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
_user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
_user32.TrackMouseEvent.argtypes = [ctypes.POINTER(_TrackMouseEvent)]


def _border(dpi: int) -> int:
    """The height of the resizing border in pixels."""
    return sum(_user32.GetSystemMetricsForDpi(m, dpi) for m in (_SM_CYSIZEFRAME, _SM_CXPADDEDBORDER))


class _Button(QAbstractButton):
    def __init__(self, glyph: str, hover: QColor | None = None, size: int = 10) -> None:
        super().__init__()
        self.glyph = glyph
        self.hovered = False
        self._hover = hover
        self._font = symbols.font(size)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def set_hovered(self, hovered: bool) -> None:
        if hovered != self.hovered:
            self.hovered = hovered
            self.update()

    def enterEvent(self, event) -> None:
        self.set_hovered(True)

    def leaveEvent(self, event) -> None:
        self.set_hovered(False)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        color = self.palette().color(QPalette.ColorRole.WindowText)
        if self.hovered:
            background = self._hover or QColor(color.red(), color.green(), color.blue(), 30)
            if self.isDown():
                background = background.lighter(115) if self._hover else background
            painter.fillRect(self.rect(), background)
            if self._hover:
                color = QColor(Qt.GlobalColor.white)
        elif not self.isActiveWindow():
            color.setAlpha(120)
        painter.setPen(color)
        painter.setFont(self._font)
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.glyph)


class _MenuBar(QMenuBar):
    """Shows a symbol before every text. By default, an icon would replace the text."""

    def add(self, symbol: str, entry: QMenu | QAction) -> None:
        act = entry.menuAction() if isinstance(entry, QMenu) else entry
        act.setProperty("symbol", symbol)
        self.addAction(act)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setPen(self.palette().color(QPalette.ColorRole.WindowText))
        painter.setFont(symbols.font(_SYMBOL))
        for act in self.actions():
            area = self.actionGeometry(act)
            if area.isEmpty():
                continue  # No space for it in a narrow window
            area.setLeft(area.left() + 8)
            area.setWidth(_SYMBOL)
            painter.drawText(area, Qt.AlignmentFlag.AlignCenter, act.property("symbol"))


class TitleBar(QWidget):
    """Goes to the top of its window, which must pass its nativeEvent on to native_event."""

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self._window = window
        self._native = QGuiApplication.platformName() == "windows"
        self._hwnd = 0
        self._pressed = False  # The maximize button, which Windows handles for us

        self._icon = QLabel()
        self._update_icon()
        self.menu = _MenuBar()
        self._menu_padding = (0, 0)
        self.menu.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.settings = _Button(symbols.SETTINGS, size=_SYMBOL)
        self._minimize = _Button(_MINIMIZE)
        self._maximize = _Button(_MAXIMIZE)
        self._close = _Button(_CLOSE, QColor("#c42b1c"))
        self._minimize.clicked.connect(window.showMinimized)
        self._maximize.clicked.connect(self._toggle_maximized)
        self._close.clicked.connect(window.close)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._icon)
        layout.addSpacing(4)
        layout.addWidget(self.menu, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch(1)
        self._buttons = self.settings, self._minimize, self._maximize, self._close
        for button in self._buttons:
            layout.addWidget(button)
        self._update_height()
        window.installEventFilter(self)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._update_height()

    def _update_height(self) -> None:
        # Everything in the bar has an even height. So must the bar, or the gaps above and below would differ
        text = self.fontMetrics().height()
        height = max((self._standard_height() - _LESS) // 2 * 2, (text + 5) // 2 * 2)  # More for large fonts
        item = min(text + 8, height - 2) // 2 * 2
        padding = (item - text) // 2, (item - text + 1) // 2
        if padding != self._menu_padding:
            self._menu_padding = padding
            self.menu.setStyleSheet(_MENU_STYLE % padding)
        self.setFixedHeight(height)
        for button in self._buttons:
            button.setFixedSize(_BUTTON_WIDTH, height)

    def _standard_height(self) -> int:
        """The height of the title bars of other windows, which the user can change in Windows."""
        if not self._native:
            return _HEIGHT
        dpi = _user32.GetDpiForWindow(self._hwnd) if self._hwnd else _user32.GetDpiForSystem()
        height = _user32.GetSystemMetricsForDpi(_SM_CYCAPTION, dpi)
        if not self._window.isMaximized():
            height += _border(dpi)  # Of a maximized window, this part is outside the screen
        return round(height * 96 / dpi)

    def _update_icon(self) -> None:
        self._icon.setPixmap(self._window.windowIcon().pixmap(16, 16))

    def _toggle_maximized(self) -> None:
        if self._window.isMaximized():
            self._window.showNormal()
        else:
            self._window.showMaximized()

    def eventFilter(self, watched, event) -> bool:
        match event.type():
            case QEvent.Type.WindowStateChange:
                self._maximize.glyph = _RESTORE if self._window.isMaximized() else _MAXIMIZE
                self._maximize.set_hovered(False)
                self._update_height()
                self.update()
            case QEvent.Type.WindowIconChange:
                self._update_icon()
            case QEvent.Type.WindowTitleChange | QEvent.Type.WindowActivate | QEvent.Type.WindowDeactivate:
                self.update()
        return False

    def paintEvent(self, event) -> None:
        """Draws the title in the middle of the window, or of the free space if that is too narrow."""
        left, right = self.menu.geometry().right() + 12, self.settings.x() - 12
        if right <= left:
            return
        painter = QPainter(self)
        color = self.palette().color(QPalette.ColorRole.WindowText)
        if not self.isActiveWindow():
            color.setAlpha(120)
        painter.setPen(color)
        metrics = self.fontMetrics()
        text = metrics.elidedText(self._window.windowTitle(), Qt.TextElideMode.ElideRight, right - left)
        width = metrics.horizontalAdvance(text)
        x = min(max((self.width() - width) // 2, left), right - width)
        painter.drawText(QRect(x, 0, width + 1, self.height()), Qt.AlignmentFlag.AlignVCenter, text)

    # --- Messages from Windows ---

    def native_event(self, message: int) -> tuple[bool, int] | None:
        """Returns what nativeEvent has to return, or None if the message is not for us."""
        if not self._native:
            return None
        msg = wintypes.MSG.from_address(int(message))
        kind = msg.message
        if kind == _WM_NCHITTEST:
            return True, self._hit_test(msg)
        if kind == _WM_NCCALCSIZE and msg.wParam:
            return True, self._calculate_frame(msg)
        if kind == _WM_NCMOUSEMOVE:
            self._maximize.set_hovered(msg.wParam == _HTMAXBUTTON)
            event = _TrackMouseEvent(ctypes.sizeof(_TrackMouseEvent), _TME_LEAVE | _TME_NONCLIENT, msg.hWnd, 0)
            _user32.TrackMouseEvent(ctypes.byref(event))
        elif kind in (_WM_SETTINGCHANGE, _WM_DPICHANGED):
            QTimer.singleShot(0, self, self._update_height)
        elif kind == _WM_NCMOUSELEAVE:
            self._maximize.set_hovered(False)
            self._pressed = False
        elif kind in (_WM_NCLBUTTONDOWN, _WM_NCLBUTTONDBLCLK) and msg.wParam == _HTMAXBUTTON:
            self._pressed = True
            return True, 0  # By default, Windows would draw a button of its own
        elif kind == _WM_NCLBUTTONUP and msg.wParam == _HTMAXBUTTON:
            if self._pressed:
                self._pressed = False
                self._toggle_maximized()
            return True, 0
        return None

    def showEvent(self, event) -> None:
        super().showEvent(event)
        hwnd = int(self._window.winId())
        if self._native and hwnd != self._hwnd:
            self._hwnd = hwnd
            self._update_height()  # The screen may have another scale
            _user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, _SWP_FRAMECHANGED)  # Calculate the frame again

    def _calculate_frame(self, msg: wintypes.MSG) -> int:
        """Let the contents begin at the top edge, but leave the other sides as they are."""
        area = wintypes.RECT.from_address(msg.lParam)
        top = area.top
        result = _user32.DefWindowProcW(msg.hWnd, msg.message, msg.wParam, msg.lParam)
        # A maximized window is larger than the screen by its borders
        area.top = top + (_border(_user32.GetDpiForWindow(msg.hWnd)) if _user32.IsZoomed(msg.hWnd) else 0)
        return result

    def _hit_test(self, msg: wintypes.MSG) -> int:
        result = _user32.DefWindowProcW(msg.hWnd, msg.message, msg.wParam, msg.lParam)
        if result != _HTCLIENT:
            return result
        point = wintypes.POINT(ctypes.c_short(msg.lParam).value, ctypes.c_short(msg.lParam >> 16).value)
        _user32.ScreenToClient(msg.hWnd, ctypes.byref(point))
        ratio = self.devicePixelRatioF()
        pos = self.mapFrom(self._window, QPoint(int(point.x / ratio), int(point.y / ratio)))
        if not self.rect().contains(pos):
            return _HTCLIENT
        if not _user32.IsZoomed(msg.hWnd) and point.y < _border(_user32.GetDpiForWindow(msg.hWnd)) // 2:
            return _HTTOP  # Resizes
        if self._maximize.geometry().contains(pos):
            return _HTMAXBUTTON  # Makes Windows 11 offer layouts to snap to
        if any(b.geometry().contains(pos) for b in (self.settings, self._minimize, self._close)):
            return _HTCLIENT
        if self.menu.actionAt(self.menu.mapFrom(self, pos)):
            return _HTCLIENT
        return _HTCAPTION
