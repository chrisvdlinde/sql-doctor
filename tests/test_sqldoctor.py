"""Unit tests. Run from the repo root:  python -m unittest discover -s tests -v"""
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sqldoctor import doctor, slowlog


class TestDoctorSqlite(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        con = sqlite3.connect(self.tmp.name)
        con.execute("CREATE TABLE big (id INTEGER PRIMARY KEY, v TEXT)")
        con.executemany("INSERT INTO big VALUES (?, ?)", [(i, f"row{i}") for i in range(2000)])
        con.execute("CREATE TABLE small_with_index (id INTEGER PRIMARY KEY)")
        con.execute("CREATE INDEX idx_small ON small_with_index(id)")
        con.commit()
        con.close()

    def tearDown(self):
        os.unlink(self.tmp.name)

    def test_flags_unindexed_big_table(self):
        rep = doctor.check_sqlite(self.tmp.name)
        fails = [m for s, m in rep.findings if s == "FAIL"]
        self.assertTrue(any("big" in f and "NO indexes" in f for f in fails), fails)

    def test_integrity_ok(self):
        rep = doctor.check_sqlite(self.tmp.name)
        self.assertTrue(any("integrity_check: ok" in m for s, m in rep.findings if s == "OK"))

    def test_table_inventory(self):
        rep = doctor.check_sqlite(self.tmp.name)
        names = {t["table"] for t in rep.tables}
        self.assertEqual(names, {"big", "small_with_index"})


class TestSlowlog(unittest.TestCase):
    POSTGRES_SAMPLE = (
        "2026-12-18 09:12:33.123 EST user=app LOG:  duration: 100.0 ms  statement: SELECT * FROM orders WHERE customer_id = 1 AND status = 'a'\n"
        "2026-12-18 09:12:34.123 EST user=app LOG:  duration: 200.5 ms  statement: SELECT * FROM orders WHERE customer_id = 2 AND status = 'b'\n"
        "2026-12-18 09:12:35.123 EST user=app LOG:  duration: 50.0 ms  statement: SELECT count(*) FROM customers WHERE country = 'US'\n"
    )
    MYSQL_SAMPLE = (
        "# Time: 2026-12-18T09:12:33.123456Z\n"
        "# User@Host: app[app] @  [203.0.113.5]\n"
        "# Query_time: 1.5  Lock_time: 0.0001  Rows_sent: 10  Rows_examined: 1000000\n"
        "SELECT * FROM orders WHERE customer_id = 5;\n"
        "# Time: 2026-12-18T09:12:40.123456Z\n"
        "# Query_time: 0.25  Lock_time: 0.0001  Rows_sent: 1  Rows_examined: 10\n"
        "SELECT count(*) FROM customers WHERE country = 'US';\n"
    )

    def test_postgres_parsing_and_clustering(self):
        result = slowlog.analyze(slowlog.parse_postgres(self.POSTGRES_SAMPLE))
        self.assertEqual(result["queries_seen"], 3)
        orders_pattern = next(p for p in result["patterns"] if "orders" in p["pattern"])
        self.assertEqual(orders_pattern["count"], 2)
        self.assertAlmostEqual(orders_pattern["total_ms"], 300.5, places=1)

    def test_mysql_parsing(self):
        result = slowlog.analyze(slowlog.parse_mysql(self.MYSQL_SAMPLE))
        self.assertEqual(result["queries_seen"], 2)
        top = result["patterns"][0]
        self.assertAlmostEqual(top["total_ms"], 1500.0, places=1)

    def test_in_list_collapse(self):
        a = slowlog.normalize("SELECT * FROM t WHERE id IN (1, 2, 3)")
        b = slowlog.normalize("SELECT * FROM t WHERE id IN (9, 8, 7, 6)")
        self.assertEqual(a, b)
        self.assertIn("(?)", a)


if __name__ == "__main__":
    unittest.main()