import unittest

from xlai.guard import SqlRejected, check

TABLES = {"invoices", "suppliers"}


class GuardTests(unittest.TestCase):
    def test_reads_are_allowed(self):
        for sql in (
            "SELECT * FROM invoices",
            'WITH t AS (SELECT supplier, SUM(total) AS s FROM invoices GROUP BY 1) SELECT * FROM t WHERE s > 10',
            "SELECT i.id FROM invoices i JOIN suppliers s ON i.supplier = s.name ORDER BY 1 LIMIT 5;",
            "SELECT id FROM invoices UNION ALL SELECT id FROM suppliers",
            "SELECT date_trunc('month', d) AS m, ROUND(AVG(total), 2), COUNT(*) FILTER (WHERE total > 1) FROM invoices GROUP BY 1",
            "SELECT strftime(d, '%Y-%m'), RANK() OVER (ORDER BY total DESC) FROM invoices",
            "SELECT median(total), COALESCE(NULLIF(total, 0), 1) FROM invoices",
        ):
            with self.subTest(sql):
                self.assertTrue(check(sql, TABLES).upper().startswith(("SELECT", "WITH")))

    def test_everything_else_is_refused(self):
        for sql in (
            "", "hello there", "DROP TABLE invoices", "DELETE FROM invoices", "UPDATE invoices SET total = 0",
            "INSERT INTO invoices VALUES (1)", "CREATE TABLE x AS SELECT 1", "SELECT 1; SELECT 2",
            "SELECT 1; DROP TABLE invoices", "COPY invoices TO 'x.csv'", "ATTACH 'x.db'", "INSTALL httpfs",
            "PRAGMA database_list", "SET threads = 9", "CALL pragma_version()",
            "SELECT * FROM read_csv('/etc/passwd')", "SELECT * FROM '/etc/passwd'", "SELECT * FROM read_parquet('x')",
            "SELECT * FROM glob('*')", "SELECT * FROM duckdb_settings()", "SELECT * FROM sqlite_master",
            "SELECT * FROM information_schema.tables", "SELECT * FROM secrets", "SELECT * FROM other.invoices",
            "SELECT * FROM invoices WHERE id IN (SELECT id FROM payroll)", "SELECT getenv('HOME')",
            "SELECT current_setting('memory_limit') FROM invoices", "SELECT * FROM query('SELECT 1')",
            "SELECT * FROM range(100000000000)", "SELECT repeat('x', 1000000000) FROM invoices",
        ):
            with self.subTest(sql), self.assertRaises(SqlRejected):
                check(sql, TABLES)

    def test_message_tells_the_model_what_to_fix(self):
        with self.assertRaisesRegex(SqlRejected, "payroll.*invoices, suppliers"):
            check("SELECT * FROM payroll", TABLES)
