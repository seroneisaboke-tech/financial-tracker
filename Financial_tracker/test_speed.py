from datetime import date
from pathlib import Path
import sqlite3
import tempfile
import unittest

import db
import web_core


class TestPagingAndIndexes(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(db.use_database, None)
        self.path = Path(tmp.name) / "s.db"
        db.use_database(self.path)
        for day in range(1, 29):
            db.add_transaction("expense", day, "Food", f"2026-11-{day:02d}", "lunch")
        db.add_transaction("income", 100, "Salary", "2026-12-31", "")

    def test_safe_to_spend(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            db.use_database(Path(folder) / "safe.db")
            try:
                db.add_transaction("income", 20000, "Salary", "2026-12-01")
                db.add_transaction("expense", 8000, "Food", "2026-12-05")
                db.add_recurring_bill("Internet", 3000, "Bills", 20)
                s = web_core.safe_to_spend(date(2026, 12, 14))
                self.assertEqual((s["left"], s["days"], s["per_day"]), (9000, 18, 500))
                db.pay_recurring_bill(db.list_recurring_bills()[0]["id"], "2026-12-14")
                self.assertEqual(web_core.safe_to_spend(date(2026, 12, 14))["left"], 9000)  # paying changes nothing
                db.add_transaction("expense", 10000, "Rent", "2026-12-14")
                s = web_core.safe_to_spend(date(2026, 12, 31))
                self.assertEqual((s["left"], s["days"], s["per_day"]), (-1000, 1, 0))
            finally:
                db.use_database(None)

    def test_goal_date(self) -> None:
        today = date(2026, 12, 13)
        self.assertEqual(web_core.goal_date(1000, 100, today), date(2026, 12, 23))
        self.assertEqual(web_core.goal_date(1001, 100, today), date(2026, 12, 24))  # part of a day counts
        self.assertEqual(web_core.goal_date(0, 100, today), today)
        self.assertIsNone(web_core.goal_date(1_000_000, 10, today))
        self.assertIsNone(web_core.goal_date(100, 0, today))

    def test_pages(self) -> None:
        rows, total, page = db.page_transactions(page=1, per_page=10)
        self.assertEqual((len(rows), total, page, rows[0]["tx_date"]), (10, 29, 1, "2026-12-31"))
        rows, _, page = db.page_transactions(page=99, per_page=10)  # past the end
        self.assertEqual((len(rows), page), (9, 3))
        rows, total, _ = db.page_transactions(tx_type="expense", category=" food ", keyword="LUN")
        self.assertEqual(total, 28)

    def test_month_filter_and_totals(self) -> None:
        self.assertEqual(len(db.list_filtered_transactions(month_prefix="2026-12")), 1)
        self.assertEqual(
            db.monthly_totals(),
            [{"month": "2026-11", "income": 0.0, "expense": 406.0},
             {"month": "2026-12", "income": 100.0, "expense": 0.0}],
        )

    def test_month_query_uses_an_index(self) -> None:
        where, params = db._build_tx_filter_sql(month_prefix="2026-11")
        conn = sqlite3.connect(self.path)
        plan = " ".join(str(r) for r in conn.execute("EXPLAIN QUERY PLAN SELECT * FROM transactions" + where, params))
        conn.close()
        self.assertIn("idx_tx", plan)


if __name__ == "__main__":
    unittest.main()