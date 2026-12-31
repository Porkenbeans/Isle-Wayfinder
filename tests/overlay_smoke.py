"""Interactive Windows smoke test on a synthetic game window, never on EVRIMA."""
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QEventLoop, QPoint, QTimer, Qt
from PySide6.QtGui import QFont, QPainter, QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import desktop
from app import Companion, make_app
from navigation import Point, Preferences


class Sample(QWidget):
    location = '-123,456.7, 245,678.9, 1,203.4'
    show_panel = False
    column = 620

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.fillRect(self.rect(), QColor('#131c1a'))
            painter.setPen(QColor('#f3f4ef'))
            painter.setFont(QFont('Segoe UI', 14))
            painter.drawText(30, 55, self.location)
            if self.show_panel:
                painter.drawText(self.column, 40, 'Asset Location')
                painter.drawText(self.column, 70, 'Lat: -152,015.009')
                painter.drawText(self.column + 220, 70, 'Alt: 4,101.2')
                painter.drawText(self.column, 100, 'Long: -132,767.13')


def select():
    picker = QApplication.activeModalWidget()
    if isinstance(picker, desktop.Picker):
        QTest.mousePress(picker, Qt.LeftButton, pos=QPoint(21, 29))
        QTest.mouseRelease(picker, Qt.LeftButton, pos=QPoint(400, 67))


def cancel():
    picker = QApplication.activeModalWidget()
    if isinstance(picker, desktop.Picker):
        picker.reject()


def await_reading(c):
    loop = QEventLoop()
    timeout = QTimer(singleShot=True, interval=5500)
    timeout.timeout.connect(loop.quit)
    timeout.start()

    def read(tag, point, error):
        print('Reading', tag, point, error)
        loop.quit()

    c.reader.result.connect(read, Qt.QueuedConnection)
    loop.exec()
    c.reader.result.disconnect(read)
    assert timeout.isActive(), 'Timed out waiting for Windows OCR'


def press_tab(c):
    # Simulate just the state of Tab, without sending any desktop input.
    with patch.object(desktop, 'tab_down', return_value=True):
        c.check_panel()
    c.check_panel()


def test(app, sample, folder):
    app.processEvents()
    hwnd = int(sample.winId())
    path = Path(folder) / 'settings.json'
    path.write_text('{"ocr":false,"region":null,"opacity":85}')
    prefs = Preferences(path)
    assert prefs['auto_tab'] and prefs['opacity'] == 85
    c = Companion(prefs, app)
    c.sync()
    QTest.qWait(150)
    assert c.hud.isVisible() and desktop.foreground() == hwnd, 'HUD visibility or focus'
    assert desktop.client_rect(hwnd) == sample.geometry(), 'Physical screen to Qt conversion'
    ex_style = desktop.api(desktop.USER, 'GetWindowLongW', desktop.wt.LONG, desktop.wt.HWND, desktop.ct.c_int)
    flags = ex_style(int(c.hud.winId()), -20)
    assert flags & 0x20 and flags & 0x08000000, 'Native click-through and no-activate window flags'
    assert c.keys.registered == [desktop.MAP, desktop.MINI, desktop.SELECT], 'Shortcut conflict'
    # Deliver WM_HOTKEY only to this test window. No simulated system-wide keystrokes.
    desktop.post(hwnd, desktop.WM_HOTKEY, desktop.MINI, 0)
    QTest.qWait(150)
    assert not c.hud.isVisible(), 'F8 did not hide HUD'
    desktop.post(hwnd, desktop.WM_HOTKEY, desktop.MINI, 0)
    QTest.qWait(130)
    assert c.hud.isVisible(), 'F8 did not show HUD'
    print('Native shortcut dispatch and click-through HUD passed')
    assert c.nav.position is None and not c.probes and not c.prefs['region']
    sample.show_panel = True
    press_tab(c)
    await_reading(c)
    assert c.nav.position == Point(-152015.009, -132767.13), c.nav.position
    assert c.auto_region and c.auto_region[2] < .32 and c.hud.isVisible()
    assert not c.prefs['region'], 'No manual selection should be needed or written'
    sample.show_panel = False
    await_reading(c)
    assert not c.probes and c.nav.position == Point(-152015.009, -132767.13)
    sample.show_panel = True
    sample.column = 497
    press_tab(c)
    await_reading(c)  # old box is now clipped
    if c.probes and c.probes[0][1]:
        await_reading(c)  # discovery on the same press
    assert c.auto_region[0] < .5 and c.nav.position == Point(-152015.009, -132767.13)
    print('Tab alone found the initial field, stopped on close and re-found a shifted panel')
    c.nav.reset()
    sample.show_panel = False
    desktop.post(hwnd, desktop.WM_HOTKEY, desktop.SELECT, 0)
    QTimer.singleShot(380, select)
    QTimer.singleShot(2200, cancel)
    await_reading(c)
    assert c.nav.position == Point(-123456.7, 245678.9), f'First OCR fix: {c.nav.position}'
    sample.location = '-123,156.7, 245,678.9, 1,203.4'
    sample.update()
    await_reading(c)
    assert c.nav.position == Point(-123156.7, 245678.9), f'Second OCR fix: {c.nav.position}'
    assert len(c.nav.trail) == 2
    print('Optional custom area and two background Windows OCR fixes passed')
    sample.location = ''
    sample.update()
    await_reading(c)  # The game has closed its character panel.
    taps = []

    def toggle_panel(target):
        assert target == hwnd
        taps.append(target)
        sample.location = '' if sample.location else '-122,156.7, 245,678.9, 1,203.4'
        sample.update()
        return True

    desktop.tap_tab.side_effect = toggle_panel
    desktop.post(hwnd, desktop.WM_HOTKEY, desktop.MAP, 0)
    assert QTest.qWaitForWindowActive(c.window, 3000), 'Map refresh timed out'
    assert c.nav.position == Point(-122156.7, 245678.9) and c.nav.source == 'Map scan'
    assert len(taps) == 2 and not sample.location, 'Refresh did not restore the closed panel'
    assert c.window.isFullScreen() and c.window.isActiveWindow() and c.window.in_game, 'Full map did not open'
    assert not c.keys.registered and not c.hud.isVisible()
    c.window.search.setFocus()
    QTest.keyClicks(c.window.search, 'Central Dome')
    QTest.keyClick(c.window.search, Qt.Key_Return)
    assert c.nav.target == Point(110000, -46000)
    QTest.keyClick(c.window.chart, Qt.Key_M)
    QTest.qWaitForWindowActive(sample, 1000)
    c.sync()
    assert not c.window.in_game and c.hud.isVisible() and desktop.foreground() == hwnd, (
        'Return to game', c.window.in_game, c.hud.isVisible(), desktop.foreground(), hwnd, c.area)
    print('Full map, place search, waypoint and return of focus passed')
    sample.hide()
    QTest.qWait(190)
    assert not c.hud.isVisible() and not c.keys.registered, 'Foreground loss'
    c.stop()
    print('Foreground-only HUD and shortcut release passed')


if __name__ == '__main__':
    app = make_app()
    previous = desktop.foreground()
    sample = Sample(None, Qt.FramelessWindowHint)
    sample.setWindowTitle('Wayfinder test surface')
    sample.setGeometry(120, 120, 1024, 610)
    sample.show()
    sample.raise_()
    sample.activateWindow()
    desktop.activate(int(sample.winId()))
    try:
        assert QTest.qWaitForWindowActive(sample, 1800), 'Test window needs foreground focus'
        # A terminal cannot always take the system foreground from another app.
        # Keep source pixels and the simulated foreground inside our Qt process.
        def focused():
            window = app.activeWindow()
            return int(window.winId()) if window and window.isVisible() else None

        def source(rect):
            assert sample.geometry().contains(rect)
            return sample.grab(rect.translated(-sample.geometry().topLeft()))

        def activate(hwnd):
            if hwnd == int(sample.winId()):
                sample.activateWindow()
                sample.windowHandle().requestActivate()

        with tempfile.TemporaryDirectory() as folder, patch.object(desktop, 'foreground', focused), \
                patch.object(desktop, 'is_game_window', lambda hwnd, pid: hwnd == int(sample.winId())), \
                patch.object(desktop, 'grab', source), patch.object(desktop, 'activate', activate), \
                patch.object(desktop, 'tap_tab', return_value=False), patch.object(desktop, 'tab_available', return_value=True), \
                patch.object(desktop, 'tab_down', return_value=False):
            test(app, sample, folder)
    finally:
        sample.close()
        if previous:
            desktop.activate(previous)
