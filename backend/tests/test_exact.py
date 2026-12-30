import unittest

from xlai.exact import answer
from xlai.tables import read_table

PRICES = read_table("prices.csv", "Item,Unit Price\nA,0.10\nB,0.20\nC,\n")
STATIONS = read_table("stations.csv", "Item,Temperature\nNorth,18\nEast,22\n")


class ExactTests(unittest.TestCase):
    def test_totals_are_exact_and_name_the_source(self):
        result = answer([PRICES, STATIONS], "Sum of unit_price?")
        self.assertIn("0.30", result["answer"])
        self.assertIn("prices.csv", result["evidence"])
        self.assertIn("1 blank", result["evidence"])
        self.assertIn("0.15", answer([PRICES], "What is the average of Unit Price?")["answer"])
        self.assertIn("22", answer([PRICES, STATIONS], "highest temperature")["answer"])

    def test_an_average_of_amounts_has_cents(self):
        totals = read_table("totals.csv", "Item,Total,Days\nA,10.01,1\nB,10.02,2\nC,10.03,2\nD,10.00,2\n")
        self.assertIn("is 10.02.", answer([totals], "average total")["answer"])  # 10.015 exactly
        self.assertIn("is 1.75.", answer([totals], "average days")["answer"])

    def test_anything_uncertain_is_left_alone(self):
        for question in ("Sum of Unit Price for A", "Average Item", "unique Item", "Sum of profit", "Why?"):
            with self.subTest(question):
                self.assertIsNone(answer([PRICES, STATIONS], question))
