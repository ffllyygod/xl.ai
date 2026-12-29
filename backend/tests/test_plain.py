"""How values from the database are shown."""
import unittest
from datetime import date
from decimal import Decimal

from xlai.tables import _plain


class PlainTests(unittest.TestCase):
    def test_numbers_are_shown_without_noise(self):
        for value, shown in ((2811.4150000000004, 2811.415), (0.1 + 0.2, 0.3), (1e-9, 1e-9), (123456789.12, 123456789.12), (7, 7), (True, True),
                             (Decimal("12.5000000"), "12.50"), (Decimal("0.1234500"), "0.12345"), (Decimal("-3"), "-3"),
                             (date(2026, 3, 1), "2026-03-01"), (None, None)):
            with self.subTest(value):
                self.assertEqual(_plain(value), shown)


if __name__ == "__main__":
    unittest.main()
