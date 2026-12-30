"""Averages of amounts have the decimals of the amounts."""
import unittest

from xlai.guard import check
from xlai.rounding import average_places, round_averages
from xlai.tables import Engine, plain_rows, read_table

INVOICES = read_table("invoices.csv", "supplier,total_eur,rate,days,weight\nA,10.01,0.05,1,1.001\nA,10.02,0.10,2,2.002\nB,20.00,0.11,2,3.004\n")


def shown(sql):
    with Engine([INVOICES]) as engine:
        sql = check(sql, engine.names)
        result = engine.run(sql)
        return plain_rows(round_averages(result.rows, average_places(sql, len(result.columns), engine.decimals)))


class Averages(unittest.TestCase):
    def test_an_average_of_amounts_has_cents(self):
        for sql in ("SELECT AVG(total_eur) FROM invoices WHERE supplier = 'A'",
                    "SELECT AVG(TOTAL_EUR) AS a FROM invoices WHERE supplier = 'A'",
                    "SELECT AVG(total_eur) FILTER (WHERE supplier = 'A') AS a FROM invoices",
                    "SELECT DISTINCT AVG(total_eur) OVER () AS a FROM invoices WHERE supplier = 'A'",
                    "WITH x AS (SELECT AVG(i.total_eur) AS a FROM invoices i WHERE supplier = 'A') SELECT a AS b FROM x",
                    "WITH x AS (SELECT total_eur FROM invoices WHERE supplier = 'A') SELECT AVG(total_eur) AS total_eur_average FROM x"):
            with self.subTest(sql):
                self.assertEqual(shown(sql), [["10.02"]])  # 10.015 exactly

    def test_only_the_average_changes(self):
        self.assertEqual(shown("SELECT supplier, AVG(total_eur) AS a, SUM(total_eur) AS s, COUNT(*) AS n FROM invoices GROUP BY 1 ORDER BY 1"),
                         [["A", "10.02", "20.03", 2], ["B", "20.00", "20.00", 1]])

    def test_more_decimals_in_the_file_stay(self):
        self.assertEqual(shown("SELECT AVG(weight) AS a FROM invoices"), [["2.002"]])

    def test_everything_else_stays_exact(self):
        for sql, value in (("SELECT AVG(rate) AS a FROM invoices", 0.0866666666667),
                           ("SELECT AVG(days) AS a FROM invoices", 1.66666666667),
                           ("SELECT AVG(total_eur) / 3 AS a FROM invoices WHERE supplier = 'A'", 3.33833333333),
                           ("SELECT ROUND(AVG(total_eur), 3) AS a FROM invoices WHERE supplier = 'A'", 10.015),
                           ("WITH x AS (SELECT days / 3.0 + 1 AS total_eur FROM invoices) SELECT AVG(total_eur) AS a FROM x", 1.55555555556),
                           ("SELECT AVG(total_eur) AS a FROM invoices WHERE supplier = 'C'", None)):
            with self.subTest(sql):
                self.assertEqual(shown(sql), [[value]])

    def test_a_name_with_two_meanings_stays_exact(self):
        self.assertEqual(shown("WITH x AS (SELECT AVG(total_eur) AS a FROM invoices WHERE supplier = 'A'), "
                               "y AS (SELECT AVG(days) AS a FROM invoices) SELECT x.a FROM x, y"), [[10.015]])

    def test_half_a_cent_goes_up_whatever_the_float(self):
        for value, text in ((2811.4150000000004, "2811.42"), (2811.4149999999995, "2811.42"), (-2.345, "-2.35"),
                            (2811.4149, "2811.41"), (12345678901.234, "12345678901.23"), (float("nan"), "nan"), (float("inf"), "inf")):
            with self.subTest(value):
                self.assertEqual(plain_rows(round_averages([[value]], {0: 2})), [[text]])


if __name__ == "__main__":
    unittest.main()
