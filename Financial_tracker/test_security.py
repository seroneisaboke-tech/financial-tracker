from pathlib import Path
from typing import cast
import tempfile
import unittest

import db
import web_core


class _Base(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(db.use_database, None)
        db.use_database(Path(self._tmp.name) / "sec.db")


class TestInputValidation(_Base):
    def test_bad_amounts_are_refused_everywhere(self) -> None:
        for bad in (float("nan"), float("inf"), float("-inf"), 1e308, db.MAX_AMOUNT * 2, 0, -5, "abc", None):
            with self.subTest(amount=bad):
                amount = cast(float, bad)
                with self.assertRaises(ValueError):
                    db.add_transaction("expense", amount, "Food", "2026-12-01", "")
                with self.assertRaises(ValueError):
                    db.set_budget("Food", amount)
                with self.assertRaises(ValueError):
                    db.add_recurring_bill("Rent", amount, "Home", 1)
                with self.assertRaises(ValueError):
                    db.set_savings_goal("Trip", amount)
        goal_id = db.set_savings_goal("Trip", 100)
        for bad in (float("nan"), float("inf"), db.MAX_AMOUNT * 2):
            with self.assertRaises(ValueError):
                db.contribute_to_goal(goal_id, bad)
        self.assertEqual(db.list_transactions(), [])
        self.assertEqual(db.get_summary()["balance"], 0)

    def test_largest_allowed_amount_still_works(self) -> None:
        db.add_transaction("income", db.MAX_AMOUNT, "Lottery", "2026-12-01", "")
        self.assertEqual(db.get_summary()["total_income"], db.MAX_AMOUNT)

    def test_text_length_limits(self) -> None:
        with self.assertRaises(ValueError):
            db.add_transaction("expense", 5, "c" * (db.MAX_NAME_LEN + 1), "2026-12-01", "")
        with self.assertRaises(ValueError):
            db.add_transaction("expense", 5, "Food", "2026-12-01", "n" * (db.MAX_NOTE_LEN + 1))
        with self.assertRaises(ValueError):
            db.add_recurring_bill("b" * 500, 5, "Home", 1)
        db.add_transaction("expense", 5, "c" * db.MAX_NAME_LEN, "2026-12-01", "n" * db.MAX_NOTE_LEN)

    def test_control_characters_are_removed(self) -> None:
        db.add_transaction("expense", 5, "Fo\x00od\x07", "2026-12-01", "line1\nline2")
        row = db.list_transactions()[0]
        self.assertNotIn("\x00", row["category"])
        self.assertNotIn("\n", row["note"])

    def test_sql_injection_text_is_stored_as_plain_text(self) -> None:
        evil = "x'); DROP TABLE transactions;--"
        db.add_transaction("expense", 5, evil, "2026-12-01", evil)
        self.assertEqual(db.list_transactions()[0]["category"], evil)
        self.assertEqual(len(db.search_transactions(evil)), 1)
        self.assertEqual(len(db.list_filtered_transactions(category=evil)), 1)
        self.assertEqual(len(db.list_transactions()), 1)  # table still exists and holds the row


class TestWebSafety(_Base):
    def test_markdown_escape_blocks_links_and_maths(self) -> None:
        text = web_core.md_escape("[click](http://evil) $5 and $6 *bold* <b>")
        for raw in ("[click]", "$5 and $6", "*bold*", "<b>"):
            self.assertNotIn(raw, text)
        self.assertIn("\\$5", text)

    def test_export_defuses_spreadsheet_formulas(self) -> None:
        db.add_transaction("expense", 5, "=HYPERLINK(1)", "2026-12-01", "@cmd")
        db.add_transaction("expense", 6, "Food", "2026-12-02", "lunch")
        csv_text = web_core.export_csv_bytes().decode()
        self.assertIn("'=HYPERLINK(1)", csv_text)
        self.assertIn("'@cmd", csv_text)
        self.assertIn(",lunch", csv_text)

    def test_import_refuses_binary_and_broken_files(self) -> None:
        with self.assertRaises(ValueError):
            web_core.import_csv_bytes(b"Type,Amount\x00,Category,Date\n")
        with self.assertRaises(ValueError):
            web_core.import_csv_bytes(b"Type,Amount,Category,Date\nexpense,5,F\xff\xfe,2026-12-01\n")
        too_many = b"Type,Amount,Category,Date\n" + b"expense,1,A,2026-12-01\n" * (web_core.MAX_IMPORT_ROWS + 1)
        with self.assertRaises(ValueError):
            web_core.import_csv_bytes(too_many)

    def test_import_skips_poisonous_rows(self) -> None:
        data = (
            b"Type,Amount,Category,Date,Note\n"
            b"expense,inf,A,2026-12-01,x\n"
            b"expense,nan,A,2026-12-01,x\n"
            b"expense,1e99,A,2026-12-01,x\n"
            b"expense,5,A,2026-12-01,ok\n"
        )
        result = web_core.import_csv_bytes(data)
        self.assertEqual((result["imported_count"], result["skipped_count"]), (1, 3))

    def test_item_limits(self) -> None:
        self.assertFalse(web_core.item_limit_reached("goal"))
        for i in range(web_core.MAX_ITEMS):
            db.set_savings_goal(f"Goal {i}", 10)
        self.assertTrue(web_core.item_limit_reached("goal"))


class TestMonthlyIncome(_Base):
    def test_adds_then_updates_one_entry(self) -> None:
        self.assertEqual(web_core.set_month_income("2026-12", 5000), "added")
        self.assertEqual(web_core.set_month_income("2026-12", 5200, "salary"), "updated")
        rows = db.list_filtered_transactions(tx_type="income", month_prefix="2026-12")
        self.assertEqual([(r["amount"], r["tx_date"]) for r in rows], [(5200.0, "2026-12-01")])

    def test_other_months_and_sources_are_untouched(self) -> None:
        web_core.set_month_income("2026-11", 4000)
        web_core.set_month_income("2026-12", 5000)
        web_core.set_month_income("2026-12", 700, "Freelance")
        web_core.set_month_income("2026-12", 5100)
        totals = {t["month"]: t["income"] for t in web_core.monthly_totals()}
        self.assertEqual(totals, {"2026-11": 4000.0, "2026-12": 5800.0})

    def test_ambiguous_month_is_not_guessed(self) -> None:
        db.add_transaction("income", 100, "Salary", "2026-12-01", "")
        db.add_transaction("income", 200, "Salary", "2026-12-15", "")
        with self.assertRaises(ValueError):
            web_core.set_month_income("2026-12", 999)
        self.assertEqual(sorted(r["amount"] for r in db.list_transactions()), [100.0, 200.0])

    def test_bad_amount_is_refused(self) -> None:
        for bad in (0, -1, float("inf")):
            with self.assertRaises(ValueError):
                web_core.set_month_income("2026-12", bad)


if __name__ == "__main__":
    unittest.main()