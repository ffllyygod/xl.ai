import json
import unittest
from dataclasses import replace
from decimal import Decimal

from xlai.describe import fit
from xlai.tables import Engine, QueryFailed, read_table

PRICES = "Item,Unit Price,Code,Bought\nA,0.10,007,2026-01-05\nB,0.20,012,2026-02-11\nC,,100,\n"


class TableTests(unittest.TestCase):
    def test_types_come_from_every_value(self):
        table = read_table("Price list.csv", PRICES)
        self.assertEqual(table.name, "price_list")
        self.assertEqual(table.types, ["VARCHAR", "DECIMAL(38,2)", "VARCHAR", "DATE"])

    def test_decimal_sum_is_exact(self):
        with Engine([read_table("p.csv", PRICES)]) as engine:
            result = engine.run('SELECT SUM("Unit Price") AS total FROM p')
        self.assertEqual(result.rows, [[Decimal("0.30")]])

    def test_leading_zeros_survive(self):
        with Engine([read_table("p.csv", PRICES)]) as engine:
            self.assertEqual(engine.run("SELECT Code FROM p LIMIT 1").rows, [["007"]])

    def test_quotes_newlines_and_unrelated_schema(self):
        text = 'Stadt;x,Größe "m"\n"a,\n""b""",12\n'.replace('Größe "m"', '"Größe ""m"""')
        with Engine([read_table("2 städte.csv", text)]) as engine:
            name = engine.tables[0].name
            self.assertEqual(engine.run(f'SELECT * FROM "{name}"').rows, [['a,\n"b"', 12]])

    def test_line_breaks_inside_cells(self):
        for value in ("x\ny", "x\r\ny", "x\ry"):
            with self.subTest(value), Engine([read_table("a.csv", f'k,note\n1,"{value}"\n2,plain\n')]) as engine:
                self.assertEqual(engine.run("SELECT note FROM a ORDER BY k").rows, [[value], ["plain"]])

    def test_row_cap_is_reported(self):
        text = "n\n" + "\n".join(map(str, range(1, 500)))
        with Engine([read_table("n.csv", text)]) as engine:
            result = engine.run("SELECT * FROM n", limit=10)
        self.assertEqual(len(result.rows), 10)
        self.assertTrue(result.truncated)

    def test_slow_query_is_stopped(self):
        text = "n\n" + "\n".join(map(str, range(3000)))
        with Engine([read_table("n.csv", text)]) as engine:
            with self.assertRaisesRegex(QueryFailed, "too long"):
                engine.run("SELECT SUM(a.n*b.n*c.n) FROM n a, n b, n c", seconds=0.3)

    def test_engine_has_no_file_access(self):
        with Engine([read_table("p.csv", PRICES)]) as engine:
            for sql in ("SELECT * FROM read_text('/etc/hostname')", "COPY p TO '/tmp/xlai-leak.csv'",
                        "SET memory_limit='8GB'", "ATTACH '/tmp/xlai.db'"):
                with self.subTest(sql), self.assertRaises(QueryFailed):
                    engine.run(sql)

    def test_bad_tables_are_refused(self):
        for text in ("", "a,b\n1", "a,A\n1,2", 'a\n"b', "a, \n1,2"):
            with self.subTest(text), self.assertRaises(ValueError):
                read_table("x.csv", text)

    def test_schema_lists_small_categories_only(self):
        rows = "\n".join(f"id{i},{'ok' if i % 2 else 'late'}" for i in range(40))
        with Engine([read_table("s.csv", "id,status\n" + rows)]) as engine:
            columns = engine.schema[0]["columns"]
        self.assertNotIn("values", columns[0])
        self.assertEqual(columns[1]["values"], ["late", "ok"])


class CombinedSheetTests(unittest.TestCase):
    def sheets(self, **texts):
        return [replace(read_table(f"year {name}.csv", text), file="Year.xlsx", sheet=name) for name, text in texts.items()]

    def test_sheets_with_the_same_columns_become_one_table(self):
        tables = self.sheets(Jan="Region,Sold\nN,5\n", Feb="region,sold\nN,6.25\nS,\n", Mar="Region,Sold\nN,\n", Notes="Text\nhello\n")
        with Engine(tables) as engine:
            result = engine.run('SELECT sheet_name, sum("Sold") FROM year_all_sheets GROUP BY ALL ORDER BY min(sheet_number)')
            self.assertEqual(result.rows, [["Jan", Decimal("5")], ["Feb", Decimal("6.25")], ["Mar", None]])
            notes, combined = engine.schema
            self.assertEqual((notes["table"], combined["table"], combined["rows"]), ("year_notes", "year_all_sheets", 4))
            self.assertEqual([c["type"] for c in combined["columns"]], ["VARCHAR", "BIGINT", "VARCHAR", "DECIMAL(22,2)"])
            self.assertEqual(engine.files({"year_all_sheets"}), {"Year.xlsx"})
            self.assertIn("year_jan", engine.names)

    def test_no_decimals_are_lost_when_tables_are_joined(self):
        tables = [read_table("a.csv", "k,v\nx,1.25\ny,2.36\n"), read_table("b.csv", "k,v\nx,1.5\ny,3.5\n")]
        with Engine(tables) as engine:
            for sql, expected in (
                ("SELECT sum(v) FROM (SELECT * FROM a UNION ALL SELECT * FROM b)", ["8.61"]),
                ("SELECT sum(v) FROM a UNION ALL SELECT sum(v) FROM b", ["3.61", "5"]),
                ("SELECT coalesce(b.v, a.v) FROM a LEFT JOIN b ON a.k = b.k AND b.k = 'none' ORDER BY a.k", ["1.25", "2.36"]),
                ("SELECT CASE WHEN a.k = 'x' THEN a.v ELSE b.v END FROM a JOIN b USING (k) ORDER BY a.k", ["1.25", "3.5"]),
            ):
                with self.subTest(sql):
                    self.assertEqual([row[0] for row in engine.run(sql).rows], [Decimal(e) for e in expected])

    def test_the_longest_accepted_numbers_still_fit(self):
        long, small = "9" * 20, "0." + "1" * 12
        with Engine([read_table("a.csv", f"v\n{long}.5\n"), read_table("b.csv", f"v\n{small}\n")]) as engine:
            self.assertEqual(engine.run("SELECT v FROM a UNION ALL SELECT v FROM b").rows, [[Decimal(f"{long}.5")], [Decimal(small)]])

    def test_names_that_are_taken_or_need_quotes(self):
        with Engine(self.sheets(**{"It's": "sheet_name,A B\nx,1\n", "B": "sheet_name,A B\ny,2\n"})) as engine:
            self.assertEqual(engine.run("SELECT sheet_name_, sheet_name FROM year_all_sheets ORDER BY 1").rows, [["B", "y"], ["It's", "x"]])

    def test_a_large_workspace_is_shortened_around_the_question(self):
        schema = [{"table": f"t{i}", "rows": 1, "columns": [{"name": f"col {i} {c}", "type": "BIGINT", "blank": 0} for c in range(20)]}
                  for i in range(50)]
        schema[40]["columns"][0]["name"] = "Suppliers"
        self.assertIs(fit(schema, "?", 10**6), schema)
        short = fit(schema, "Which supplier is late?", room=6000)
        self.assertEqual((len(short), short[40]), (50, schema[40]))
        self.assertLess(len(json.dumps(short)), 6000 * 2 + 50 * 40)
        self.assertEqual(short[49], {"table": "t49", "rows": 1})
