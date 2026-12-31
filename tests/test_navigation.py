import tempfile
import unittest
from pathlib import Path

from PySide6.QtCore import QRectF, QPointF

from chart import View
from navigation import Atlas, Navigation, Point, Preferences, parse_location, course
from reader import parse_scan


class Gateway(unittest.TestCase):
    def test_location_formats(self):
        for raw in ('-123,456.789, 245,678.100, 23,702.1', '-123456.789,245678.100,23702.1',
                    '(Lat: -123,456.789 Long: 245,678.100 Alt: 23,702.1)',
                    'Asset Location: (X=-123456.789,Y=245678.1,Z=23702.1)',
                    '-123.456,789, 245.678,100, 23.702,1'):
            with self.subTest(raw=raw):
                self.assertEqual(parse_location(raw), Point(-123456.789, 245678.1))

    def test_scan(self):
        self.assertEqual(parse_scan(['LAT: − 73,308.09 Ait: 17,888.9', 'LONG: -284,001.57']),
                         Point(-73308.09, -284001.57))
        self.assertEqual(parse_scan(['ASSET LOCATION', '-12,345.5, 345.8, 129.1']), Point(-12345.5, 345.8))
        self.assertEqual(parse_scan(['Lat: 108,662.7 Long: -48,881.6 Alt: 2,376.2']), Point(108662.7, -48881.6))

    def test_reject_noise(self):
        for example in ('not a location', 'Time 12:37', '00:22:17', 'lat -893,111.2 long 0.1',
                        'LAT: 130,000.4 ALT: 12,000.5', '5, 6', '0, 899123.4, 0', 'hello 1 2 3', '2.0.4.12'):
            self.assertIsNone(parse_location(example), example)
        self.assertIsNone(parse_scan(['123 456 789']))

    def test_projection_and_distance(self):
        atlas = Atlas()
        view = View(QRectF(0, 0, 1112, 1116), atlas.centre, .001)
        self.assertEqual(view.xy(atlas.nw), QPointF(0, 0))
        self.assertEqual(view.xy(atlas.se), QPointF(1112, 1116))
        # Check a real feature against an independent pixel location in the survey.
        dome = atlas.search('Central Dome', atlas.centre)[0].pos
        self.assertEqual(view.xy(dome), QPointF(459, 717))
        self.assertEqual(view.world(QPointF(459, 717)), dome)
        self.assertEqual(course(dome, Point(dome.lat - 10000, dome.lon)), '100 m   ·   N  000°')
        self.assertEqual(course(dome, Point(dome.lat, dome.lon + 20000)), '200 m   ·   E  090°')

    def test_saved_target_but_no_location_leak(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'prefs.json'
            n = Navigation(Preferences(path))
            n.locate(Point(130000, 30000), 'Test')
            n.locate(Point(130000, 30010), 'Test')
            self.assertEqual(len(n.trail), 1)
            n.locate(Point(135000, 33010), 'Test')
            self.assertEqual(len(n.trail), 2)
            n.locate(Point(-350000, -40000), 'Test')
            self.assertEqual(len(n.trail), 1)
            n.pin(Point(60000, 15000), 'Camp')
            restored = Navigation(Preferences(path))
            self.assertIsNone(restored.position)
            self.assertFalse(restored.trail)
            self.assertEqual(restored.target, Point(60000, 15000))
            restored.pin()
            self.assertIsNone(Navigation(Preferences(path)).target)


if __name__ == '__main__':
    unittest.main()
