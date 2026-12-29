import os
import unittest
from unittest.mock import patch

from backend.analysis import analyze

TABLE = "Item,Unit Price\nA,0.10\nB,0.20\nC,\n"


@patch.dict(os.environ, {"INSIPREDICT_OLLAMA_MODEL": ""})
class AnalysisTests(unittest.TestCase):
    def test_totals(self):
        result = analyze(TABLE, "csv", "What is the average of Unit Price?")
        self.assertIn("0.15", result["answer"])
        self.assertIn("1 blank", result["evidence"])
        self.assertIn("0.30", analyze(TABLE, "csv", "Sum of Unit Price")["answer"])

    def test_filters_and_invalid_numbers(self):
        for q in ("Sum of Unit Price for A", "Average Item"):
            with self.assertRaises(ValueError):
                analyze(TABLE, "csv", q)

    def test_tsv(self):
        self.assertIn("2 rows", analyze("A\tB\na\tb\nb\tc", "tsv", "How many rows?")["answer"])

    def test_document(self):
        with patch("backend.analysis.HTTPConnection") as connection:
            result = analyze("# Notes\nBerlin is here", "md", "Where is Berlin?")
            self.assertIn("Line 2", result["evidence"])
            connection.assert_not_called()

    def test_malformed(self):
        for data in ("", "a,b\na", 'a\n"b'):
            with self.assertRaises(ValueError):
                analyze(data, "csv", "Summary")
