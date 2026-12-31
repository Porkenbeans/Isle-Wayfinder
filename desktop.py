"""Windows desktop integration: focus, shortcuts, client bounds and selection UI."""
import ctypes as ct
import os
from ctypes import wintypes as wt
from functools import lru_cache

from PySide6.QtCore import QAbstractNativeEventFilter, QPoint, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QDialog, QWidget

from art import MINT, WHITE, font, text, tint

USER = ct.WinDLL('user32', use_last_error=True)
KERNEL = ct.WinDLL('kernel32', use_last_error=True)
GAME_EXES = {'theisleclient-win64-shipping.exe', 'theisle-win64-shipping.exe', 'theisle.exe'}
WM_HOTKEY = 0x0312
WM_SHOW = 0x8000 + 71
MAP, MINI, SELECT = 0x4821, 0x4822, 0x4823
HOTKEYS = {'M': (0, 0x4D), 'Alt+M': (1, 0x4D), 'Ctrl+M': (2, 0x4D), 'F7': (0, 0x76), 'F10': (0, 0x79)}


def api(lib, name, result_type, *args):
    fn = getattr(lib, name)
    fn.restype, fn.argtypes = result_type, args
    return fn


foreground = api(USER, 'GetForegroundWindow', wt.HWND)
_key_state = api(USER, 'GetAsyncKeyState', ct.c_short, ct.c_int)
activate = api(USER, 'SetForegroundWindow', wt.BOOL, wt.HWND)
get_pid = api(USER, 'GetWindowThreadProcessId', wt.DWORD, wt.HWND, ct.POINTER(wt.DWORD))
get_client = api(USER, 'GetClientRect', wt.BOOL, wt.HWND, ct.POINTER(wt.RECT))
to_screen = api(USER, 'ClientToScreen', wt.BOOL, wt.HWND, ct.POINTER(wt.POINT))
register = api(USER, 'RegisterHotKey', wt.BOOL, wt.HWND, ct.c_int, wt.UINT, wt.UINT)
unregister = api(USER, 'UnregisterHotKey', wt.BOOL, wt.HWND, ct.c_int)
find_window = api(USER, 'FindWindowW', wt.HWND, wt.LPCWSTR, wt.LPCWSTR)
post = api(USER, 'PostMessageW', wt.BOOL, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
close_handle = api(KERNEL, 'CloseHandle', wt.BOOL, wt.HANDLE)
_FocusProc = ct.WINFUNCTYPE(None, wt.HANDLE, wt.DWORD, wt.HWND, wt.LONG, wt.LONG, wt.DWORD, wt.DWORD)
_watch = api(USER, 'SetWinEventHook', wt.HANDLE, wt.DWORD, wt.DWORD, wt.HMODULE, _FocusProc,
             wt.DWORD, wt.DWORD, wt.DWORD)
_unwatch = api(USER, 'UnhookWinEvent', wt.BOOL, wt.HANDLE)


def other_app_focused():
    hwnd, pid = foreground(), wt.DWORD()
    return bool(hwnd and get_pid(hwnd, ct.byref(pid)) and pid.value != os.getpid())


def tab_down():
    # Observe the normal game action without reserving Tab as a global hotkey.
    # Don't initiate captures for Alt+Tab, Ctrl+Tab or the Steam overlay.
    return bool(_key_state(0x09) & 0x8000) and not any(_key_state(k) & 0x8000 for k in (0x12, 0x11, 0x10))


class _Keyboard(ct.Structure):
    _fields_ = [('vk', wt.WORD), ('scan', wt.WORD), ('flags', wt.DWORD), ('time', wt.DWORD),
                ('extra', ct.c_size_t)]


class _Mouse(ct.Structure):
    _fields_ = [('x', wt.LONG), ('y', wt.LONG), ('data', wt.DWORD), ('flags', wt.DWORD),
                ('time', wt.DWORD), ('extra', ct.c_size_t)]


class _InputData(ct.Union):
    # Windows requires the size of the whole INPUT union, even for a key tap.
    _fields_ = [('keyboard', _Keyboard), ('mouse', _Mouse)]


class _Input(ct.Structure):
    _fields_ = [('kind', wt.DWORD), ('data', _InputData)]


_send_input = api(USER, 'SendInput', wt.UINT, wt.UINT, ct.POINTER(_Input), ct.c_int)


def tab_available():
    # Wait out Alt+M / Ctrl+M and never turn a refresh into an OS shortcut.
    return not any(_key_state(k) & 0x8000 for k in (0x09, 0x10, 0x11, 0x12, 0x5B, 0x5C))


def tap_tab(hwnd):
    """One ordinary Tab press, only for a map request in the same foreground game."""
    pair = (_Input * 2)()
    for event, flags in zip(pair, (0, 0x0002)):  # down, KEYEVENTF_KEYUP
        event.kind = 1  # INPUT_KEYBOARD
        event.data.keyboard = _Keyboard(0x09, 0x0F, flags)
    if not hwnd or active_game() != hwnd or not tab_available():
        return False
    return _send_input(2, pair, ct.sizeof(_Input)) == 2


class _ProcessEntry(ct.Structure):
    _fields_ = [('size', wt.DWORD), ('usage', wt.DWORD), ('pid', wt.DWORD), ('heap', ct.c_size_t),
                ('module', wt.DWORD), ('threads', wt.DWORD), ('parent', wt.DWORD), ('priority', wt.LONG),
                ('flags', wt.DWORD), ('name', wt.WCHAR * 260)]


snapshot = api(KERNEL, 'CreateToolhelp32Snapshot', wt.HANDLE, wt.DWORD, wt.DWORD)
process_first = api(KERNEL, 'Process32FirstW', wt.BOOL, wt.HANDLE, ct.POINTER(_ProcessEntry))
process_next = api(KERNEL, 'Process32NextW', wt.BOOL, wt.HANDLE, ct.POINTER(_ProcessEntry))


@lru_cache(maxsize=16)
def is_game_window(hwnd, pid):
    # Match the foreground PID against the Windows task list. No game handle,
    # game files, game input, or game data are needed.
    handle = snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if handle == ct.c_void_p(-1).value:
        return False
    try:
        entry = _ProcessEntry(size=ct.sizeof(_ProcessEntry))
        ok = process_first(handle, ct.byref(entry))
        while ok:
            if entry.pid == pid:
                return entry.name.casefold() in GAME_EXES
            ok = process_next(handle, ct.byref(entry))
        return False
    finally:
        close_handle(handle)


def active_game():
    hwnd, pid = foreground(), wt.DWORD()
    if hwnd and get_pid(hwnd, ct.byref(pid)) and is_game_window(hwnd, pid.value):
        return hwnd
    return None


def client_rect(hwnd):
    rect, pos = wt.RECT(), wt.POINT()
    if not get_client(hwnd, ct.byref(rect)) or not to_screen(hwnd, ct.byref(pos)):
        return None
    # Qt retains native monitor origins on Windows; its sizes and offsets
    # within each display are device-independent pixels.
    for screen in QGuiApplication.screens():
        bounds, dpi = screen.geometry(), screen.devicePixelRatio()
        native = QRect(bounds.topLeft(), bounds.size() * dpi)
        if native.contains(pos.x + rect.right // 2, pos.y + rect.bottom // 2):
            start = (QPoint(pos.x, pos.y) - bounds.topLeft()) / dpi
            area = QRect(start.x(), start.y(), round(rect.right / dpi), round(rect.bottom / dpi))
            area.translate(bounds.topLeft())
            if area.width() >= 500 and area.height() >= 350:
                return area
    return None


def visible_client(bounds):
    screen = QGuiApplication.screenAt(bounds.center())
    return bounds.intersected(screen.geometry()) if screen else QRect()


def crop_rect(bounds, region):
    x, y, w, h = region
    rect = QRect(bounds.x() + round(x * bounds.width()), bounds.y() + round(y * bounds.height()),
                 round(w * bounds.width()), round(h * bounds.height()))
    return rect.intersected(bounds)


def grab(rect):
    screen = QGuiApplication.screenAt(rect.center())
    if not screen or not screen.geometry().contains(rect):
        return None
    start = rect.topLeft() - screen.geometry().topLeft()
    pixmap = screen.grabWindow(0, start.x(), start.y(), rect.width(), rect.height())
    return None if pixmap.isNull() else pixmap


class Shortcuts(QAbstractNativeEventFilter):
    """Use normal OS shortcuts only during gameplay; no keyboard hooks."""
    def __init__(self, callback, sync):
        super().__init__()
        self.callback = callback
        self.current = None
        self.registered = []
        QGuiApplication.instance().installNativeEventFilter(self)
        # EVENT_SYSTEM_FOREGROUND, WINEVENT_OUTOFCONTEXT: Windows delivers
        # foreground changes on this UI thread. Release shortcuts immediately,
        # before the ordinary timer would next notice a switch to another app.
        def foreground_changed(_event, _code, _hwnd, _obj, _child, _thread, _time):
            self.bind(None)
            QTimer.singleShot(0, sync)

        self._notify = _FocusProc(foreground_changed)
        self._watcher = _watch(3, 3, None, self._notify, 0, 0, 0)

    def close(self):
        if self._watcher:
            _unwatch(self._watcher)
            self._watcher = None
        self.bind(None)
        QGuiApplication.instance().removeNativeEventFilter(self)

    def bind(self, key):
        if key == self.current:
            return []
        for action in self.registered:
            unregister(None, action)
        self.registered.clear()
        self.current = key
        failed = []
        if key:
            for action, title, (mods, code) in [(MAP, key, HOTKEYS[key]), (MINI, 'F8', (0, 0x77)), (SELECT, 'F9', (0, 0x78))]:
                if register(None, action, mods | 0x4000, code):  # MOD_NOREPEAT
                    self.registered.append(action)
                else:
                    failed.append(title)
        return failed

    def nativeEventFilter(self, event_type, message):
        if event_type in (b'windows_generic_MSG', b'windows_dispatcher_MSG'):
            msg = wt.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam in self.registered:
                action = msg.wParam
                QTimer.singleShot(0, lambda: self.callback(action))
                return True, 0
            if msg.message == WM_SHOW:
                QTimer.singleShot(0, lambda: self.callback(WM_SHOW))
                return True, 0
        return False, 0


class Banner(QWidget):
    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.timeout = QTimer(self, singleShot=True)
        self.timeout.timeout.connect(self.hide)

    def flash(self, area, message):
        self.message = message
        self.resize(min(610, area.width() - 20), 46)
        self.move(area.center().x() - self.width() // 2, area.bottom() - 110)
        self.show()
        self.update()
        self.timeout.start(3800)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(QColor('#537c71')))
            p.setBrush(tint('#0b1c1e', 245))
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 11, 11)
            text(p, self.rect(), self.message, MINT, font(14, True))


class Picker(QDialog):
    """Freeze Tab for one selection, then discard the frame. Never write it to disk."""
    def __init__(self, rect, frame):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.frame = frame
        self.setGeometry(rect)
        self.setCursor(Qt.CrossCursor)
        self.start = None
        self.region = QRect()
        self.message = 'Drag around the coordinates, including minus signs.   ·   Esc to cancel'

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.start = event.position().toPoint()
            self.region = QRect()

    def mouseMoveEvent(self, event):
        if self.start is not None:
            self.region = QRect(self.start, event.position().toPoint()).normalized().intersected(self.rect())
            self.update()

    def mouseReleaseEvent(self, event):
        if self.start is None:
            return
        self.mouseMoveEvent(event)
        self.start = None
        if 65 <= self.region.width() <= self.width() * .8 and 9 <= self.region.height() <= self.height() * .35:
            self.accept()
        else:
            self.message = 'Select only the location text. Please drag again.   ·   Esc to cancel'
            self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.drawPixmap(self.rect(), self.frame)
            p.save()
            p.setClipRegion(self.rect_region())
            p.fillRect(self.rect(), tint('#030e14', 125))
            p.restore()
            p.setPen(QPen(QColor(MINT), 2))
            p.drawRect(self.region)
            width = min(self.width() - 20, 640)
            y = self.height() - 93 if self.region.center().y() < self.height() / 2 else 35
            box = QRectF((self.width() - width) * .5, y, width, 55)
            p.setBrush(QColor('#102123'))
            p.drawRoundedRect(box, 10, 10)
            text(p, box, self.message, WHITE, font(15, True))

    def rect_region(self):
        from PySide6.QtGui import QRegion
        return QRegion(self.rect()).subtracted(QRegion(self.region))
