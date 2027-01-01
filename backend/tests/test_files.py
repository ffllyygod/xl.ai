import io
import unittest
import zipfile
from datetime import date, datetime

from openpyxl import Workbook

from xlai.files import read_file, unique_names
from xlai.suggest import questions
from xlai.tables import Engine


def workbook(**sheets):
    book = Workbook()
    book.remove(book.active)
    for title, rows in sheets.items():
        sheet = book.create_sheet(title)
        for row in rows:
            sheet.append(row)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


class FileTests(unittest.TestCase):
    def test_excel_values_keep_their_meaning(self):
        content = workbook(Costs=[[], ["Day", "Cost", "Paid", "Note"], [datetime(2026, 1, 2), 0.1 + 0.2, True, 'say "hi", ok'],
                                  [date(2026, 1, 3), 1e-7, False, None], [None, None, None, None]])
        [table] = read_file("Costs 2026.xlsx", content).tables
        self.assertEqual((table.name, table.source), ("costs_2026", "Costs 2026.xlsx"))
        self.assertEqual(table.rows, [["2026-01-02", "0.3", "TRUE", 'say "hi", ok'], ["2026-01-03", "0.0000001", "FALSE", ""]])
        self.assertEqual(table.types, ["DATE", "DECIMAL(38,7)", "VARCHAR", "VARCHAR"])

    def test_every_visible_sheet_becomes_a_table(self):
        book = read_file("Book.xlsx", workbook(North=[["n"], [1]], South=[["n"], [2]], Empty=[]))
        self.assertEqual([(t.name, t.source) for t in book.tables], [("book_north", "Book.xlsx, North"), ("book_south", "Book.xlsx, South")])
        with Engine(book.tables) as engine:
            self.assertEqual(engine.run("SELECT * FROM book_south").rows, [[2]])

    def test_unusable_files_explain_why(self):
        bomb = io.BytesIO()
        with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as packed:
            packed.writestr("xl/workbook.xml", b"0" * 61 * 1024 * 1024)
        fake = io.BytesIO()
        with zipfile.ZipFile(fake, "w") as packed:
            packed.writestr("a.txt", "hi")
        for name, content, reason in (
                ("a.exe", b"x", "Use a CSV"), ("../a", b"x", "Use a CSV"), ("a" * 130 + ".csv", b"x", "120"), ("a.csv", b"", "not empty"),
                ("a.csv", b"x" * (4 * 1024 * 1024 + 1), "4 MB"), ("a.csv", "n\nZ\xfcrich".encode("cp1252"), "UTF-8"),
                ("a.xlsx", b"PK not a zip", "damaged"), ("a.xlsx", fake.getvalue(), "damaged"), ("a.xlsx", bomb.getvalue(), "too large"),
                ("a.xlsx", workbook(S=[]), "no visible sheet"), ("a.xlsx", workbook(S=[["a", "b"]]), "no rows below"),
                ("a.xlsx", workbook(**{f"S{i}": [["a"], [1]] for i in range(61)}), "61 visible sheets"),
                ("a.xlsx", workbook(S=[["a", "b"], [1, "=A2*2"]]), "formulas without saved results")):
            with self.subTest(reason), self.assertRaisesRegex(ValueError, reason):
                read_file(name, content)

    def test_a_real_workbook_with_titles_gaps_and_a_broken_sheet(self):
        upload = read_file("Year.xlsx", workbook(
            January=[["Sales report"], [], ["Printed", "by Ada"], ["Region", "Sold", None, "Sold", None, "Note"], ["N", 5, None, 6, None, "ok"], ["S", 7, None, 8, 9]],
            Sums=[["a", "b"], [1, "=A2*2"]], Cover=[["Welcome"]], **{f"M{i}": [["Region", "Sold"], ["N", i]] for i in range(20)}))
        first = upload.tables[0]
        self.assertEqual(first.headers, ["Region", "Sold", "Sold 2", "Column E", "Note"])
        self.assertEqual(first.rows, [["N", "5", "6", "", "ok"], ["S", "7", "8", "9", ""]])
        self.assertEqual(len(upload.tables), 21)
        self.assertEqual([n.split(".")[0] for n in upload.notes], ["Sheet “January”: column names were taken from row 4",
                                                                  "Sheet “Sums” was skipped", "Sheet “Cover” was skipped"])

    def test_names_are_cleaned_and_unique(self):
        self.assertEqual(read_file("C:\\temp\\or\u202eders.csv", b"n\n1").name, "orders.csv")
        tables = [read_file(n, b"n\n1").tables[0] for n in ("a b.csv", "a-b.csv", "order.csv", "数据.csv")]
        self.assertEqual([t.name for t in unique_names(tables, {"a_b"})], ["a_b_2", "a_b_3", "t_order", "t_table"])

    def test_semicolon_csv(self):
        [table] = read_file("eu.csv", "Name;Preis\nA;1.5\n".encode()).tables
        self.assertEqual(table.headers, ["Name", "Preis"])

    def test_suggestions_use_the_columns(self):
        [table] = read_file("s.csv", b"order_id,region,sold,total_eur\n1,N,2026-01-01,5\n2,N,2026-01-02,6\n3,S,2026-02-01,7\n4,S,2026-02-02,7").tables
        described = {"label": table.source, "headers": table.headers, "types": table.types, "preview": table.rows}
        self.assertEqual(questions([described], [{"name": "p.pdf"}]), [
            "Which region has the highest total eur?", "How does total eur change by month?", "What is the average total eur?",
            "What are the main points of p.pdf?"])

    def test_share_prices_get_questions_of_their_own(self):
        for headers in (["symbol", "trade_date", "open", "high", "low", "close", "volume"],
                        ["TckrSymb", "TradDt", "OpnPric", "HghPric", "LwPric", "ClsPric", "TtlTradgVol"],
                        ["SYMBOL", "DATE1", "OPEN_PRICE", "HIGH_PRICE", "LOW_PRICE", "CLOSE_PRICE", "TTL_TRD_QNTY"]):
            described = {"label": "daily", "headers": headers, "types": ["VARCHAR", "DATE", *["DECIMAL(38,2)"] * 4, "BIGINT"],
                         "preview": [["ABC", "2026-12-01", "1.00", "2.00", "1.00", "2.00", "5"]]}
            self.assertEqual(questions([described], []), [
                "Which 5 stocks gained the most in percent from the first to the last day?", "Show the closing price of ABC day by day",
                "Which 5 stocks had the highest total volume?", "Which 5 stocks fell the most in percent on the last day?"])
        other = {"label": "shops", "headers": ["stock", "close"], "types": ["BIGINT", "VARCHAR"], "preview": [["5", "18:00"]]}
        self.assertNotIn("stocks", " ".join(questions([other], [])))


if __name__ == "__main__":
    unittest.main()
