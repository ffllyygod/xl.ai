import random
import unittest
from datetime import date, timedelta

from xlai import market
from xlai.guard import check
from xlai.tables import Engine, Table, read_table
from xlai.verify import crossed

NSE = ["SYMBOL", "SERIES", "DATE1", "PREV_CLOSE", "OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE", "LAST_PRICE", "CLOSE_PRICE", "AVG_PRICE", "TTL_TRD_QNTY", "TURNOVER_LACS", "NO_OF_TRADES", "DELIV_QTY", "DELIV_PER"]
UDIFF = ["TradDt", "BizDt", "Sgmt", "TckrSymb", "SctySrs", "OpnPric", "HghPric", "LwPric", "ClsPric", "LastPric", "PrvsClsgPric", "TtlTradgVol", "TtlTrfVal"]
SIMPLE = ["symbol", "series", "day", "high", "low", "close", "prev_close", "volume", "turnover_lacs", "deliv_per"]
KINDS = ["VARCHAR", "VARCHAR", "DATE", *["DECIMAL(38,2)"] * 4, "BIGINT", "DECIMAL(38,2)", "DECIMAL(38,2)"]
START = date(2022, 12, 1)


def typed(headers):
    return ["DATE" if h in ("DATE1", "TradDt", "BizDt") else "VARCHAR" if h in ("SYMBOL", "SERIES", "Sgmt", "TckrSymb", "SctySrs") else "DECIMAL(38,2)" for h in headers]


def walk(symbol, days, series="EQ", start=100.0):
    """Invented prices on working days. The same symbol always gets the same ones."""
    chance, close, rows, day = random.Random(symbol), start, [], START
    while len(rows) < days:
        if day.weekday() < 5:
            before, close = close, round(close * (1 + chance.gauss(0, 0.02)), 2)
            volume = chance.randint(1000, 9000)
            rows.append([symbol, series, day.isoformat(), f"{max(before, close) + 1:.2f}", f"{min(before, close) - 1:.2f}", f"{close:.2f}", f"{before:.2f}",
                         str(volume), f"{close * volume / 100000:.2f}", f"{chance.uniform(20, 80):.2f}"])
        day += timedelta(days=1)
    return rows


def table(rows, headers=SIMPLE, kinds=KINDS, name="prices"):
    return Table(name, f"{name}.csv", headers, kinds, rows)


def measures(rows, where="", **more):
    with Engine([table(rows, **more)]) as engine:
        found = engine.show(f"SELECT * FROM stock_signals {where} ORDER BY symbol")
    return [dict(zip(found["columns"], row)) for row in found["rows"]]


class RecognisedTests(unittest.TestCase):
    def test_files_of_the_exchange_are_recognised(self):
        for headers in (NSE, UDIFF, SIMPLE):
            with self.subTest(headers):
                self.assertTrue(market.has_prices(headers, typed(headers) if headers is not SIMPLE else KINDS))
        self.assertFalse(market.has_prices(["supplier", "day", "total"], ["VARCHAR", "DATE", "DECIMAL(38,2)"]))
        self.assertFalse(market.has_prices(SIMPLE, ["VARCHAR"] * 2 + ["DATE"] + ["VARCHAR"] * 7))

    def test_other_tables_get_no_measures_and_no_rules(self):
        with Engine([Table("orders", "orders.csv", ["id", "total"], ["BIGINT", "DECIMAL(38,2)"], [["1", "2.50"]])]) as engine:
            self.assertEqual((engine.signals, engine.names, len(engine.schema), market.plan_rules(engine.signals)), (None, {"orders"}, 1, ""))

    def test_a_table_of_that_name_is_left_alone(self):
        own = Table("stock_signals", "stock_signals.csv", ["a"], ["BIGINT"], [["7"]])
        with Engine([own, table(walk("TCS", 30))]) as engine:
            self.assertEqual(engine.show("SELECT a FROM stock_signals")["rows"], [[7]])
            self.assertEqual(engine.signals.name, "stock_signals_2")
            self.assertIn('"stock_signals_2" has one row', market.plan_rules(engine.signals))
            self.assertEqual(engine.show("SELECT symbol FROM stock_signals_2")["rows"], [["TCS"]])


class MeasureTests(unittest.TestCase):
    def test_measures_equal_a_calculation_by_hand(self):
        rows = walk("TCS", 995)
        found = measures(rows)[0]
        days = [date.fromisoformat(r[2]) for r in rows]
        high, low, close, volume = ([float(r[i]) for r in rows] for i in (3, 4, 5, 7))
        moves = [b - a for a, b in zip(close, close[1:])][-14:]
        rise, fall = sum(m for m in moves if m > 0), -sum(m for m in moves if m < 0)

        def average(size, end=0):
            part = close[len(close) - end - size:len(close) - end]
            return sum(part) / size

        def streak(holds):
            return next(i for i in range(len(close)) if not holds(i))

        def back(years=0, months=0):
            last = days[-1]
            month = last.month - 1 - months - 12 * years
            at = date(last.year + month // 12, month % 12 + 1, min(last.day, 28))
            return next(c for d, c in reversed([*zip(days, close)]) if d <= at)
        self.assertLessEqual(days[-1].day, 28)
        year = [i for i, d in enumerate(days) if d > days[-1] - timedelta(days=365)]
        expected = {
            "close": close[-1], "change_pct": (close[-1] / close[-2] - 1) * 100, "high_20": max(high[-21:-1]), "low_20": min(low[-21:-1]),
            "volume_ratio": volume[-1] / (sum(volume[-21:-1]) / 20), "rsi_14": 100 - 100 / (1 + rise / fall), "avg_20": average(20), "avg_50": average(50), "avg_200": average(200),
            "high_52w": max(high[i] for i in year), "low_52w": min(low[i] for i in year), "below_high_52w_pct": (1 - close[-1] / max(high[i] for i in year)) * 100,
            "change_5d_pct": (close[-1] / close[-6] - 1) * 100, "change_1m_pct": (close[-1] / back(months=1) - 1) * 100, "change_3m_pct": (close[-1] / back(months=3) - 1) * 100,
            "change_6m_pct": (close[-1] / back(months=6) - 1) * 100, "change_1y_pct": (close[-1] / back(1) - 1) * 100, "growth_3y_pct": ((close[-1] / back(3)) ** (1 / 3) - 1) * 100,
            "turnover_crore": close[-1] * volume[-1] / 1e7, "change_since_first_day_pct": (close[-1] / close[0] - 1) * 100,
        }
        for name, value in expected.items():
            with self.subTest(name):
                self.assertAlmostEqual(float(found[name]), value, delta=0.0051)
        self.assertEqual(found["days_rising"], streak(lambda i: close[-1 - i] > close[-2 - i]))
        self.assertEqual(found["days_falling"], streak(lambda i: close[-1 - i] < close[-2 - i]))
        self.assertEqual(found["days_above_avg_50"], streak(lambda i: close[-1 - i] > average(50, i)))
        self.assertEqual(streak(lambda i: average(50, i) > average(200, i)), 115)
        self.assertEqual(found["days_avg_50_above_200"], sum(1 for d in days if d > days[-1] - timedelta(days=400)) - 199)  # As far back as is known.
        self.assertEqual((found["moved"], found["first_day"], found["possible_split"]), ("rose" if close[-1] > close[-2] else "fell", "2022-12-01", None))

    def test_a_short_history_has_no_long_measures(self):
        with Engine([table(walk("TCS", 30))]) as engine:
            names = {name for name, *_ in engine.signals.columns}
            self.assertTrue({"rsi_14", "high_20", "avg_20", "change_1m_pct"} <= names)
            self.assertFalse({"avg_50", "high_52w", "change_1y_pct", "growth_3y_pct"} & names)
            described = engine.schema[-1]
            self.assertEqual(described["table"], "stock_signals")
            self.assertIn("avg_200", described["not_possible_yet"])

    def test_a_new_share_has_blanks_instead_of_wrong_averages(self):
        old, new = walk("OLD", 300), walk("NEW", 300)[-10:]
        found = {row["symbol"]: row for row in measures([*old, *new])}
        self.assertEqual([found["NEW"][name] for name in ("avg_20", "avg_50", "avg_200", "high_20", "rsi_14", "change_1m_pct", "change_since_first_day_pct", "days_above_avg_50", "days_avg_50_above_200")], [None] * 9)
        self.assertIsNotNone(found["NEW"]["change_5d_pct"])
        self.assertNotIn(None, [found["OLD"][name] for name in ("avg_20", "avg_50", "avg_200", "high_20", "rsi_14")])

    def test_only_shares_of_the_newest_day_and_no_bonds(self):
        found = measures([*walk("TCS", 40), *walk("GONE", 39), *walk("BOND", 40, "GS"), *walk("SMALL", 40, "BE")])
        self.assertEqual([row["symbol"] for row in found], ["SMALL", "TCS"])
        self.assertEqual([row["symbol"] for row in measures([*walk("500325", 40, "A"), *walk("500209", 40, "B")])], ["500209", "500325"])  # BSE has other groups.

    def test_funds_are_not_stocks(self):
        rows = [r for s in ("TCS", "LIQGRWBEES", "LIQUIDSHRI", "BIRLALIQID", "TECH", "NEWFUNDETF", "GROWW", "GOLDIAM", "BETA") for r in walk(s, 30)]
        self.assertEqual([r["symbol"] for r in measures(rows)], ["BETA", "GOLDIAM", "GROWW", "TCS"])
        coded = [[*r, {"TCS": "INE467B01029", "STRANGE": "INF209KC1AB7"}.get(r[0])] for s in ("TCS", "STRANGE", "INFY") for r in walk(s, 30)]
        self.assertEqual([r["symbol"] for r in measures(coded, headers=[*SIMPLE, "ISIN"], kinds=[*KINDS, "VARCHAR"])], ["INFY", "TCS"])

    def test_a_52_week_high_needs_a_year(self):
        rows = [r for s in ("TCS", "INFY", "SBIN") for r in walk(s, 270)]
        days = sorted({r[2] for r in rows})
        found = {r["symbol"]: r for r in measures([r for r in rows if r[0] != "SBIN" or r[2] >= days[-30]])}
        self.assertIsNotNone(found["TCS"]["high_52w"])
        self.assertEqual([found["SBIN"][c] for c in ("high_52w", "low_52w", "below_high_52w_pct")], [None] * 3)
        broken = [r for r in rows if r[2] >= days[-30] or r[2] == days[0]]  # A month of prices and one day from long ago.
        self.assertNotIn("high_52w", measures(broken)[0])

    def test_a_very_small_change_still_counts_as_one(self):
        rows = [["BIG", "EQ", d, "50002", "49990", c, p, "10", "5.00", "1"] for d, c, p in (("2026-01-01", "50000.00", "50000.00"), ("2026-01-02", "50000.05", "50000.00"))]
        self.assertEqual([(r["change_pct"], r["moved"]) for r in measures(rows)], [("0.00", "rose")])

    def test_turnover_is_understood_in_rupees_lakh_and_crore(self):
        for factor in (1, 1e5, 1e7):
            rows = [[*r[:8], f"{float(r[5]) * 1_000_000 / factor:.4f}", r[9]] for r in walk("TCS", 5)]
            rows = [[*r[:7], "1000000", *r[8:]] for r in rows]
            kinds = [*KINDS[:8], "DECIMAL(38,4)", KINDS[9]]
            self.assertAlmostEqual(float(measures(rows, kinds=kinds)[0]["turnover_crore"]), float(rows[-1][5]) / 10, delta=0.01)

    def test_a_split_is_pointed_out(self):
        rows = walk("TCS", 40)
        rows = [*rows[:30], *([*r[:3], *(f"{float(v) / 2:.2f}" for v in r[3:7]), *r[7:]] for r in rows[30:])]
        found = measures(rows)[0]
        self.assertEqual(found["possible_split"], rows[30][2])
        self.assertIn("split", market.answer_rules({"columns": ["symbol", "possible_split"], "rows": [["TCS", rows[30][2]]]}))
        self.assertNotIn("split or bonus", market.answer_rules({"columns": ["symbol", "possible_split"], "rows": [["TCS", None]]}))


    def test_adjusted_prices_are_used_where_the_table_has_them(self):
        clean = [*walk("TCS", 300), *walk("INFY", 300)]
        days = sorted({r[2] for r in clean})
        for split in (days[200], days[-1]):  # Once long ago, and once on the newest day, when the previous close of the exchange is not adjusted.
            rows = [[*r[:3], *(f"{float(v) * 2:.2f}" for v in r[3:6]), f"{float(r[6]) * 2:.2f}", str(int(r[7]) / 2), *r[8:], r[5]] if r[0] == "TCS" and r[2] < split
                    else [*r[:6], f"{float(r[6]) * (2 if r[0] == 'TCS' and r[2] == split else 1):.2f}", *r[7:], r[5]] for r in clean]
            for name in ("adj_close", "ADJ CLOSE", "close_adjusted"):
                with self.subTest(split=split, name=name):
                    self.assertEqual(measures(rows, headers=[*SIMPLE, name], kinds=[*KINDS[:7], "DOUBLE", *KINDS[8:], "DECIMAL(38,2)"]), measures(clean, kinds=[*KINDS[:7], "DOUBLE", *KINDS[8:]]))
            factors = [[*r[:-1], "0.5" if r[0] == "TCS" and r[2] < split else "1"] for r in rows]
            self.assertEqual(measures(factors, headers=[*SIMPLE, "adj_factor"], kinds=[*KINDS[:7], "DOUBLE", *KINDS[8:], "DECIMAL(38,10)"]), measures(clean, kinds=[*KINDS[:7], "DOUBLE", *KINDS[8:]]))
        self.assertIsNotNone(measures([r[:10] for r in rows])[1]["possible_split"])
        self.assertEqual(market.places(["prev_close_adj", "prev_adj_factor", "adj_factor", "adjustment", "close"]), {"factor": 2, "close": 4})


    def test_a_split_is_named_also_when_percentages_arrive_as_text(self):
        self.assertIn("split or bonus", market.answer_rules({"columns": ["symbol", "change_1y_pct"], "rows": [["TCS", "-79.70"]]}))
        self.assertNotIn("split or bonus", market.answer_rules({"columns": ["symbol", "change_1y_pct"], "rows": [["TCS", "-12.00"], ["INFY", None]]}))

    def test_a_price_that_stands_still_has_no_strength(self):
        rows = [[*r[:3], "100.00", "100.00", "100.00", "100.00", *r[7:]] for r in walk("TCS", 30)]
        self.assertIsNone(measures(rows)[0]["rsi_14"])

    def test_a_later_row_without_a_price_changes_nothing(self):
        rows = [*walk("TCS", 30), *walk("INFY", 30)]
        later = (START + timedelta(days=90)).isoformat()
        for extra in (["TCS", "EQ", later, *[""] * 7], ["TCS", "GS", later, *walk("TCS", 1)[0][3:]]):
            self.assertEqual(measures([*rows, extra]), measures(rows))

    def test_decimals_of_the_prices_are_kept_next_to_the_measures(self):
        rows = [[*r[:5], "98.8025", *r[6:]] for r in walk("TCS", 30)]
        with Engine([table(rows, kinds=[*KINDS[:3], *["DECIMAL(38,4)"] * 4, *KINDS[7:]])]) as engine:
            self.assertIn(["98.8025"], engine.show("SELECT close FROM prices UNION ALL SELECT close FROM stock_signals")["rows"])


class ChosenTests(unittest.TestCase):
    """Which table the measures are about, and which day."""

    def signals(self, *tables):
        with Engine(tables) as engine:
            return engine.signals

    def test_the_trading_day_is_not_just_any_date(self):
        rows = [["2026-01-01", *r] for r in walk("TCS", 30)]
        self.assertEqual(measures(rows, headers=["created_at", *SIMPLE], kinds=["DATE", *KINDS])[0]["day"], rows[-1][3])

    def test_hourly_prices_and_contracts_are_not_daily_prices(self):
        days = walk("TCS", 30)
        hourly = [[*r[:2], f"{r[2]} {hour}:15:00", *r[3:5], f"{float(r[5]) + i:.2f}", *r[6:]] for r in days for i, hour in enumerate(("09", "10", "11"))]
        kinds = [*KINDS[:2], "TIMESTAMP", *KINDS[3:]]
        self.assertIsNone(self.signals(table(hourly, kinds=kinds)))
        scattered = [[f"S{i}", *r[1:]] for i, r in enumerate(hourly)]  # A sample of a large table: no share is there twice.
        self.assertIsNone(self.signals(table(scattered, kinds=kinds)))
        for end, found in (("10:00:00", False), ("04:00:00", True)):
            sampled = [[*r[:2], f"{r[2]} 04:00:00", *r[3:]] for r in days]
            large = Table("candles", "db", SIMPLE, kinds, sampled, remote={"rows": 111_020, "ranges": {"day": [f"{days[0][2]} 04:00:00", f"{days[-1][2]} {end}"]}})
            self.assertEqual(self.signals(large) is not None, found)
        midnight = [[*r[:2], f"{r[2]} 18:30:00", *r[3:]] for r in [*days, *walk("INFY", 30)]]
        self.assertIsNotNone(self.signals(table(midnight, kinds=kinds)))
        self.assertIsNotNone(self.signals(table([*days, *days])))  # Loaded twice by accident.
        for expiry, found in (("2023-01-26", False), ("", True)):  # Files of the exchange have the column for shares too, without a value.
            self.assertEqual(self.signals(table([[*r, expiry] for r in days], headers=[*SIMPLE, "XpryDt"], kinds=[*KINDS, "DATE"])) is not None, found)

    def test_the_newest_prices_win(self):
        old = [r for s in ("TCS", "INFY", "SBIN") for r in walk(s, 200)]
        new = [r for s in ("TCS", "INFY", "SBIN") for r in walk(s, 260)[200:]]
        few = walk("TCS", 300)[260:]
        self.assertEqual(self.signals(table(old, name="old"), table(new, name="new")).source.name, "new")
        self.assertEqual(self.signals(table([[f"{s}{r[0]}", *r[1:]] for s in "abcd" for r in new], name="all"), table(few, name="mine")).source.name, "all")

    def test_a_few_newer_days_do_not_replace_the_history(self):
        rows = [r for s in ("TCS", "INFY", "SBIN") for r in walk(s, 263)]
        days = sorted({r[2] for r in rows})
        for cut in (1, 3):
            with self.subTest(cut):
                found = self.signals(table([r for r in rows if r[2] < days[-cut]], name="past"), table([r for r in rows if r[2] >= days[-cut]], name="fresh"))
                self.assertEqual(found.source.name, "past")
                self.assertIn(f"newest day there is {days[-cut - 1]}", found.described()["note"])
                self.assertIn("fresh", found.described()["note"])

    def test_a_table_without_a_known_range_is_not_taken_for_an_empty_one(self):
        unknown = Table("all_prices", "db", SIMPLE, KINDS, walk("TCS", 30), remote={"rows": 3_000_000, "ranges": {}})
        self.assertEqual(self.signals(unknown, table(walk("TCS", 40), name="mine")).source.name, "all_prices")
        few = Table("few", "db", SIMPLE, KINDS, walk("TCS", 30), remote={"rows": 30, "ranges": {}})
        self.assertEqual(self.signals(few, table([r for s in ("TCS", "INFY") for r in walk(s, 40)], name="mine")).source.name, "mine")

    def test_the_trading_day_has_many_names(self):
        for name in ("as_of_date", "trade_dt", "session_date", "dt", "price_day", "trade_day", "trade_date"):
            for other in ("created_at", "timestamp"):
                self.assertEqual(market.day_column([other, name], ["TIMESTAMP", "DATE"]), name)
        self.assertEqual(market.day_column(["created_at", "on_day"], ["DATE", "DATE"]), "on_day")
        self.assertEqual(market.day_column(["TIMESTAMP"], ["DATE"]), "TIMESTAMP")

    def test_a_large_table_is_not_chosen_again_without_its_rows(self):
        hourly = Table("hourly", "db", SIMPLE, KINDS, [], remote={"rows": 111_020, "ranges": {"day": ["2022-12-01", "2023-06-01"]}})
        with Engine([table(walk("TCS", 30)), hourly], measures="prices") as engine:
            self.assertEqual(engine.signals.source.name, "prices")

    def test_names_of_tables_and_steps_do_not_collide(self):
        for name in ("bounds", "typed", "ranked", "measured", "xlai_bounds"):
            with self.subTest(name), self.assertNoLogs("xlai") if name != "xlai_bounds" else self.assertLogs("xlai"), Engine([table(walk("TCS", 30), name=name)]) as engine:
                self.assertEqual(engine.show(f"SELECT count(*) AS n FROM {name}")["rows"], [[30]])
                self.assertEqual(engine.signals is None, name == "xlai_bounds")

    def test_the_file_of_the_exchange_is_read_as_it_is(self):
        text = "SYMBOL, SERIES, DATE1, PREV_CLOSE, HIGH_PRICE, LOW_PRICE, CLOSE_PRICE, DELIV_PER\n" + "".join(
            f"{s}, {k}, {day}-Dec-2026, 100.00, 105.00, 99.00, {c}, {'-' if k == 'N1' else '41.50'}\n" for day in ("30", "31") for s, k, c in (("TCS", "EQ", "104.00"), ("INFY", "EQ", "99.50"), ("TCS", "N1", "980.00")))
        with Engine([read_table("sec_bhavdata_full.csv", text)]) as engine:
            self.assertEqual(engine.show("SELECT symbol, day, moved, delivery_pct FROM stock_signals ORDER BY 1")["rows"],
                             [["INFY", "2026-12-31", "fell", "41.50"], ["TCS", "2026-12-31", "rose", "41.50"]])


class RuleTests(unittest.TestCase):
    def examples(self, headers, kinds, rows):
        """The queries in the rules, which a model copies."""
        with Engine([table(rows, headers, kinds)]) as engine:
            rules = market.plan_rules(engine.signals)
            queries, lines = [], rules.split("\n")
            for i, line in enumerate(lines):
                if line.startswith("  SELECT "):
                    end = next(j for j in range(i + 1, len(lines)) if lines[j].startswith("- "))
                    queries.append(" ".join(lines[i:end]))
            self.assertEqual(len(queries), 5)
            self.assertEqual([crossed(q) for q in queries], [None] * 5)  # No example may be refused by the checks of the app.
            return [engine.show(check(q.replace("2026-12", "2022-12").replace("2026-01-", "2022-12-"), engine.names))["rows"] for q in queries]

    def test_the_example_queries_work(self):
        late = [r for r in walk("LATE", 60) if r[2] > "2022-12-15"]  # Listed in the middle of the period.
        days, months, period, every, total = self.examples(SIMPLE, KINDS, [*walk("TCS", 60), *walk("INFY", 60), *walk("BOND", 60, "GS"), *late])
        self.assertEqual((len(days), len(months), [r[0] for r in sorted(period)], sorted(r[0] for r in total)), (50, 3, ["INFY", "TCS"], ["INFY", "LATE", "TCS"]))
        changes = {r[0]: r[3] for r in period}
        self.assertEqual([(r[0], r[3]) for r in every], sorted(changes.items(), key=lambda found: -float(found[1])))
        self.assertEqual(dict((r[0], r[1]) for r in period)["TCS"], "100.00")  # The close before the first day.

    def test_the_example_queries_work_without_the_usual_names(self):
        order = [SIMPLE.index(h) for h in ("symbol", "day", "high", "low", "close", "volume")]
        rows = [[r[i] for i in order] for r in [*walk("TCS", 60), *walk("INFY", 60)]]
        _, _, period, _, total = self.examples(["Ticker", "Trade Date", "High", "Low", "Close", "Volume"], [KINDS[i] for i in order], rows)
        self.assertEqual(dict((r[0], r[1]) for r in period)["TCS"], rows[0][4])
        self.assertEqual(len(total), 2)

    def test_the_example_queries_use_the_factor_for_splits(self):
        rows = [[*r[:3], *(f"{float(v) * 2:.2f}" for v in r[3:7]), *r[7:], "0.5"] if r[2] < "2022-12-15" else [*r, "1"] for r in [*walk("TCS", 60), *walk("BOND", 60, "GS")]]
        headers, kinds = [*SIMPLE, "adj_factor"], [*KINDS, "DECIMAL(38,10)"]
        _, months, period, *_ = self.examples(headers, kinds, rows)
        clean = [r for r in walk("TCS", 60) if r[2] < "2023-01-01"]
        [[symbol, before, last, _, highest, *_]] = period
        self.assertEqual((symbol, float(before), float(last)), ("TCS", float(clean[0][5]), float(clean[-1][5])))
        self.assertAlmostEqual(float(highest), max(float(r[3]) for r in clean), places=2)
        self.assertAlmostEqual(float(months[0][2]), max(float(r[3]) for r in clean), places=2)
        with Engine([table(rows, headers, kinds)]) as engine:
            self.assertIn("lag((close * adj_factor))", market.plan_rules(engine.signals))
            self.assertEqual(market.adjusted_by(engine.signals.source), "adj_factor")

    def test_the_example_queries_use_adjusted_prices(self):
        rows = [[*r[:3], *(f"{float(v) * 2:.2f}" for v in r[3:7]), *r[7:], r[5]] if r[2] < "2022-12-15" else [*r, r[5]] for r in [*walk("TCS", 60), *walk("BOND", 60, "GS")]]
        days, months, period, *_ = self.examples([*SIMPLE, "ADJ CLOSE"], [*KINDS, "DECIMAL(38,2)"], rows)
        clean = [r for r in walk("TCS", 60) if r[2] < "2023-01-01"]
        [[symbol, before, last, change, highest, *_]] = period
        self.assertEqual((symbol, before, last), ("TCS", clean[0][5], clean[-1][5]))
        self.assertAlmostEqual(float(highest), max(float(r[3]) for r in clean), places=2)
        self.assertAlmostEqual(float(months[0][2]), max(float(r[3]) for r in clean), places=2)
        with Engine([table(rows, [*SIMPLE, "ADJ CLOSE"], [*KINDS, "DECIMAL(38,2)"])]) as engine:
            self.assertIn('lag("ADJ CLOSE")', market.plan_rules(engine.signals))
            self.assertEqual(market.adjusted_by(engine.signals.source), "ADJ CLOSE")
        with Engine([table(walk("TCS", 60))]) as engine:
            self.assertNotIn("ADJUST", market.plan_rules(engine.signals))

    def test_the_example_queries_leave_out_the_bond_of_the_same_company(self):
        order = [SIMPLE.index(h) for h in ("symbol", "series", "day", "high", "low", "close")]
        rows = [[r[i] for i in order] for r in [*walk("TCS", 60), *walk("TCS", 60, "N1", start=980.0), *walk("INFY", 60)]]
        _, _, period, *_ = self.examples([SIMPLE[i] for i in order], [KINDS[i] for i in order], rows)
        self.assertEqual(dict((r[0], r[1]) for r in period)["TCS"], rows[0][5])

    def test_groups_of_the_other_exchange_are_all_stocks(self):
        rows = [*walk("TCS", 60, "A"), *walk("INFY", 60, "B")]
        _, _, period, _, total = self.examples(SIMPLE, KINDS, rows)
        self.assertEqual((len(period), len(total)), (2, 2))
        with Engine([table(rows)]) as engine:
            self.assertIsNone(market.overlooked("SELECT max(close) FROM prices", engine.signals))

    def test_turnover_is_in_crore_whatever_the_column_holds(self):
        found = []
        for name, size in (("turnover_lacs", 1), ("turnover", 1), ("turnover", 100000), ("turnover", 0.01)):
            rows = [[*r[:8], f"{float(r[5]) * int(r[7]) / 100000 * size:.6f}", r[9]] for r in walk("TCS", 60)]
            *_, total = self.examples([*SIMPLE[:8], name, SIMPLE[9]], [*KINDS[:8], "DECIMAL(38,6)", KINDS[9]], rows)
            found.append(float(total[0][1]))
        self.assertGreater(found[0], 0)
        self.assertLess(max(found) - min(found), 0.02)

    def test_columns_with_text_are_not_calculated_with(self):
        rows = [[*r[:6], "-" if i == 0 else r[6], r[7], "-" if i == 0 else r[8], r[9]] for i, r in enumerate(walk("TCS", 60))]
        _, _, period, _, total = self.examples(SIMPLE, [*KINDS[:6], "VARCHAR", "BIGINT", "VARCHAR", KINDS[9]], rows)
        self.assertEqual((len(period), len(total)), (1, 1))

    def test_what_readers_mean_is_settled_without_asking(self):
        with Engine([table([*walk("TCS", 300), *walk("TATASTEEL", 300)])]) as engine:
            signals = engine.signals
        with Engine([table(walk("TCS", 400))]) as engine:
            later = engine.signals  # From December 2022 to June 2024.
        for question in ("recommend 10 best stock based on last year performance", "best stocks", "top 5 shares", "How is TCS doing?", "give me top 10 performers", "is the market going up",
                         "Which measure do you want: change_1y_pct?"):
            with self.subTest(question):
                self.assertTrue(market.settled(question, signals))
                self.assertFalse(market.settled(question, None))
        self.assertFalse(market.settled("Which supplier is the best?", signals))
        for question, year in (("best stocks", True), ("suggest good shares", True), ("which stock should I buy based on past returns", True), ("strong stocks right now", True),
                               ("recommend 10 best stock based on last year performance", False), ("10 best shares of 2026", False), ("best stocks by volume", False), ("good stocks near 52 week high", False)):
            with self.subTest(question):
                self.assertIn("never cannot_answer", market.reading(question, signals))
                self.assertEqual("rank by change_1y_pct" in market.reading(question, signals), year)
        for question in ("steady price and rising delivery buying", "Which stocks had a sudden jump in buying?", "price fell but buyers are stepping in", "highest delivery percentage", "signs of accumulation"):
            self.assertIn("No table has figures about delivery", market.reading(question, signals, SIMPLE[:5]), question)
            self.assertNotIn("No table has figures", market.reading(question, signals, [*SIMPLE, "DELIV_PER"]), question)
        for question in ("best stocks for buying", "which stocks are worth buying", "recommend good shares"):
            self.assertNotIn("delivery", market.reading(question, signals), question)
        for question, named in (("strong stock with high volume", True), ("good stocks near 52 week high", True), ("best momentum", True), ("best stocks", False)):
            self.assertEqual("names what counts" in market.reading(question, signals), named, question)
        for question in ("should I buy TCS?", "best time to buy RELIANCE", "which stock will be the best tomorrow?", "Is TCS a good stock?", "Show the closing price of TCS"):
            with self.subTest(question):
                self.assertEqual(market.reading(question, signals), "")
        for question, whole in (("best stocks last year", True), ("10 best stcok last yr", True), ("best return last whole year", True), ("best over the last year", False),
                                ("best in the last 12 months", False), ("best stocks of the last 1 year", False), ("best stocks", False)):
            with self.subTest(question):
                self.assertEqual("Last year is 2023" in market.reading(question, later), whole)
        with Engine([table(walk("TCS", 30))]) as engine:
            self.assertIn("rank by change_since_first_day_pct", market.reading("best stocks", engine.signals))
            self.assertIn("The prices only start on 2022-12-01", market.reading("best stocks last year", engine.signals))

    def test_messages_have_no_names_of_columns(self):
        with Engine([table(walk("TCS", 300))]) as engine:
            said = market.in_words("Rank by the change over the last year (change_1y_pct), or by `rsi_14`? See the signals table or stock_signals.", engine.signals)
        self.assertEqual(said, "Rank by the change over the last year, or by relative strength index over 14 days with simple averages? See the latest figures or the latest figures.")
        self.assertEqual(market.in_words("By change_1y_pct?", None), "By change_1y_pct?")

    def test_the_last_sentence_is_written_by_code(self):
        ranking, two = ({"columns": ["symbol", "change_pct"], "rows": [[f"S{i}", "1.00"] for i in range(n)]} for n in (5, 2))
        later = "SELECT symbol FROM prices WHERE symbol IN (SELECT symbol FROM stock_signals) GROUP BY symbol HAVING MIN(day) <= '2026-01-10'"
        self.assertIn("not traded on the newest day.", market.answer_rules(ranking, "SELECT symbol FROM stock_signals"))
        self.assertIn("listed after the period began.", market.answer_rules(ranking, later))
        self.assertNotIn("Without funds", market.answer_rules(two, "SELECT symbol FROM stock_signals"))
        self.assertIn("not advice to buy", market.answer_rules(ranking, later, "recommend 10 stocks"))
        self.assertNotIn("not advice to buy", market.answer_rules(ranking, later, "top 10 stocks"))

    def test_bonds_are_not_forgotten(self):
        with Engine([table(walk("TCS", 30))]) as engine:
            self.assertIn("series IN ('EQ', 'BE', 'BZ')", market.overlooked("SELECT max(close) FROM prices", engine.signals))
            for fine in ("SELECT max(close) FROM prices WHERE series = 'EQ'", "SELECT symbol FROM stock_signals"):
                self.assertIsNone(market.overlooked(fine, engine.signals))
        self.assertIsNone(market.overlooked("SELECT 1 FROM orders", None))

    def test_funds_are_left_out_of_comparisons(self):
        with Engine([table([r for s in ("TCS", "INFY", "NIFTYBEES") for r in walk(s, 30)])]) as engine:
            total = next(line for line in market.plan_rules(engine.signals).split("\n") if "IN (SELECT symbol FROM stock_signals)" in line)
            self.assertIn("AND symbol", total)
            every = "SELECT symbol, sum(volume) AS v FROM prices WHERE series IN ('EQ', 'BE', 'BZ') {} GROUP BY symbol ORDER BY 2 DESC"
            self.assertIn("ETFs", market.overlooked(every.format(""), engine.signals))
            for fine in (every.format("AND symbol IN (SELECT symbol FROM stock_signals)"), every.format("AND symbol = 'NIFTYBEES'"), every.format("AND symbol IN ('TCS', 'INFY')")):
                self.assertIsNone(market.overlooked(fine, engine.signals), fine)
            self.assertEqual(len(engine.show(every.format("AND symbol IN (SELECT symbol FROM stock_signals)"))["rows"]), 2)
        large = Table("prices", "db", SIMPLE, KINDS, walk("TCS", 30), remote={"rows": 3_000_000, "ranges": {"day": ["2022-12-01", "2023-01-11"]}})
        with Engine([large]) as engine:
            self.assertIn("ETFs", market.overlooked(every.format(""), engine.signals))

    def test_one_share_over_time_is_summed_up(self):
        rows = [["TCS", f"2026-01-{i:02}", "10.00"] for i in range(1, 21)]
        self.assertIn("one share over time", market.answer_rules({"columns": ["symbol", "day", "close"], "rows": rows}))
        self.assertNotIn("one share over time", market.answer_rules({"columns": ["symbol", "day", "close"], "rows": [[f"S{i}", *r[1:]] for i, r in enumerate(rows)]}))


class HuntTests(unittest.TestCase):
    def asked(self, days, headers=SIMPLE, kinds=KINDS, example="TCS"):
        rows = walk("TCS", days)
        groups = market.hunts(market.signals_of([table([[r[SIMPLE.index(h)] for h in headers] for r in rows], headers, kinds)], set()), example, days)
        return [q for g in groups for q in g["questions"]]

    def test_questions_grow_with_the_history(self):
        month, year, years = (" ".join(self.asked(days)) for days in (30, 262, 1000))
        self.assertIn("previous 20 days", month)
        self.assertIn("day by day", month)
        for later in ("50-day", "52-week", "last year", "3 years"):
            self.assertNotIn(later, month)
        self.assertIn("52-week", year)
        self.assertIn("in each month", year)
        self.assertNotIn("3 years", year)
        self.assertIn("3 years", years)

    def test_one_day_or_few_columns_ask_for_less(self):
        one = self.asked(1)  # The close of the day before is in the same row.
        self.assertTrue(any("gained" in q for q in one))
        self.assertFalse(any("day by day" in q or "RSI" in q for q in one))
        self.assertFalse(any("gained" in q for q in self.asked(1, ["symbol", "day", "high", "low", "close"], [KINDS[0], *KINDS[2:6]])))
        few = self.asked(30, ["symbol", "day", "high", "low", "close"], [KINDS[0], *KINDS[2:6]], example=None)
        self.assertFalse([q for q in few if "turnover" in q or "volume" in q or "delivery" in q or "RELIANCE" in q or "None" in q])


if __name__ == "__main__":
    unittest.main()
