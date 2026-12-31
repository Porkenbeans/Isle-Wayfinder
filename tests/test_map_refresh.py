"""Drive the real map shortcut and scanner with a fake desktop and clock. No OS input."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import DEFAULT, Mock, patch

from PySide6.QtCore import QRect

import app
import desktop
from navigation import Point, Preferences
from reader import Discovery, PANEL_ONLY


class MapRefresh(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        settings = Path(folder) / 'settings.json'
        settings.write_text('{"auto_tab":true,"target":["Water",1200,2300]}')
        self.now = time.monotonic()
        self.keys = set()
        self.panel = False
        self.position = Point(-152015.009, -132767.13)
        self.taps = []
        self.enterContext(patch.multiple(app, Cartography=DEFAULT, Window=DEFAULT, MiniFace=DEFAULT,
                                         QSystemTrayIcon=DEFAULT, QMenu=DEFAULT, QTimer=DEFAULT, Reader=DEFAULT,
                                         time=Mock(monotonic=lambda: self.now)))
        self.enterContext(patch.multiple(desktop, Shortcuts=DEFAULT, Banner=DEFAULT, activate=DEFAULT,
                                         active_game=Mock(return_value=41), client_rect=lambda _: QRect(0, 0, 1920, 1080),
                                         visible_client=lambda r: r, grab=Mock(), _send_input=self.send,
                                         _key_state=lambda key: 0x8000 if key in self.keys else 0))
        self.c = c = app.Companion(Preferences(settings), Mock())
        c.window.in_game = False
        c.window.chart.zoom = 4
        c.window.chart.follow = False
        c.hud.isVisible.return_value = False
        c.reader.pool.activeThreadCount.return_value = 0
        c.reader.submit.side_effect = self.read
        c.keys.bind.return_value = []
        c.sync()

    def send(self, count, events, size):
        self.assertEqual(count, 2)
        self.assertEqual([(e.kind, e.data.keyboard.vk, e.data.keyboard.flags) for e in events],
                         [(1, 9, 0), (1, 9, 2)])
        self.assertFalse(self.keys)
        self.assertFalse(self.c.window.in_game)
        self.assertEqual(desktop.active_game(), 41)
        self.panel = not self.panel
        self.taps.append(self.panel)
        return count

    def read(self, image, tag, *, discover):
        fix = self.position if self.panel else None
        if isinstance(fix, Point) and discover:
            fix = Discovery(fix, (.4, .1, .2, .2))
        self.c.read_result(tag, fix, '')

    def advance(self, seconds=2):
        for _ in range(round(seconds / .02)):
            self.now += .02
            self.c.check_panel()

    def test_map_alone_finds_new_position_restores_panel_and_preserves_waypoint(self):
        c = self.c
        c.nav.locate(Point(-110000, -120000), 'Tab scan')  # large jump needs confirmation
        c.command(desktop.MAP)
        self.advance(.28)
        self.assertEqual(c.nav.source, 'Tab scan')
        self.advance()
        self.assertEqual(self.taps, [True, False])
        self.assertTrue(c.window.in_game)
        self.assertEqual(c.nav.position, self.position)
        self.assertEqual(c.nav.source, 'Map scan')
        self.assertEqual(c.nav.target, Point(1200, 2300))
        c.window.chart.move_to.assert_called_once_with(self.position, follow=True)
        c.command(desktop.MAP)
        self.assertFalse(c.window.in_game)
        self.assertFalse(self.panel)
        self.assertEqual(self.taps, [True, False])

    def test_visible_panel_is_read_without_toggling(self):
        self.panel = True
        self.c.command(desktop.MAP)
        self.advance()
        self.assertTrue(self.c.window.in_game)
        self.assertEqual(self.c.nav.position, self.position)
        self.assertEqual(self.taps, [])

    def test_map_joins_manual_tab_during_fade_in(self):
        self.keys.add(9)
        self.c.check_panel()
        self.keys.clear()
        self.c.command(desktop.MAP)
        self.advance(.08)
        self.panel = True
        self.advance()
        self.assertEqual(self.c.nav.position, self.position)
        self.assertTrue(self.c.window.in_game)
        self.assertEqual(self.taps, [])

    def test_stalled_reader_opens_last_fix_and_rejects_late_result(self):
        c = self.c
        c.nav.locate(Point(-152300, -132900), 'Tab scan')
        before = c.nav.position, c.nav.updated, c.nav.source
        c.reader.submit.side_effect = None
        c.command(desktop.MAP)
        self.advance()
        self.assertTrue(c.window.in_game)
        c.read_result(c.reader.submit.call_args.args[1], self.position, '')
        self.assertEqual((c.nav.position, c.nav.updated, c.nav.source), before)
        self.assertEqual(self.taps, [])
        c.window.notice.assert_called_once()

    def test_no_blind_second_tap_if_game_ignores_tab(self):
        self.position = None
        self.c.command(desktop.MAP)
        self.advance()
        self.assertTrue(self.c.window.in_game)
        self.assertIsNone(self.c.nav.position)
        self.assertEqual(len(self.taps), 1)

    def test_labels_without_numbers_keep_manual_panel_open(self):
        self.panel = True
        self.position = PANEL_ONLY
        self.c.command(desktop.MAP)
        self.advance()
        self.assertTrue(self.c.window.in_game)
        self.assertIsNone(self.c.nav.position)
        self.assertEqual(self.taps, [])

    def test_labels_without_numbers_restore_automatic_panel_without_faking_a_fix(self):
        c = self.c
        c.nav.locate(Point(-152300, -132900), 'Tab scan')
        before = c.nav.position, c.nav.updated, c.nav.source
        self.position = PANEL_ONLY
        c.command(desktop.MAP)
        self.advance()
        self.assertTrue(c.window.in_game)
        self.assertEqual((c.nav.position, c.nav.updated, c.nav.source), before)
        self.assertEqual(self.taps, [True, False])
        c.window.notice.assert_called_once()

    def test_alt_m_waits_for_release_and_stops_on_focus_loss(self):
        self.c.prefs['key'] = 'Alt+M'
        self.keys.add(0x12)
        self.c.command(desktop.MAP)
        self.advance(.2)
        self.assertEqual(self.taps, [])
        self.keys.clear()
        self.advance(.04)
        self.assertEqual(self.taps, [True])
        desktop.active_game.return_value = None
        self.advance()
        self.assertEqual(self.taps, [True])
        self.assertFalse(self.c.window.in_game)
        desktop.activate.assert_not_called()

    def test_second_press_cancels_and_finishes_cleanup(self):
        self.c.command(desktop.MAP)
        self.advance(.12)
        self.c.command(desktop.MAP)
        self.advance()
        self.assertEqual(self.taps, [True, False])
        self.assertFalse(self.c.window.in_game)

    def test_refresh_can_be_disabled_without_turning_off_normal_tab(self):
        c = self.c
        c.prefs['refresh_on_map'] = False
        c.prefs.save()
        self.assertFalse(Preferences(c.prefs.path)['refresh_on_map'])
        c.command(desktop.MAP)
        self.assertTrue(c.window.in_game)
        c.reader.submit.assert_not_called()
        c.dismiss()
        self.panel = True
        self.keys.add(9)
        self.advance(.25)
        self.assertEqual(c.nav.position, self.position)
        self.assertEqual(c.nav.source, 'Tab scan')
        self.assertEqual(self.taps, [])


if __name__ == '__main__':
    unittest.main()
