import unittest
from decimal import Decimal

from xlai.verify import check_answer, check_copied_values, crossed, first_of_all, pages_behind, repeated

RESULT = {"rows": [["INV-0053", "Northwind Packaging", "201297.84", 54.24, "2026-07-09"], ["INV-0013", "Line 7B", "382.40", 5, None]]}
PAGES = [{"name": "contract.pdf", "page": 2, "text": "Bearing set: EUR 23.90 per set. Notice: 90 days."}]


class AnswerTests(unittest.TestCase):
    def test_supported_answers_pass(self):
        for answer in ("Northwind Packaging leads with 201,297.84 EUR (54.24%).", "About 54% of spend.", "It was 54.2%.",
                       "The top 3 include INV-0053.", "2 invoices matched.", "Paid on 2026-07-09.", "Paid on 9 July 2026.",
                       "Line 7B cost 382.4 EUR.", "The rate is EUR 23.90 [1].", "Late by more than 10 days."):
            with self.subTest(answer):
                self.assertEqual(check_answer(answer, "More than 10 days late?", RESULT, PAGES), [])

    def test_invented_figures_are_caught(self):
        for answer in ("Total 201,298.84 EUR.", "About 200,000 EUR.", "3 invoices matched.", "A share of 55%.",
                       "Spend was 382.41.", "It rose -54.24%.", "INV-0054 cost 999."):
            with self.subTest(answer):
                self.assertTrue(check_answer(answer, "How much?", RESULT, PAGES))

    def test_a_fall_may_be_told_without_a_minus(self):
        result = {"rows": [["STK2012", "-2.81", "834.05", "810.62"], ["STK7", "3.10", "100", "103.10"]]}
        for answer in ("STK2012 fell 2.81 percent, from 834.05 to 810.62.", "STK2012 dropped from 834.05 to 810.62, or 2.8%.", "It closed 2.81% lower.",
                       "STK7 rose 3.10 percent, while STK2012 was down 2.81 percent.", "A loss of 2.81 percent.", "It is below by 2.81.", "Down about 2.81%.", "Change: -2.81%."):
            with self.subTest(answer):
                self.assertEqual(check_answer(answer, "Which fell?", result, []), [])
        for answer in ("STK2012 rose 2.81 percent.", "STK2012 gained 2.81%.", "STK2012 fell 2.91 percent.", "STK7 fell. STK2012: 2.81.", "STK2012 did not fall but rose 2.81.",
                       "STK7 rose -3.10 percent.", "Its change was 2.81.", "After Monday's drop, STK2012 rallied 2.81%.",
                       "STK2012 traded below 900 yet returned 2.81%.", "STK2012 rose 2.81% below its peak.", "After a fall, prices are rising 2.81%."):
            with self.subTest(answer):
                self.assertTrue(check_answer(answer, "Which fell?", result, []))

    def test_citations_must_exist(self):
        self.assertIn("[4]", check_answer("Notice is 90 days [1, 4].", "Notice?", None, PAGES)[0])
        self.assertIn("cites none", check_answer("Notice is 90 days.", "Notice?", None, PAGES)[0])
        joined = "WITH r(p) AS (VALUES (23.90)) SELECT * FROM r"
        self.assertIn("cites none", check_answer("It is 382.40.", "How much?", RESULT, PAGES, joined, [1])[0])
        self.assertEqual(check_answer("It is 382.40.", "How much?", RESULT, PAGES, "SELECT total FROM t"), [])

    def test_dates_inside_longer_cells_and_ends_of_a_period_are_known(self):
        rows = {"rows": [["2023-04-05", "Delivery by 28 April 2023", "FY 2023-07-01 to 2024-06-30", "2023-05-02T00:00:00"]]}
        for day in ("28 April 2023", "2024-06-30", "2 May 2023", "31 March 2024"):
            self.assertEqual(check_answer(f"It was on {day}.", "When?", rows, [], "SELECT a FROM t WHERE day < '2024-04-01'"), [], day)
        self.assertTrue(check_answer("It was on 28 April 2024.", "When?", rows, [], "SELECT a FROM t WHERE day < '2024-04-01'"))

    def test_only_pages_behind_the_query_may_be_cited(self):
        pages = [*PAGES, {"name": "policy.pdf", "page": 2, "text": "Dispute more than 5%. Above EUR 20,000 ask the director."}]
        rates = "WITH r(p) AS (VALUES (CAST(23.90 AS DECIMAL(18, 2)))) SELECT ROUND(p, 5) FROM r LIMIT 5"
        self.assertEqual(pages_behind(rates, pages, ""), [1])
        self.assertEqual(pages_behind("SELECT id FROM t WHERE total > 20000", pages, "Who asks the director?"), [2])
        self.assertEqual(pages_behind("SELECT id FROM t WHERE total > 20000", pages, "Which are above 20,000?"), [])
        for limit in ("price > rate * 1.05", "price / rate - 1 > 0.05", "over_pct > 5"):
            self.assertEqual(pages_behind(f"SELECT id FROM t WHERE {limit}", pages, "Which must be disputed?"), [2], limit)
            self.assertEqual(pages_behind(f"SELECT id FROM t WHERE {limit}", pages, "Which are more than 5% above?"), [], limit)
        self.assertEqual(pages_behind("SELECT id FROM t WHERE price > rate * 1.07 LIMIT 5", pages, ""), [])
        self.assertIn("Cite only", check_answer("It is 382.40 [2].", "How much?", RESULT, pages, rates, [1])[0])

    def test_ordinary_comparisons_are_not_percentages_of_a_page(self):
        page = [{"name": "terms.pdf", "page": 1, "text": "Interest 1% a month. 3% discount. Cap 50%. Fee 0%."}]
        for query in ("SELECT a FROM t GROUP BY a HAVING COUNT(*) > 1", "SELECT a FROM (SELECT a, ROW_NUMBER() OVER (ORDER BY b) AS rn FROM t) WHERE rn <= 3",
                      "SELECT a FROM t WHERE balance > 0", "SELECT quantile_cont(total, 0.5) FROM t", "SELECT a FROM t WHERE total > (SELECT quantile_cont(total, 0.5) FROM t)",
                      "SELECT a FROM t WHERE abs(a - b) > 0.01"):
            self.assertEqual(pages_behind(query, page, ""), [], query)
        for query in ("SELECT total * 0.97 FROM t", "SELECT total * (1 - 0.03) FROM t", "SELECT a FROM t WHERE 100 * paid / total > 50"):
            self.assertEqual(pages_behind(query, page, ""), [1], query)

    def test_a_year_in_a_month_or_the_name_of_a_table_is_known(self):
        months = {"rows": [["2026-03", "47512.03"], ["2026-12", "12940.35"]]}
        self.assertEqual(check_answer("Spend in 2026 peaked in 2026-03 at 47512.03.", "Trend?", months, [], "SELECT m, t FROM invoices"), [])
        self.assertTrue(check_answer("Spend in 2025 peaked at 47512.03.", "Trend?", months, [], "SELECT m, t FROM invoices"))
        total = {"rows": [["8846.66"]]}
        self.assertEqual(check_answer("It was 8,846.66 in 2026.", "Total?", total, [], "SELECT sum(c) FROM rentals_2026_all_sheets"), [])
        self.assertTrue(check_answer("It was 8,846.66 in 2026.", "Total?", total, [], "SELECT sum(c) FROM rentals"))

    def test_dates_of_the_query_do_not_excuse_figures(self):
        rows = {"rows": [["North", 7]]}
        for end in ("day >= '2026-01-01'", "day < '2026-01-01'"):
            self.assertIn("31, 12", check_answer("31 orders in 12 regions.", "How many?", rows, [], f"SELECT a FROM t WHERE {end}")[0])
        self.assertTrue(check_answer("Until 31 December 2025.", "How many?", rows, [], "SELECT a FROM t WHERE day >= '2026-01-01'"))
        self.assertEqual(check_answer("7 until 31 December 2025.", "How many?", rows, [], "SELECT a FROM t WHERE day < '2026-01-01'"), [])

    def test_a_month_or_week_may_be_named_by_its_last_day(self):
        for unit, day in (("month", "30 June 2024"), ("week", "2024-06-07"), ("quarter", "30 June 2024"), ("year", "31 December 2024")):
            start = {"month": "2024-06-01", "week": "2024-06-01", "quarter": "2024-04-01", "year": "2024-01-01"}[unit]
            sql = f"SELECT date_trunc('{unit}', day) AS p, sum(x) FROM t GROUP BY 1"
            self.assertEqual(check_answer(f"Up to {day}, it was 7.", "When?", {"rows": [[start, 7]]}, [], sql), [], unit)
            self.assertTrue(check_answer(f"Up to {day}, it was 7.", "When?", {"rows": [[start, 7]]}, [], "SELECT day, x FROM t"), unit)

    def test_rates_copied_into_sql_must_be_in_a_page(self):
        for sql in ("WITH r(item, rate) AS (VALUES ('Bearing set', CAST({} AS DECIMAL(18, 2)))) SELECT ROUND(rate, 2) FROM r",
                    "WITH r AS (SELECT 'Bearing set' AS item, {} AS rate UNION ALL SELECT 'x', 90) SELECT * FROM r",
                    "SELECT CASE WHEN item = 'Bearing set' THEN {} ELSE 0 END AS rate FROM t WHERE price > 7"):
            with self.subTest(sql):
                self.assertEqual(check_copied_values(sql.format("23.90"), PAGES, ""), [])
                self.assertEqual(check_copied_values(sql.format("29.30"), PAGES, ""), [Decimal("29.30")])

    def test_the_day_belongs_to_the_value_next_to_it(self):
        self.assertIn("arg_min", crossed("WITH a AS (SELECT symbol, MIN(close) AS low, ARG_MAX(day, close) AS d FROM p GROUP BY 1) SELECT * FROM a"))
        self.assertIn("arg_max", crossed("SELECT MAX(close), ARG_MIN(day, close) FROM p"))
        for sql in ("SELECT MIN(close), ARG_MIN(day, close) FROM p", "SELECT MIN(close), MAX(close), ARG_MAX(day, close) FROM p", "SELECT MIN(close), ARG_MAX(day, volume) FROM p",
                    "SELECT ARG_MAX(close, day) - ARG_MIN(close, day) AS change FROM p", "SELECT MIN(close), (SELECT ARG_MAX(day, close) FROM p) FROM p"):
            self.assertIsNone(crossed(sql), sql)

    def test_the_value_before_a_day_is_the_last_one(self):
        for wrong in ("SELECT arg_min(close, day) AS c FROM prices WHERE symbol = 'A' AND day < '2025-01-01'", "WITH x AS (SELECT s, arg_min(close, day) FROM p WHERE DATE '2025-01-01' >= day GROUP BY s) SELECT * FROM x"):
            self.assertIn("arg_max", first_of_all(wrong).casefold())
        for fine in ("SELECT arg_min(close, day) FROM p WHERE day BETWEEN '2025-01-01' AND '2025-12-31'", "SELECT arg_min(close, day) FROM p WHERE day >= '2025-01-01' AND day < '2026-01-01'",
                     "SELECT arg_min(close, day) FROM p", "SELECT arg_max(close, day) FROM p WHERE day < '2025-01-01'", "SELECT arg_min(close, day) FROM p WHERE total < 5"):
            self.assertIsNone(first_of_all(fine), fine)

    def test_a_date_is_checked_as_a_whole(self):
        result = {"rows": [["2023-04-28", "2144.23"], ["2024-12-31", "4054.15"]]}
        for wrong in ("Lowest was 2144.23 on 28 April 2024.", "Lowest on April 28, 2024.", "Lowest on 2024-04-28.", "Lowest on 28th of Apr 2024."):
            self.assertEqual(check_answer(wrong, "When?", result, []), ["No row has the date 2024-04-28."])
        for fine in ("Lowest was 2144.23 on 28 April 2023.", "Highest on December 31, 2024 and 2024-12-31.", "From the 28th Apr 2023."):
            self.assertEqual(check_answer(fine, "When?", result, []), [])
        self.assertEqual(check_answer("Since 1 May 2023.", "What since 1 May 2023?", result, []), [])

    def test_a_word_in_a_cell_is_not_taken_out_of_the_answer(self):
        self.assertEqual(check_answer("Infosys fell 3.84 percent.", "How?", {"rows": [["INFY", "-3.84", "fell"]]}, []), [])

    def test_different_ones_are_asked_for(self):
        def rows(*found):
            return {"rows": [list(row) for row in found]}
        same = rows(("S1", "2026-12-10", "4528.65"), ("S1", "2026-12-17", "4527.99"), ("S2", "2026-12-22", "4524.64"))
        for question in ("Which 3 stocks have the highest close ever?", "Show the top 3 stocks by close", "What are the three best suppliers?", "Which 3 Indian companies closed highest?"):
            self.assertEqual(repeated(question, same), "S1", question)
        for question in ("What were the 5 biggest drops of S1?", "Show the 5 largest trades", "Which 5 sessions were best for S1?", "Show the 7 day averages for S1", "top 5 stock highs",
                         "On which days did the 3 stocks of Mr. X, S1, close highest?", "Which 3 companies are like S1?", "Which 3 days had the highest close of S1?", "Which stocks have the highest close?", "Show the closing price of S1", "Which 2 stocks closed highest?"):
            self.assertIsNone(repeated(question, same), question)
        self.assertIsNone(repeated("Which 2 invoices are the largest?", rows((7, "Kestrel", "9.50"), (8, "Kestrel", "9.40"))))
        self.assertIsNone(repeated("Which 2 stocks closed highest?", rows(("S1", "9.50"), ("S2", "9.50"))))
