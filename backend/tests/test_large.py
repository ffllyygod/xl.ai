"""Which rows and columns of a large table are read. Too many cost time, too few would give a wrong answer."""
import unittest

import sqlglot

from xlai.large import columns_of, rows_of
from xlai.tables import Table

HEADERS = ["symbol", "day", "at", "close", "written"]
PRICES = Table("prices", "prices", HEADERS, ["VARCHAR", "DATE", "TIMESTAMP", "DECIMAL(38,2)", "DATE"], [], "db", "", {
    "schema": "public", "table": "prices", "rows": 9, "ranges": {"day": ["2022-01-03", "2026-12-31"]},
    "columns": [["symbol", "text"], ["day", "date"], ["at", "timestamptz"], ["close", "numeric"], ["written", "text"]]})


def rows(text):
    found = rows_of(sqlglot.parse_one(text, read="duckdb"), PRICES)
    return found and found.as_string(None)


class NeededTests(unittest.TestCase):
    def test_only_named_columns_are_read(self):
        for text, columns in (("SELECT p.Symbol FROM prices p WHERE close > 1", ["symbol", "close"]), ("SELECT count(*) FROM prices", ["symbol"]), ("SELECT * FROM prices", HEADERS),
                              ("SELECT p.* FROM prices p", HEADERS), ("SELECT a FROM prices AS p(a, b, c, d, e)", HEADERS), ("SELECT count(*) FROM prices NATURAL JOIN other", HEADERS),
                              ("SELECT count(*) FROM prices JOIN other USING (day)", ["day"])):
            with self.subTest(text):
                self.assertEqual(columns_of(sqlglot.parse_one(text, read="duckdb"), HEADERS), columns)

    def test_days_and_names_that_cannot_matter_are_left_out(self):
        self.assertEqual(rows("SELECT close FROM prices WHERE day = '2026-12-10'"), "(\"day\" >= '2026-12-08' AND \"day\" <= '2026-12-12')")
        self.assertEqual(rows("SELECT close FROM prices WHERE DATE '2026-12-10' < at"), "(\"at\" >= '2026-12-08 00:00:00+00')")
        self.assertEqual(rows("SELECT close FROM prices WHERE day = (SELECT max(day) FROM prices)"), "(\"day\" >= '2026-12-29') OR (\"day\" >= '2026-12-29')")
        last = "(\"day\" >= '2026-12-29') OR (\"day\" >= '2026-12-29')"
        for text in ("WITH latest AS (SELECT max(day) AS d FROM prices) SELECT close FROM prices, latest WHERE day = latest.d",
                     "WITH latest AS (SELECT max(day) AS d FROM prices) SELECT close FROM prices AS p JOIN latest AS l ON p.day = l.d WHERE p.close > 1",
                     "SELECT close FROM prices p JOIN (SELECT max(day) AS d FROM prices) AS l ON l.d = p.day"):
            self.assertEqual(rows(text), last, text)
        self.assertIn("IN ('A', 'it''s')", rows("SELECT close FROM prices WHERE symbol IN ('A', 'it''s')"))
        self.assertEqual(rows("SELECT 1 FROM prices a JOIN prices b USING (symbol) WHERE a.day = '2026-12-10' AND b.day = '2026-11-10'").count(" OR "), 1)

    def test_every_row_is_read_when_in_doubt(self):
        for text in ("SELECT close FROM prices", "SELECT close FROM prices WHERE day = '2026-12-10' OR close > 1", "SELECT close FROM prices WHERE NOT day = '2026-12-10'",
                     "SELECT close FROM prices WHERE day < (SELECT max(day) FROM prices)", "SELECT close FROM prices WHERE day = (SELECT max(day) FROM prices WHERE close > 1)",
                     "SELECT 1 FROM prices a JOIN prices b USING (symbol) WHERE a.day = '2026-12-10'", "SELECT 1 FROM prices a JOIN other b USING (symbol) WHERE day = '2026-12-10'",
                     "SELECT 1 FROM prices ASOF JOIN other ON prices.day >= other.day WHERE prices.day < '2026-02-01'", "SELECT close FROM prices WHERE written = '2026-12-10'",
                     "WITH latest AS (SELECT max(day) AS d FROM prices) SELECT close FROM prices p LEFT JOIN latest l ON p.day = l.d",
                     "WITH latest AS (SELECT max(day) AS d FROM prices WHERE close > 1) SELECT close FROM prices p JOIN latest l ON p.day = l.d",
                     "WITH latest AS (SELECT symbol, max(day) AS d FROM prices GROUP BY symbol) SELECT close FROM prices p JOIN latest l ON p.day = l.d",
                     "WITH latest AS (SELECT max(day) AS d FROM prices) SELECT close FROM prices p JOIN latest l ON p.day < l.d",
                     "WITH prices AS (SELECT 1 AS day) SELECT day FROM prices WHERE day = '2026-12-10'", "SELECT close FROM prices WHERE day = 'soon'",
                     "SELECT lag(close) OVER (ORDER BY day) AS c FROM prices QUALIFY day = '2026-12-10'", "SELECT close FROM prices WHERE lower(symbol) = 'a'"):
            with self.subTest(text):
                self.assertIsNone(rows(text))


if __name__ == "__main__":
    unittest.main()
