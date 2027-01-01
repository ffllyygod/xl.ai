"""Which rows and columns of a large table are read. Too many cost time, too few would give a wrong answer."""
import unittest

import sqlglot

from xlai.apart import Turns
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
                              ("SELECT count(*) FROM prices JOIN other USING (day)", ["day"]),
                              ("WITH r AS (SELECT symbol, close FROM prices) SELECT * FROM r WHERE close > 1", ["symbol", "close"]), ("SELECT * FROM (SELECT day FROM prices) AS x", ["day"]),
                              ("SELECT o.*, p.close FROM prices p JOIN other o USING (day)", ["day", "close"]), ("SELECT * FROM other JOIN prices USING (day)", HEADERS),
                              ("WITH r AS (SELECT * FROM prices) SELECT close FROM r", HEADERS), ("SELECT * FROM (prices JOIN other USING (day))", HEADERS),
                              ("SELECT p FROM prices p", HEADERS), ("SELECT * FROM (SUMMARIZE prices)", HEADERS), ("SELECT count(DISTINCT *) FROM prices", HEADERS),
                              ("SELECT day, A FROM prices PIVOT(sum(close) FOR symbol IN ('A', 'B'))", HEADERS)):
            with self.subTest(text):
                self.assertEqual(columns_of(sqlglot.parse_one(text, read="duckdb"), PRICES), columns)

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

    def test_a_name_asked_for_outside_is_used_inside(self):
        before = "lag(close) OVER (PARTITION BY p.symbol ORDER BY day)"
        for text in (f"SELECT max(close) FROM (SELECT p.symbol, close, {before} AS b FROM prices AS p) WHERE symbol = 'A' AND close > 1",
                     f"SELECT x.close FROM (SELECT p.symbol, close, {before} AS b FROM prices AS p WHERE close > 0) AS x WHERE x.symbol IN ('A')",
                     f"WITH d AS (SELECT p.symbol AS name, close, {before} AS b FROM prices AS p) SELECT * FROM d WHERE name = 'A'"):
            self.assertRegex(rows(text) or "", r"(?s)^\(btrim\(.*\) IN \('A'\)\)$", text)
        for text in ("SELECT * FROM (SELECT symbol, lag(close) OVER (ORDER BY day) AS b FROM prices) WHERE symbol = 'A'", "SELECT * FROM (SELECT symbol, rank() OVER (PARTITION BY day ORDER BY close) AS r FROM prices) WHERE symbol = 'A'",
                     f"SELECT * FROM (SELECT p.symbol, {before} AS b, count(*) OVER () AS n FROM prices AS p) WHERE symbol = 'A'", "SELECT * FROM (SELECT symbol, close FROM prices ORDER BY close LIMIT 5) WHERE symbol = 'A'",
                     "SELECT * FROM (SELECT symbol, close FROM prices) WHERE symbol = 'A' OR close > 1", "SELECT * FROM (SELECT upper(symbol) AS symbol FROM prices) WHERE symbol = 'A'",
                     "SELECT * FROM (SELECT symbol, close FROM prices) AS x(close, symbol) WHERE symbol = 'A'", "SELECT * FROM (SELECT symbol, close FROM prices) AS x LEFT JOIN other AS o ON true WHERE x.symbol = 'A'",
                     "WITH d AS (SELECT symbol, close FROM prices) SELECT * FROM d WHERE symbol = 'A' AND close > (SELECT avg(close) FROM d)", "SELECT * FROM (SELECT symbol, close FROM prices QUALIFY row_number() OVER (ORDER BY close) < 5) WHERE symbol = 'A'",
                     "SELECT * FROM (SELECT symbol, count(*) AS n FROM prices GROUP BY ALL) WHERE symbol = 'A'", "SELECT * FROM (SELECT symbol, lag(close) OVER w AS b FROM prices WINDOW w AS (ORDER BY day)) WHERE symbol = 'A'",
                     "SELECT * FROM (SELECT symbol, close / (SELECT max(close) FROM prices) AS part FROM prices) WHERE symbol = 'A'", "SELECT * FROM (SELECT symbol FROM prices) WHERE day = '2026-12-10'"):
            self.assertIsNone(rows(text), text)

    def test_every_row_is_read_when_in_doubt(self):
        for text in ("SELECT close FROM prices", "SELECT close FROM prices WHERE day = '2026-12-10' OR close > 1", "SELECT close FROM prices WHERE NOT day = '2026-12-10'",
                     "SELECT close FROM prices WHERE day < (SELECT max(day) FROM prices)", "SELECT close FROM prices WHERE day = (SELECT max(day) FROM prices WHERE close > 1)",
                     "SELECT 1 FROM prices a JOIN prices b USING (symbol) WHERE a.day = '2026-12-10'", "SELECT 1 FROM prices a JOIN other b USING (symbol) WHERE day = '2026-12-10'",
                     "SELECT 1 FROM prices ASOF JOIN other ON prices.day >= other.day WHERE prices.day < '2026-02-01'", "SELECT close FROM prices WHERE written = '2026-12-10'",
                     "WITH latest AS (SELECT max(day) AS d FROM prices) SELECT close FROM prices p LEFT JOIN latest l ON p.day = l.d",
                     "WITH latest AS (SELECT max(day) AS d FROM prices WHERE close > 1) SELECT close FROM prices p JOIN latest l ON p.day = l.d",
                     "WITH latest AS (SELECT symbol, max(day) AS d FROM prices GROUP BY symbol) SELECT close FROM prices p JOIN latest l ON p.day = l.d",
                     "WITH latest AS (SELECT max(day) AS d FROM prices) SELECT close FROM prices p JOIN latest l ON p.day < l.d",
                     "WITH up AS (SELECT max(day) AS d FROM (SELECT day FROM prices WHERE close > 1) AS x) SELECT close FROM prices p JOIN up ON p.day = up.d",
                     "SELECT close FROM prices WHERE day = (SELECT max(day) FROM (SELECT day FROM prices WHERE close > 1) AS x)",
                     "WITH l AS (SELECT max(day) AS d FROM prices), x AS (WITH l AS (SELECT min(day) AS d FROM prices WHERE close > 1) SELECT d FROM l) SELECT close FROM prices p JOIN l ON p.day = l.d",
                     "SELECT close FROM prices WHERE day >= '12026-12-01'", "SELECT A FROM prices PIVOT(sum(close) FOR symbol IN ('A', 'B')) WHERE day = '2026-12-10'",
                     "WITH prices AS (SELECT 1 AS day) SELECT day FROM prices WHERE day = '2026-12-10'", "SELECT close FROM prices WHERE day = 'soon'",
                     "SELECT lag(close) OVER (ORDER BY day) AS c FROM prices QUALIFY day = '2026-12-10'", "SELECT close FROM prices WHERE lower(symbol) = 'a'"):
            with self.subTest(text):
                self.assertIsNone(rows(text))


class TurnTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_workspace_cannot_keep_the_others_waiting(self):
        turns, busy = Turns(3, each=2), LookupError("busy")
        async with turns.one("a", 1, busy), turns.one("a", 1, busy):
            with self.assertRaises(LookupError):
                async with turns.one("a", 0.01, busy):
                    pass
            async with turns.one("b", 0.01, busy):
                with self.assertRaises(LookupError):
                    async with turns.one("c", 0.01, busy):
                        pass
        self.assertEqual((turns.own, turns.all._value), ({}, 3))


if __name__ == "__main__":
    unittest.main()
