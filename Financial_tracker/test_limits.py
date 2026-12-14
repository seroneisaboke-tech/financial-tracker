import unittest

import db
import ratelimit
import web_core
from pathlib import Path
import tempfile


class TestRateLimit(unittest.TestCase):
    def setUp(self) -> None:
        ratelimit.reset()
        self.addCleanup(ratelimit.reset)

    def test_blocks_then_allows_again(self) -> None:
        for _ in range(3):
            ratelimit.check("a", 3, 60, now=100)
        with self.assertRaises(ValueError):
            ratelimit.check("a", 3, 60, now=130)
        ratelimit.check("b", 3, 60, now=130)  # other keys are unaffected
        ratelimit.check("a", 3, 60, now=161)


class TestNoDoubleSubmit(unittest.TestCase):
    def setUp(self) -> None:
        ratelimit.reset()
        self.addCleanup(ratelimit.reset)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(db.use_database, None)
        db.use_database(Path(tmp.name) / "d.db")

    def test_same_submission_saved_once(self) -> None:
        save = lambda: db.add_transaction("expense", 5, "Food", "2026-12-01")
        ratelimit.once("k", 10, save, "again", now=0)
        with self.assertRaises(ValueError):
            ratelimit.once("k", 10, save, "again", now=5)
        ratelimit.once("k", 10, save, "again", now=11)
        self.assertEqual(len(db.list_transactions()), 2)

    def test_failed_submission_can_be_retried(self) -> None:
        with self.assertRaises(ValueError):
            ratelimit.once("k", 10, lambda: db.set_budget("", 5), "again", now=0)
        ratelimit.once("k", 10, lambda: db.set_budget("Food", 5), "again", now=1)

    def test_bill_added_and_paid_once(self) -> None:
        bill = web_core.add_bill_once("Rent", 100, "Home", 1)
        with self.assertRaises(ValueError):
            web_core.add_bill_once(" rent ", 100, "Home", 1)
        web_core.pay_bill_once(bill, "2026-12-01")
        with self.assertRaises(ValueError):
            web_core.pay_bill_once(bill, "2026-12-02")
        web_core.pay_bill_once(bill, "2027-01-01")
        self.assertEqual(len(db.list_transactions()), 2)


class TestXssAndImportLimits(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(db.use_database, None)
        db.use_database(Path(tmp.name) / "x.db")

    def test_statement_escapes_scripts(self) -> None:
        evil = "<script>alert(1)</script>"
        db.add_transaction("expense", 5, evil, "2026-12-01", evil)
        page = web_core.build_statement_html("2026-12", "<b>").decode()
        self.assertNotIn("<script", page)
        self.assertNotIn("<b>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("Content-Security-Policy", page)

    def test_budget_overrun(self) -> None:
        db.set_budget("Food", 100)
        first = db.add_transaction("expense", 80, "Food", "2026-12-01")
        self.assertIsNone(web_core.budget_overrun("food", 20, "2026-12-02"))  # exactly at the limit
        over = web_core.budget_overrun(" FOOD ", 30, "2026-12-02")
        self.assertIsNotNone(over)
        assert over is not None
        self.assertEqual((over["total"], over["over"]), (110.0, 10.0))
        self.assertIsNone(web_core.budget_overrun("Food", 90, "2026-12-01", replacing_id=first))
        self.assertIsNone(web_core.budget_overrun("Travel", 500, "2026-12-02"))  # no budget set

    def test_row_limit_counts_old_mac_line_endings(self) -> None:
        data = b"Type,Amount,Category,Date\r" + b"expense,1,A,2026-12-01\r" * (web_core.MAX_IMPORT_ROWS + 1)
        with self.assertRaises(ValueError):
            web_core.import_csv_bytes(data)


if __name__ == "__main__":
    unittest.main()