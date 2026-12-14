from datetime import date
from pathlib import Path
import os
import tempfile
import time
import unittest

import db
import demo_data
import web_core


class TestWebCore(unittest.TestCase):
    TODAY = date(2026, 12, 15)

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(db.use_database, None)
        self.folder = Path(self._tmp.name)

    def test_new_session_paths_are_unique(self) -> None:
        new_session_db_path = getattr(web_core, "new_session_db_path")
        a = new_session_db_path(self.folder)
        b = new_session_db_path(self.folder)
        self.assertNotEqual(a, b)
        self.assertEqual(a.parent, self.folder)

    def test_attach_session_seeds_once_then_reuses(self) -> None:
        path = self.folder / "s.db"
        attach_session = getattr(web_core, "attach_session")
        attach_session(path, today=self.TODAY)
        db.add_transaction("income", 1.0, "Extra", "2026-12-01", "mine")
        count = len(db.list_transactions())
        db.use_database(None)
        attach_session(path, today=self.TODAY)
        self.assertEqual(len(db.list_transactions()), count)  # not re-seeded

    def test_cleanup_removes_only_old_sessions(self) -> None:
        old = self.folder / "old.db"
        new = self.folder / "new.db"
        old.write_bytes(b"x")
        new.write_bytes(b"x")
        long_ago = time.time() - 10 * 3600
        os.utime(old, (long_ago, long_ago))
        cleanup_old_sessions = getattr(web_core, "cleanup_old_sessions")
        self.assertEqual(cleanup_old_sessions(folder=self.folder), 1)
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())

    def test_money_format(self) -> None:
        self.assertEqual(web_core.money(1234.5), "$1,234.50")
        self.assertEqual(web_core.money(-5, "KSh "), "-KSh 5.00")

    def test_months_and_totals(self) -> None:
        demo_data.new_demo_database(self.folder / "m.db", today=self.TODAY)
        self.assertEqual(web_core.available_months(), ["2026-12", "2026-11", "2026-10"])
        totals = web_core.monthly_totals(2)
        self.assertEqual([t["month"] for t in totals], ["2026-11", "2026-12"])
        self.assertGreater(totals[0]["income"], 0)

    def test_csv_round_trip_and_limits(self) -> None:
        demo_data.new_demo_database(self.folder / "c.db", today=self.TODAY)
        exported = web_core.export_csv_bytes(month_prefix="2026-11")
        self.assertTrue(exported.startswith(b"id,tx_type,amount"))
        before = len(db.list_transactions())
        result = web_core.import_csv_bytes(exported)
        self.assertEqual(result["skipped_count"], 0)
        self.assertEqual(len(db.list_transactions()), before + result["imported_count"])

        bad = b"Type,Amount,Category,Date\nexpense,abc,Food,2026-12-01\nexpense,5,Food,2026-12-02\n"
        result = web_core.import_csv_bytes(bad)
        self.assertEqual((result["imported_count"], result["skipped_count"]), (1, 1))
        self.assertEqual(result["errors"][0]["row"], 2)

        with self.assertRaises(ValueError):
            web_core.import_csv_bytes(b"x" * (web_core.MAX_UPLOAD_BYTES + 1))
        with self.assertRaises(ValueError):
            web_core.import_csv_bytes(b"Type,Amount\nexpense,5\n")


class TestStatement(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(db.use_database, None)
        db.use_database(Path(self._tmp.name) / "st.db")

    def test_statement_has_totals_and_transactions(self) -> None:
        db.add_transaction("income", 1000.0, "Salary", "2026-11-01", "Pay")
        db.add_transaction("expense", 250.5, "Food", "2026-11-03", "Lunch")
        page = web_core.build_statement_html("2026-11", "KSh ").decode()
        self.assertIn("account statement", page)
        self.assertIn("KSh 1,000.00", page)
        self.assertIn("-KSh 250.50", page)
        self.assertIn("Lunch", page)

    def test_statement_escapes_user_text(self) -> None:
        db.add_transaction("expense", 5.0, "<b>x</b>", "2026-11-03", "<script>alert(1)</script>")
        page = web_core.build_statement_html("2026-11").decode()
        self.assertNotIn("<script>alert", page)
        self.assertIn("&lt;script&gt;", page)

    def test_statement_escapes_currency_symbol(self) -> None:
        db.add_transaction("income", 5.0, "Pay", "2026-11-03", "x")
        page = web_core.build_statement_html("2026-11", "<i>").decode()
        self.assertNotIn("<i>5.00", page)
        self.assertIn("&lt;i&gt;5.00", page)

    def test_empty_month_still_builds(self) -> None:
        page = web_core.build_statement_html("2026-01").decode()
        self.assertIn("No transactions this month", page)


try:
    from streamlit.testing.v1 import AppTest
except ImportError:  # Streamlit is not installed: skip the page test
    AppTest = None


@unittest.skipIf(AppTest is None, "streamlit is not installed")
class TestAppPage(unittest.TestCase):
    def test_every_tab_renders_without_errors(self) -> None:
        assert AppTest is not None
        at = AppTest.from_file("app.py", default_timeout=30).run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        self.assertEqual(len(at.tabs), 8)
        self.assertGreaterEqual(len(at.metric), 7)


if __name__ == "__main__":
    unittest.main()