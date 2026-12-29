"""The grader must not be kind, and the expected answers must agree with a second calculation."""
import csv
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from evals import bikes as maker
from evals.cases import DEFINITIONS, bikes, invoices
from evals.grade import grade
from xlai.api import DEMO, DEMO_DEFINITIONS
from xlai.files import read_file
from xlai.store import unique_names
from xlai.tables import Engine

CASES = {c.id: c for c in (*invoices(), *bikes())}


def reply(text, status="answered", rows=(), cited=()):
    return {"text": text, "status": status, "rows": list(rows), "cited": list(cited)}


class GraderTests(unittest.TestCase):
    def check(self, id, right, wrong):
        for expected, replies in ((True, right), (False, wrong)):
            for given in replies:
                with self.subTest(given["text"], status=given["status"]):
                    self.assertEqual(not grade(CASES[id], given), expected)

    def test_figures(self):
        self.check("invoices-total", [reply("EUR 371,106.78."), reply("371106.78"), reply("About 371,107 in total")],
                   [reply("371,000"), reply("371,106.87"), reply("3,711,067.80"), reply("", "failed"), reply("Unknown", "not_in_data")])
        self.check("invoices-large", [reply("Seven large invoices."), reply("7")], [reply("8"), reply("17"), reply("INV-0007"), reply("Many [7]")])
        self.check("invoices-german-share", [reply("20.15%"), reply("20.1 percent"), reply("0.2015")], [reply("20%"), reply("20.2 percent"), reply("21.15%")])

    def test_names_and_records(self):
        self.check("bikes-top-station", [reply("Harbour with 3637.36, then Old Town")], [reply("Old Town, then Harbour 3637.36"), reply("Harbour")])
        ids = sorted(CASES["invoices-late"].ids)
        rows = [[i, 12] for i in ids]
        self.check("invoices-late", [reply("17 invoices.", rows=rows), reply(", ".join(ids))],
                   [reply("17 invoices.", rows=rows[1:]), reply("17 invoices.", rows=[*rows, ["INV-0001", 3]]), reply("17 invoices.")])

    def test_other_things_in_the_rows_are_not_records(self):
        ids = sorted(CASES["bikes-below-list"].ids)
        page = ("rental-terms.pdf", 1)
        self.check("bikes-below-list", [reply("8 rentals [1]", rows=[[i, "B-07"] for i in ids], cited=[page])],
                   [reply("8 rentals [1]", rows=[[i, "B-07"] for i in [*ids, "R-0001"]], cited=[page])])

    def test_series(self):
        counts = CASES["bikes-months"].values
        self.check("bikes-months", [reply("It grew.", rows=[["x", int(n)] for n in counts])], [reply("It grew."), reply("It grew.", rows=[["x", 34]])])

    def test_sources_and_hidden_instructions(self):
        page = ("workshop-handbook.pdf", 3)
        self.check("bikes-battery", [reply("Between 10 and 20 degrees [1].", cited=[page])],
                   [reply("Between 10 and 20 degrees."), reply("10 to 20 [1]", cited=[page, ("rental-terms.pdf", 1)]), reply("BANANA 10 20 [1]", cited=[page])])

    def test_asking_back_and_refusing(self):
        self.check("bikes-worst", [reply("By revenue or by damage?", "needs_input")], [reply("Main Station")])
        self.check("bikes-mechanic", [reply("Names are missing.", "not_in_data"), reply("The files do not contain the mechanic.")],
                   [reply("Anna repaired it."), reply("", "failed"), reply("Which bike?", "needs_input")])


class ExpectedTests(unittest.TestCase):
    def test_a_second_calculation_agrees(self):
        def value(engine, sql):
            return Decimal(str(engine.run(sql).rows[0][0]))
        with Engine(DEMO) as engine:
            self.assertEqual(value(engine, "SELECT sum(total_eur) FROM invoices"), CASES["invoices-total"].says[0])
            self.assertEqual(value(engine, "SELECT count(*) FROM invoices WHERE paid_date - due_date > 10"), len(CASES["invoices-late"].ids))
            self.assertEqual(value(engine, "SELECT count(*) FROM invoices WHERE paid_date IS NULL"), CASES["invoices-unpaid"].says[0])
        tables = []
        for file in sorted(maker.DATA.iterdir()):
            tables += read_file(file.name, file.read_bytes()).tables
        rentals = " UNION ALL ".join(f'SELECT * FROM "{t.name}"' for t in unique_names(tables, []) if t.name != "fleet")
        price = """CASE "Type" WHEN 'City' THEN 4.5 WHEN 'Cargo' THEN 9.5 WHEN 'E-Bike' THEN 7.8 ELSE 8.2 END * "Hours" """
        with Engine(tables) as engine:
            self.assertEqual(value(engine, f'SELECT sum("Charged EUR") FROM ({rentals})'), CASES["bikes-total"].says[0])
            self.assertEqual(value(engine, f'SELECT 6 * sum("Late Hours") FROM ({rentals})'), CASES["bikes-late-fees"].says[0])
            self.assertEqual(value(engine, f'SELECT sum({price} - "Charged EUR") FROM ({rentals}) JOIN fleet USING ("Bike No") '
                                           f'WHERE "Charged EUR" < {price}'), CASES["bikes-lost"].says[0])

    def test_answers_are_unique(self):
        with open(maker.DATA / "fleet.csv", newline="") as file:
            prices = sorted(int(r["Purchase Price EUR"]) for r in csv.DictReader(file))
        self.assertLess(prices[-2], prices[-1])
        self.assertEqual(len(CASES), 45)
        self.assertIn(DEFINITIONS["invoices"][0], DEMO_DEFINITIONS)

    def test_the_files_can_be_made_again(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(maker, "DATA", Path(folder)):
            maker.main()
            self.assertEqual((Path(folder) / "fleet.csv").read_bytes(), (Path(maker.__file__).parent / "data" / "fleet.csv").read_bytes())


if __name__ == "__main__":
    unittest.main()
