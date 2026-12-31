"""Isle Wayfinder — local EVRIMA map companion for Windows."""
import logging
import sys
import time
from dataclasses import dataclass
from enum import Enum, auto

from PySide6.QtCore import QObject, QLockFile, QTimer, Qt, Slot
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

import desktop
from chart import Cartography, MiniFace
from interface import Window, STYLE
from navigation import ASSETS, USER_DIR, Navigation, Preferences, parse_location
from reader import Discovery, PANEL_ONLY, Reader


# Relative to the game client, so ultrawide monitors and UI scaling need no setup.
UPPER_RIGHT = (.44, 0., .56, .29)
UPPER_BAND = (0., 0., 1., .36)
NO_READING = 'No new reading. Open Tab in EVRIMA to refresh your position.'


class MapStep(Enum):
    CHECK = auto()    # Look for an already visible panel before sending anything.
    OBSERVE = auto()  # The player opened Tab. Leave it in their control.
    OPEN = auto()
    READ = auto()     # Wayfinder opened Tab for this map request.
    CLOSE = auto()
    SHOW = auto()


@dataclass
class PendingMap:
    step: MapStep
    deadline: float
    panel_seen: bool = False
    cancelled: bool = False
    notice: str = ''


class Companion(QObject):
    def __init__(self, prefs, app):
        super().__init__()
        self.prefs = prefs
        self.nav = Navigation(prefs)
        self.atlas = Cartography(self.nav)
        self.window = Window(self.atlas)
        self.window.winId()  # allow a second launcher invocation to restore even a hidden window
        self.hud = MiniFace(self.atlas, hud=True)
        self.banner = desktop.Banner()
        self.reader = Reader()
        self.reader.result.connect(self.read_result, Qt.QueuedConnection)
        self.window.dismiss.connect(self.dismiss)
        self.window.paste.connect(lambda: self.read_clipboard(True))
        self.window.miniToggled.connect(self.toggle_mini)
        self.window.prefsChanged.connect(self.hud.update)
        self.window.prefsChanged.connect(self.update_hud)
        self.game = self.area = None
        self.picker = None
        self.selecting = self.scanner_failed = False
        self.retry = None
        self.epoch = self.next_scan = 0
        self.auto_region = None
        self.probes = []
        self.pending_map = None
        self.tab_was_down = False
        self.tab_timer = QTimer(self, interval=16, timerType=Qt.PreciseTimer)
        self.tab_timer.timeout.connect(self.check_panel)
        self.keys = desktop.Shortcuts(self.command, self.sync)
        self.clipboard = app.clipboard()
        self.clipboard.dataChanged.connect(self.clipboard_event)
        self.tray = QSystemTrayIcon(self.window.windowIcon(), self)
        self.tray.setToolTip('Isle Wayfinder  ·  Gateway')
        self.menu = QMenu()
        self.menu.addAction('Open Wayfinder', self.show_desktop)
        self.menu.addAction('Toggle mini-map', self.toggle_mini)
        self.menu.addSeparator()
        self.menu.addAction('Exit Wayfinder', app.quit)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.tray_click)
        self.tray.show()
        self.focus_timer = QTimer(self, interval=90)
        self.focus_timer.timeout.connect(self.sync)
        self.focus_timer.start()
        self.clock = QTimer(self, interval=1000)
        self.clock.timeout.connect(self.tick)
        self.clock.start()
        app.aboutToQuit.connect(self.stop)

    def start(self):
        self.sync()
        if self.area:
            self.banner.flash(self.area, f'Wayfinder ready    ·    {self.prefs["key"]}  Map    ·    F8  Mini-map    ·    Tab  Location')
        else:
            self.show_desktop()

    def stop(self):
        self.focus_timer.stop()
        self.stop_scanning()
        self.clock.stop()
        self.keys.close()
        self.tray.hide()
        self.reader.pool.waitForDone(3000)

    def tray_click(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            self.show_desktop()

    def show_desktop(self):
        if self.pending_map:
            self.stop_scanning()
        if self.window.in_game:
            self.close_overlay(False)
        self.window.showNormal()
        self.window.raise_()
        self.window.activateWindow()
        self.window.chart.setFocus()

    def open_overlay(self, hwnd):
        self.keys.bind(None)
        self.stop_scanning()
        self.hud.hide()
        self.banner.hide()
        self.previous = self.window.saveGeometry()
        self.game = hwnd
        self.window.hide()
        self.window.in_game = True
        self.window.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        self.window.setGeometry(self.area)
        self.window.search.clear()
        self.window.timeout.stop()
        self.window.showFullScreen()
        self.window.raise_()
        self.window.activateWindow()
        desktop.activate(int(self.window.winId()))
        self.window.chart.setFocus()
        self.window.refresh()

    def close_overlay(self, restore_game=True):
        self.window.hide()
        self.window.in_game = False
        self.window.setWindowFlag(Qt.WindowStaysOnTopHint, False)
        self.window.setWindowState(Qt.WindowNoState)
        self.window.restoreGeometry(self.previous)
        self.window.refresh()
        if restore_game and self.game:
            desktop.activate(self.game)

    def dismiss(self):
        if self.window.in_game:
            self.close_overlay()
        elif QSystemTrayIcon.isSystemTrayAvailable():
            self.window.hide()
        else:
            self.window.showMinimized()

    def toggle_mini(self):
        self.prefs['mini'] = not self.prefs['mini']
        self.prefs.save()
        self.window.refresh()
        if self.window.isVisible():
            self.window.notice('Mini-map enabled while EVRIMA is active.' if self.prefs['mini'] else 'Mini-map hidden.')

    def command(self, action):
        if action == desktop.WM_SHOW:
            self.show_desktop()
            return
        hwnd = desktop.active_game()
        if self.selecting or not hwnd or not self.area:
            return
        if pending := self.pending_map:
            if action == desktop.MAP:
                # A second press cancels the map. Finish closing a panel we opened.
                if pending.step in (MapStep.READ, MapStep.CLOSE):
                    pending.cancelled = not pending.cancelled
                else:
                    self.stop_scanning()
                    self.update_hud()
            return
        if self.window.in_game:
            if action == desktop.MAP:
                self.dismiss()
            return
        if action == desktop.MAP:
            if (self.prefs['refresh_on_map'] and self.prefs['auto_tab'] and not self.scanner_failed
                    and hwnd == self.game):
                self.request_map()
            else:
                self.open_overlay(hwnd)
        elif action == desktop.MINI:
            self.toggle_mini()
        elif action == desktop.SELECT:
            self.selecting = True
            self.stop_scanning()
            self.keys.bind(None)
            self.hud.hide()
            self.banner.hide()
            QTimer.singleShot(95, lambda: self.pick_region(hwnd))

    def update_hud(self):
        if self.selecting or self.pending_map or self.window.in_game or not self.area or not self.prefs['mini']:
            self.hud.hide()
            return
        bounds = desktop.visible_client(self.area)
        if bounds.width() < 300 or bounds.height() < 320:
            self.hud.hide()
            return
        size = min(self.prefs['size'], bounds.height() - 85, bounds.width() - 50)
        right, top = 'right' in self.prefs['corner'], 'Top' in self.prefs['corner']
        x = bounds.right() - size - 25 if right else bounds.left() + 25
        y = bounds.top() + min(145, bounds.height() // 8) if top else bounds.bottom() - size - 70
        y = min(y, bounds.bottom() - size - 32)
        self.hud.setGeometry(x, y, size, size + 30)
        region = self.auto_region or self.prefs['region']
        if self.prefs['auto_tab'] and region:
            field = desktop.crop_rect(self.area, region)
            if self.hud.geometry().intersects(field):
                # Prefer the same corner but never cover the text we need to read.
                if field.bottom() + size + 50 < bounds.bottom():
                    self.hud.move(x, field.bottom() + 14)
                else:
                    self.hud.move(bounds.left() + 20 if right else bounds.right() - size - 20, y)
        self.hud.setWindowOpacity(self.prefs['opacity'] / 100)
        self.hud.show()

    def sync(self):
        if self.selecting:
            if self.picker and desktop.other_app_focused() and not desktop.active_game():
                self.picker.reject()
            return
        hwnd = desktop.active_game()
        if self.window.in_game:
            if not hwnd and desktop.other_app_focused():
                if dialog := QApplication.activeModalWidget():
                    dialog.reject()
                self.close_overlay(False)
            else:
                # Windows may keep the game focused until the first click on
                # the map; still let the user dismiss it with the map key.
                self.keys.bind(self.prefs['key'] if hwnd else None)
                return
        area = desktop.client_rect(hwnd) if hwnd else None
        if self.area != area or (hwnd and hwnd != self.game):
            if (hwnd and hwnd != self.game) or (self.area and area and self.area.size() != area.size()):
                self.auto_region = None
            self.stop_scanning()
            self.area = area
            if hwnd:
                if self.game and self.game != hwnd:
                    self.nav.reset()
                self.game = hwnd
            else:
                self.banner.hide()
            self.window.game_active = bool(area)
            self.window.refresh()
        failures = self.keys.bind(self.prefs['key'] if area else None)
        if failures:
            self.banner.flash(area, 'Shortcut already in use: ' + ', '.join(failures) + '. Check Wayfinder settings.')
        if area and self.prefs['auto_tab'] and (not self.scanner_failed or self.pending_map):
            if not self.tab_timer.isActive():
                self.tab_timer.start()
        elif self.tab_timer.isActive():
            self.stop_scanning()

    def stop_scanning(self):
        self.tab_timer.stop()
        self.tab_was_down = False
        self.pending_map = None
        self.retry = None
        self.probes.clear()
        self.epoch += 1

    def panel_probes(self, closing=False):
        cached = self.auto_region or self.prefs['region']
        probes = [(cached, False)] if cached else []
        if not closing:
            probes.extend([(UPPER_RIGHT, True), (UPPER_BAND, True)])
        return probes

    def request_map(self):
        """Keep EVRIMA in front until we have read its panel, or the wait expires."""
        now = time.monotonic()
        self.hud.hide()
        self.banner.hide()
        self.retry = None
        self.pending_map = PendingMap(MapStep.CHECK, now + 1.5)
        if self.probes or self.reader.pool.activeThreadCount() or desktop.tab_down():
            # Join a manual Tab read rather than invalidating its pending result.
            self.pending_map.step = MapStep.OBSERVE
            if not self.probes:
                self.probes = self.panel_probes()
            self.next_scan = min(self.next_scan, now + .12)
        else:
            cached = self.auto_region or self.prefs['region']
            self.probes = [(cached, False)] if cached else [(UPPER_BAND, True)]
            self.next_scan = now + .045  # let the compositor remove the mini-map

    def finish_map(self, notice=''):
        pending = self.pending_map
        # Never close a panel the player opened, or blindly tap again when the
        # game ignored the first tap. Labels alone confirm an unreadable panel.
        if pending.step == MapStep.READ and pending.panel_seen:
            self.epoch += 1
            self.probes.clear()
            pending.step = MapStep.CLOSE
            pending.deadline = time.monotonic() + .45
            pending.notice = notice
            return
        if pending.cancelled or desktop.active_game() != self.game:
            self.stop_scanning()
            self.sync()
            self.update_hud()
            return
        self.open_overlay(self.game)
        if notice:
            self.window.notice(notice)

    def advance_map(self, now):
        """Run on the normal panel timer. Only the reading states need screen captures."""
        pending = self.pending_map
        if pending.step == MapStep.SHOW:
            if now >= self.next_scan:
                self.finish_map(pending.notice)
            return True
        if now >= pending.deadline:
            if pending.step == MapStep.CLOSE:
                self.finish_map('The Tab panel may still be open. Check it when you return to EVRIMA.')
            else:
                self.finish_map(NO_READING)
            return True
        if pending.step not in (MapStep.OPEN, MapStep.CLOSE):
            return False
        if not desktop.tab_available():
            return True
        if not desktop.tap_tab(self.game):
            self.finish_map('Could not toggle the EVRIMA panel. Use Tab to update manually.')
        elif pending.step == MapStep.OPEN:
            pending.step = MapStep.READ
            pending.deadline = now + 1.4
            self.next_scan = now + .16
            self.probes = self.panel_probes()
        else:
            # Let the game process the closing tap before transferring focus.
            pending.step = MapStep.SHOW
            self.next_scan = now + .06
        return True

    def check_panel(self):
        """A normal Tab or map press starts a short search. No OCR loop during ordinary play."""
        if not self.area or self.selecting or self.window.in_game or not self.prefs['auto_tab']:
            return
        if self.pending_map and desktop.active_game() != self.game:
            self.stop_scanning()
            return
        now = time.monotonic()
        down = desktop.tab_down()
        if down and not self.tab_was_down and desktop.active_game() == self.game:
            if self.pending_map:
                # A real Tab press takes ownership, including during an OCR job.
                self.pending_map.step = MapStep.OBSERVE
                self.epoch += 1
            cached = self.auto_region or self.prefs['region']
            closing = cached and self.probes == [(cached, False)] and now - self.nav.updated < .8
            # Retry through the panel fade-in and re-discover a moved field. A
            # successful read replaces this finite list with one small follow-up.
            self.probes = self.panel_probes(closing)
            self.next_scan = now + .12
        self.tab_was_down = down
        if self.pending_map and self.advance_map(now):
            return
        if not self.probes or now < self.next_scan or self.reader.pool.activeThreadCount():
            return
        if desktop.active_game() != self.game:
            self.stop_scanning()
            return
        region, discover = self.probes[0]
        rect = desktop.crop_rect(self.area, region)
        if self.hud.isVisible() and self.hud.geometry().intersects(rect):
            # Give the compositor time to remove the overlay from the reading.
            self.hud.hide()
            self.next_scan = now + .045
            return
        self.probes.pop(0)
        self.next_scan = now + .22
        frame = desktop.grab(rect)
        if frame is not None and desktop.active_game() == self.game:
            self.reader.submit(frame.toImage(), (self.epoch, False, region), discover=discover)
        elif self.pending_map:
            self.finish_map('Unable to read the game window. Check borderless mode and try Tab.')
        elif not self.probes:
            self.update_hud()

    def tick(self):
        if self.window.isVisible():
            self.window.update_age()
            if self.nav.position and 60 <= time.monotonic() - self.nav.updated < 62:
                self.window.chart.update()
        if self.hud.isVisible() and self.nav.position:
            self.hud.update()

    def clipboard_event(self):
        if self.prefs['clipboard'] and desktop.active_game():
            QTimer.singleShot(35, lambda: self.read_clipboard(False))

    def read_clipboard(self, manual):
        if not manual and not desktop.active_game():
            return
        pos = parse_location(self.clipboard.text(), manual=manual)
        if pos is None:
            if manual:
                self.window.notice('No Gateway coordinates found. Click Asset Location in EVRIMA, then paste again.')
            return
        self.epoch += 1
        self.probes.clear()
        self.apply_fix(pos, 'Pasted' if manual else 'Copy Location')
        if manual:
            self.window.chart.locate()

    def apply_fix(self, pos, source):
        self.retry = None
        self.nav.locate(pos, source)
        if self.pending_map and self.window.chart.zoom == 1:
            self.window.chart.fit()
        elif (self.pending_map or self.window.chart.follow) and self.window.chart.zoom > 1:
            self.window.chart.move_to(pos, follow=True)
        self.window.refresh()
        if self.pending_map:
            self.pending_map.panel_seen = True
            self.finish_map()

    def pick_region(self, hwnd):
        try:
            if desktop.active_game() != hwnd:
                return
            area = desktop.client_rect(hwnd)
            frame = desktop.grab(area) if area else None
            if frame is None:
                self.banner.flash(self.area, 'Use borderless mode on one monitor, then press F9 again.')
                return
            picker = desktop.Picker(area, frame)
            self.picker = picker
            QTimer.singleShot(0, picker.activateWindow)
            accepted = picker.exec()
            if not desktop.other_app_focused():
                desktop.activate(hwnd)
            if not accepted:
                return
            r = picker.region
            self.prefs['region'] = [r.x() / area.width(), r.y() / area.height(),
                                    r.width() / area.width(), r.height() / area.height()]
            self.prefs['auto_tab'] = True
            self.auto_region = None
            self.prefs.save()
            self.scanner_failed = False
            self.next_scan = time.monotonic() + 1.0
            crop = frame.copy(desktop.crop_rect(frame.rect(), self.prefs['region'])).toImage()
            self.reader.submit(crop, (self.epoch, True, self.prefs['region']))
        finally:
            self.picker = None
            self.selecting = False
            self.window.refresh()

    @Slot(object, object, str)
    def read_result(self, tag, position, error):
        epoch, first, region = tag
        if epoch != self.epoch or not self.prefs['auto_tab'] or not self.area:
            return
        pending = self.pending_map
        if pending and desktop.active_game() != self.game:
            self.stop_scanning()
            return
        if error:
            logging.error('Windows OCR unavailable: %s', error)
            self.scanner_failed = True
            if pending:
                self.finish_map('Windows OCR unavailable. Click the coordinates on Tab to update instead.')
                return
            self.stop_scanning()
            self.update_hud()
            self.banner.flash(self.area, 'Windows OCR unavailable. Click the coordinates on Tab to update instead.')
            return
        if pending and position:
            pending.panel_seen = True
            if pending.step == MapStep.CHECK:
                pending.step = MapStep.OBSERVE
                if position is PANEL_ONLY:
                    self.probes = self.panel_probes()
        if not position or position is PANEL_ONLY:
            if pending and pending.step == MapStep.CHECK:
                pending.step = MapStep.OPEN
                pending.deadline = time.monotonic() + .5
                return
            if pending and not self.probes:
                self.finish_map(NO_READING)
                return
            if not self.probes:
                self.update_hud()
            if first:
                self.banner.flash(self.area, 'No fix. The next time you open Tab, Wayfinder will search automatically.')
            return
        if isinstance(position, Discovery):
            x, y, w, h = region
            left, top, width, height = position.region
            self.auto_region = (x + left * w, y + top * h, width * w, height * h)
            region = self.auto_region
            position = position.point
            self.update_hud()
        self.probes = [(region, False)]
        self.next_scan = time.monotonic() + (.08 if pending else .38)
        if not first and self.nav.position and position.distance(self.nav.position) > 300:
            # A missed minus sign can put the marker across the island. Require
            # a second, consistent frame for such a jump. Copy Location wins.
            if not self.retry or position.distance(self.retry) > 40:
                self.retry = position
                return
        self.apply_fix(position, 'Map scan' if pending else 'Tab scan')
        if first:
            self.banner.flash(self.area, f'Tab scan ready   ·   Lat {position.lat:,.0f}    Long {position.lon:,.0f}')


def make_app():
    app = QApplication(sys.argv)
    app.setApplicationName('Isle Wayfinder')
    app.setWindowIcon(QIcon(str(ASSETS / 'wayfinder.ico')))
    app.setQuitOnLastWindowClosed(False)
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE)
    return app


def main():
    app = make_app()
    USER_DIR.mkdir(exist_ok=True, parents=True)
    logging.basicConfig(filename=USER_DIR / 'app.log', level=logging.WARNING,
                        format='%(asctime)s %(levelname)s %(message)s', encoding='utf-8')
    if '--self-test' in sys.argv:
        from diagnostics import self_test
        return self_test(app)
    lock = QLockFile(str(USER_DIR / 'wayfinder.lock'))
    lock.setStaleLockTime(0)
    if not lock.tryLock(250):
        hwnd = desktop.find_window(None, 'Isle Wayfinder  ·  Gateway')
        if hwnd:
            desktop.post(hwnd, desktop.WM_SHOW, 0, 0)
        return 0
    try:
        controller = Companion(Preferences(), app)
        controller.start()
        return app.exec()
    except Exception:
        logging.exception('Startup failed')
        QMessageBox.critical(None, 'Isle Wayfinder', f'Unable to start. See {USER_DIR / "app.log"} for details.')
        return 1
    finally:
        lock.unlock()


if __name__ == '__main__':
    sys.exit(main())
