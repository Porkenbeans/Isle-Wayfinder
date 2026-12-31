import unittest

from navigation import Point, parse_location
from reader import parse_scan


class Locations(unittest.TestCase):
    def test_english_triples(self):
        for text in ('88,879.526, 288,696.110, 21,112.882',
                     '88,879.526,288,696.110,0', '88879.526,288696.110,0'):
            with self.subTest(text=text):
                self.assertEqual(parse_location(text), Point(88879.526, 288696.110))

    def test_grouping_commas_cannot_supply_missing_fields(self):
        for text in ('88,879.526, 288,696.110', '88,879.526 288,696.110'):
            with self.subTest(text=text):
                self.assertIsNone(parse_location(text))
                self.assertEqual(parse_location(text, manual=True), Point(88879.526, 288696.110))
                self.assertIsNone(parse_scan(['LAT LONG ALT', text]))
        self.assertIsNone(parse_location('88,879.526', manual=True))
        self.assertIsNone(parse_location('12,345,678'))

    def test_scan_preserves_a_real_separator_before_three_digits(self):
        self.assertEqual(parse_scan(['12, 345.678, 90,123.45']), Point(12, 345.678))

    def test_labeled_and_wrapped_values(self):
        self.assertEqual(parse_location('LONG: 288,696.110, LAT: -88,879.526, ALT: 21,112.882'),
                         Point(-88879.526, 288696.110))
        self.assertEqual(parse_scan(['LAT: − 88 , 879 . 526', 'L0NG: 288 , 696 . 110 A1T: 21 , 112']),
                         Point(-88879.526, 288696.110))
        self.assertEqual(parse_scan(['ASSET LOCATION:', 'LAT : L0NG : A1T :', '− 88 , 879 . 526',
                                     '288 , 696 . 110', '21 , 112 . 882']),
                         Point(-88879.526, 288696.110))

    def test_scan_does_not_discard_conflicting_labels(self):
        row = 'LAT: 88,879.526 LONG: 288,696.110'
        self.assertIsNone(parse_scan([row, 'LONG: 21,112.882']))
        self.assertEqual(parse_scan(['Health 100%', row]), Point(88879.526, 288696.110))
        self.assertIsNone(parse_scan(['88,879.526, 288,696.110, 21,112.882',
                                      '12,345.678, 90,123.456, 7,654.321']))


if __name__ == '__main__':
    unittest.main()
