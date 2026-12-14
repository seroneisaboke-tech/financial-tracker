from contextlib import closing
import csv
from datetime import date
import gc
import io
from pathlib import Path
import sqlite3
import tempfile
from typing import Any, cast
import unittest
from unittest.mock import patch

import clean_test_data  # pyright: ignore[reportMissingImports]
import db
import main


def _db_attr(name: str) -> Any:
    return getattr(db, name)


def _set_db_attr(name: str, value: Any) -> None:
    setattr(db, name, value)


class TestFinanceTrackerDB(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dir = tempfile.TemporaryDirectory()
        self._orig_db_path = cast(Path, _db_attr("DB_PATH"))
        self._orig_backup_dir = cast(Path, _db_attr("DEFAULT_BACKUP_DIR"))
        test_db = Path(self._tmp_dir.name) / "test_tracker.db"
        test_backups = Path(self._tmp_dir.name) / "backups"
        _set_db_attr("DB_PATH", test_db)
        _set_db_attr("DEFAULT_BACKUP_DIR", test_backups)
        conn = sqlite3.connect(test_db)
        try:
            db.init_db(conn)
        finally:
            conn.close()

    def tearDown(self) -> None:
        _set_db_attr("DB_PATH", self._orig_db_path)
        _set_db_attr("DEFAULT_BACKUP_DIR", self._orig_backup_dir)
        gc.collect()
        self._tmp_dir.cleanup()

    def test_add_list_update_delete_and_duplicate_check(self) -> None:
        tx_id = db.add_transaction(
            "income", 10000.0, "Allowance", "2026-12-01", "Monthly"
        )
        rows = db.list_transactions()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], tx_id)
        self.assertEqual(rows[0]["amount"], 10000.0)

        matches = db.find_matching_transactions(
            "income", 10000.0, "allowance", "2026-12-01", "monthly"
        )
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["id"], tx_id)

        no_matches = db.find_matching_transactions(
            "income", 10000.0, "Allowance", "2026-12-01", "Different note"
        )
        self.assertEqual(no_matches, [])

        cancel_buf = io.StringIO()
        with (
            patch(
                "builtins.input",
                side_effect=[
                    "income",
                    "10000",
                    "Allowance",
                    "2026-12-01",
                    "Monthly",
                    "n",
                ],
            ),
            patch("sys.stdout", cancel_buf),
        ):
            main.handle_add()
        self.assertIn(
            "Warning: Found 1 matching transaction(s)", cancel_buf.getvalue()
        )
        self.assertIn("Transaction cancelled.", cancel_buf.getvalue())
        self.assertEqual(len(db.list_transactions()), 1)

        confirm_buf = io.StringIO()
        with (
            patch(
                "builtins.input",
                side_effect=[
                    "income",
                    "10000",
                    "Allowance",
                    "2026-12-01",
                    "Monthly",
                    "y",
                ],
            ),
            patch("sys.stdout", confirm_buf),
        ):
            main.handle_add()
        self.assertIn("Saved transaction #", confirm_buf.getvalue())
        self.assertEqual(len(db.list_transactions()), 2)

        updated = db.update_transaction(
            tx_id, "income", 12000.0, "Allowance", "2026-12-01", "Updated"
        )
        self.assertTrue(updated)
        updated_rows = {r["id"]: r for r in db.list_transactions()}
        self.assertEqual(updated_rows[tx_id]["amount"], 12000.0)

        deleted = db.delete_transaction(tx_id)
        self.assertTrue(deleted)
        self.assertEqual(len(db.list_transactions()), 1)

    def test_weekly_spending_breakdown_and_cli(self) -> None:
        db.add_transaction("income", 20000.0, "Allowance", "2026-12-01", "Stipend")
        db.add_transaction("expense", 1000.0, "Food", "2026-11-28", "W48 food")
        db.add_transaction("expense", 1500.0, "Food", "2026-12-01", "W49 food")
        db.add_transaction("expense", 800.0, "Transport", "2026-12-04", "W49 fare")

        w49_data = db.get_weekly_spending_breakdown(iso_week="2026-W49")
        self.assertEqual(w49_data["iso_week"], "2026-W49")
        self.assertEqual(w49_data["date_from"], "2026-11-30")
        self.assertEqual(w49_data["date_to"], "2026-12-06")
        self.assertEqual(w49_data["total_spent"], 2300.0)
        self.assertEqual(w49_data["tx_count"], 2)

        range_data = db.get_weekly_spending_breakdown(
            date_from="2026-11-28", date_to="2026-12-04"
        )
        self.assertIsNone(range_data["iso_week"])
        self.assertEqual(range_data["total_spent"], 3300.0)
        self.assertEqual(range_data["tx_count"], 3)
        range_weeks = cast(list[dict[str, Any]], range_data["weeks"])
        self.assertEqual(
            [w["iso_week"] for w in range_weeks], ["2026-W48", "2026-W49"]
        )

        show_buf = io.StringIO()
        with patch("sys.stdout", show_buf):
            main.show_weekly_breakdown(iso_week="2026-W49")
        show_out = show_buf.getvalue()
        self.assertIn(
            "=== Weekly Spending Breakdown (2026-W49: 2026-11-30 to 2026-12-06) ===",
            show_out,
        )
        self.assertIn("Total Expenses :   2,300.00 (2 entries)", show_out)

        cli_week_buf = io.StringIO()
        with patch("sys.stdout", cli_week_buf):
            main.main(["--week", "2026-W49"])
        self.assertIn("Week 2026-W49", cli_week_buf.getvalue())

        cli_weekly_range_buf = io.StringIO()
        with patch("sys.stdout", cli_weekly_range_buf):
            main.main(["--weekly", "--from", "2026-11-28", "--to", "2026-12-04"])
        cli_weekly_range_out = cli_weekly_range_buf.getvalue()
        self.assertIn("Week 2026-W48", cli_weekly_range_out)
        self.assertIn("Week 2026-W49", cli_weekly_range_out)

        with self.assertRaises(ValueError):
            db.get_weekly_spending_breakdown(iso_week="2026-54")
        with self.assertRaises(ValueError):
            db.get_weekly_spending_breakdown(
                date_from="2026-12-10", date_to="2026-12-01"
            )

    def test_budgets_and_cli(self) -> None:
        self.assertEqual(db.format_budget_chart("2026-12"), "No budgets set yet.")

        db.add_transaction("expense", 1200.0, "Food", "2026-12-02", "Groceries")
        db.add_transaction("expense", 400.0, "Transport", "2026-11-20", "Fare")

        db.set_budget("Food", 1000.0)
        db.set_budget("Transport", 500.0)
        db.set_budget("Food", 1500.0)

        statuses = db.get_budget_status("2026-12")
        by_cat = {str(s["category"]): s for s in statuses}
        self.assertEqual(by_cat["Food"]["spent"], 1200.0)
        self.assertEqual(by_cat["Food"]["monthly_limit"], 1500.0)
        self.assertEqual(by_cat["Food"]["remaining"], 300.0)
        self.assertFalse(by_cat["Food"]["over_budget"])

        self.assertEqual(by_cat["Transport"]["spent"], 0.0)
        self.assertEqual(by_cat["Transport"]["remaining"], 500.0)

        ranged_statuses = db.get_budget_status(
            date_from="2026-11-20", date_to="2026-12-02"
        )
        by_cat_range = {str(s["category"]): s for s in ranged_statuses}
        self.assertEqual(by_cat_range["Transport"]["spent"], 400.0)
        self.assertEqual(by_cat_range["Transport"]["remaining"], 100.0)

        chart = db.format_budget_chart("2026-12", max_width=10)
        self.assertIn("Food", chart)
        self.assertIn("Cap   :", chart)
        self.assertIn("Spent :", chart)

        cli_buf = io.StringIO()
        with patch("sys.stdout", cli_buf):
            main.main(["--budgets", "--month", "2026-12"])
        cli_out = cli_buf.getvalue()
        self.assertIn("=== Monthly Budget Status (2026-12) ===", cli_out)
        self.assertIn("Food", cli_out)

        with self.assertRaises(ValueError):
            db.set_budget("Food", 0.0)
        with self.assertRaises(ValueError):
            db.set_budget("   ", 500.0)

    def test_recurring_bills_and_reminders(self) -> None:
        b1 = db.add_recurring_bill("Internet", 3000.0, "Utilities", 1, "Fiber plan")
        b2 = db.add_recurring_bill("Water", 900.0, "Utilities", 2, "Monthly bill")
        b3 = db.add_recurring_bill("Rent", 15000.0, "Housing", 31, "Apartment")

        bills = db.list_recurring_bills()
        self.assertEqual(len(bills), 3)

        updated_ok = db.update_recurring_bill(
            b2, "Water Bill", 1100.0, "Utilities", 5, "Updated day"
        )
        self.assertTrue(updated_ok)
        self.assertFalse(
            db.update_recurring_bill(9999, "Ghost", 500.0, "Utilities", 5, "")
        )
        edited_bill = next(b for b in db.list_recurring_bills() if b["id"] == b2)
        self.assertEqual(edited_bill["name"], "Water Bill")
        self.assertEqual(edited_bill["amount"], 1100.0)
        self.assertEqual(edited_bill["due_day"], 5)
        self.assertEqual(edited_bill["note"], "Updated day")

        edit_cli_buf = io.StringIO()
        with (
            patch(
                "builtins.input",
                side_effect=[
                    "5",
                    str(b2),
                    "Water Utility",
                    "1250",
                    "Utilities",
                    "7",
                    "Auto pay",
                ],
            ),
            patch("sys.stdout", edit_cli_buf),
        ):
            main.handle_recurring_bills()
        self.assertIn(
            f"Updated recurring bill #{b2}.", edit_cli_buf.getvalue()
        )
        edited_after_cli = next(
            b for b in db.list_recurring_bills() if b["id"] == b2
        )
        self.assertEqual(edited_after_cli["name"], "Water Utility")
        self.assertEqual(edited_after_cli["amount"], 1250.0)
        self.assertEqual(edited_after_cli["due_day"], 7)

        reminders = db.get_bill_reminders(
            month_prefix="2026-12",
            reference_date=date(2026, 12, 2),
            upcoming_days=5,
        )
        by_name = {str(r["name"]): r for r in reminders}
        self.assertEqual(by_name["Internet"]["status"], "OVERDUE")
        self.assertEqual(by_name["Water Utility"]["status"], "DUE SOON")
        self.assertEqual(by_name["Rent"]["due_date"], "2026-12-31")
        self.assertEqual(by_name["Internet"]["payment_status"], "UNPAID")

        feb_reminders = db.get_bill_reminders(
            month_prefix="2026-02",
            reference_date=date(2026, 2, 1),
        )
        feb_by_name = {str(r["name"]): r for r in feb_reminders}
        self.assertEqual(feb_by_name["Rent"]["due_date"], "2026-02-28")

        tx_id = db.pay_recurring_bill(b1, tx_date="2026-12-01")
        tx_map = {t["id"]: t for t in db.list_transactions()}
        self.assertEqual(tx_map[tx_id]["tx_type"], "expense")
        self.assertEqual(tx_map[tx_id]["amount"], 3000.0)
        self.assertEqual(tx_map[tx_id]["category"], "Utilities")
        self.assertEqual(tx_map[tx_id]["note"], "Bill: Internet (Fiber plan)")

        paid_map = {
            str(r["name"]): r for r in db.get_bill_reminders(month_prefix="2026-12")
        }
        self.assertTrue(paid_map["Internet"]["is_paid"])
        self.assertEqual(paid_map["Internet"]["payment_status"], "PAID")
        self.assertFalse(paid_map["Water Utility"]["is_paid"])

        cli_buf = io.StringIO()
        with patch("sys.stdout", cli_buf):
            main.main(["--reminders", "--month", "2026-12"])
        self.assertIn("=== Bill Reminders (2026-12) ===", cli_buf.getvalue())
        self.assertIn("Internet", cli_buf.getvalue())

        self.assertTrue(db.delete_recurring_bill(b2))
        self.assertFalse(db.delete_recurring_bill(9999))
        self.assertEqual(len(db.list_recurring_bills()), 2)
        self.assertIn(b3, [b["id"] for b in db.list_recurring_bills()])

        with self.assertRaises(ValueError):
            db.add_recurring_bill("Rent", 15000.0, "Housing", 32)
        with self.assertRaises(ValueError):
            db.update_recurring_bill(b1, "Internet", 0.0, "Utilities", 1)
        with self.assertRaises(ValueError):
            db.pay_recurring_bill(9999)

    def test_savings_goals_and_cli(self) -> None:
        self.assertEqual(db.get_savings_goals(), [])
        self.assertEqual(
            main.format_goal_progress_bar(0.0, width=10), "[" + "-" * 10 + "]"
        )
        self.assertEqual(
            main.format_goal_progress_bar(50.0, width=10),
            "[" + "#" * 5 + "-" * 5 + "]",
        )
        self.assertEqual(
            main.format_goal_progress_bar(125.0, width=10), "[" + "#" * 10 + "]"
        )

        goal_id = db.set_savings_goal("Emergency Fund", 10000.0)
        laptop_id = db.set_savings_goal("Laptop", 5000.0)
        goals = db.get_savings_goals()
        self.assertEqual(len(goals), 2)
        self.assertEqual(goals[0]["id"], goal_id)
        self.assertEqual(goals[0]["saved_amount"], 0.0)
        self.assertEqual(goals[0]["remaining"], 10000.0)
        self.assertFalse(goals[0]["completed"])

        partial = db.contribute_to_goal(
            goal_id, 2500.0, tx_date="2026-11-20", log_transaction=False
        )
        self.assertEqual(partial["saved_amount"], 2500.0)
        self.assertEqual(partial["remaining"], 7500.0)
        self.assertAlmostEqual(cast(float, partial["pct_complete"]), 25.0)
        self.assertEqual(db.list_transactions(), [])

        completed = db.contribute_to_goal(
            goal_id, 8000.0, tx_date="2026-12-02", log_transaction=True
        )
        self.assertEqual(completed["saved_amount"], 10500.0)
        self.assertEqual(completed["remaining"], 0.0)
        self.assertTrue(completed["completed"])

        db.contribute_to_goal(
            laptop_id, 1500.0, tx_date="2026-11-25", log_transaction=True
        )
        db.add_transaction("expense", 500.0, "Savings", "2026-12-03", "Manual entry")

        txs = db.list_transactions()
        self.assertEqual(len(txs), 3)
        self.assertEqual(txs[0]["category"], "Savings")
        self.assertEqual(txs[0]["amount"], 1500.0)

        all_contribs = db.get_savings_contributions()
        # Every contribution is listed, including the one made with
        # log_transaction=False, so the list reconciles with the goals' saved totals.
        self.assertEqual(all_contribs["tx_count"], 3)
        self.assertEqual(all_contribs["total_contributed"], 12000.0)
        contrib_rows = cast(list[dict[str, Any]], all_contribs["contributions"])
        self.assertEqual(
            [c["goal_name"] for c in contrib_rows],
            ["Emergency Fund", "Laptop", "Emergency Fund"],
        )

        dec_contribs = db.get_savings_contributions(month_prefix="2026-12")
        self.assertEqual(dec_contribs["tx_count"], 1)
        self.assertEqual(dec_contribs["total_contributed"], 8000.0)

        range_contribs = db.get_savings_contributions(
            date_from="2026-11-25", date_to="2026-12-02"
        )
        self.assertEqual(range_contribs["tx_count"], 2)
        self.assertEqual(range_contribs["total_contributed"], 9500.0)

        cli_buf = io.StringIO()
        with patch("sys.stdout", cli_buf):
            main.main(["--goals"])
        out = cli_buf.getvalue()
        self.assertIn("=== Savings Goals ===", out)
        self.assertIn("Emergency Fund", out)
        self.assertIn("[GOAL REACHED]", out)

        delete_goal_fn = _db_attr("delete_savings_goal")
        self.assertTrue(delete_goal_fn(goal_id))
        self.assertTrue(delete_goal_fn(laptop_id))
        self.assertFalse(delete_goal_fn(9999))
        self.assertEqual(db.get_savings_goals(), [])

        with self.assertRaises(ValueError):
            db.set_savings_goal("   ", 5000.0)
        with self.assertRaises(ValueError):
            db.set_savings_goal("Laptop", 0.0)
        with self.assertRaises(ValueError):
            db.contribute_to_goal(9999, 500.0)
        with self.assertRaises(ValueError):
            db.get_savings_contributions(month_prefix="2026-99")

    def test_cli_contributions_flag_and_filters(self) -> None:
        emergency_id = db.set_savings_goal("Emergency Fund", 10000.0)
        laptop_id = db.set_savings_goal("Laptop", 5000.0)

        db.contribute_to_goal(
            laptop_id, 1500.0, tx_date="2026-11-25", log_transaction=True
        )
        db.contribute_to_goal(
            emergency_id, 8000.0, tx_date="2026-12-02", log_transaction=True
        )
        db.add_transaction("expense", 500.0, "Savings", "2026-12-03", "Manual entry")

        all_buf = io.StringIO()
        with patch("sys.stdout", all_buf):
            exit_code = main.main(["--contributions"])
        all_out = all_buf.getvalue()
        self.assertEqual(exit_code, 0)
        self.assertIn("=== Savings Contributions (All Dates) ===", all_out)
        self.assertIn("Total Contributed :   9,500.00 (2 entries)", all_out)
        self.assertIn("Laptop", all_out)
        self.assertIn("Emergency Fund", all_out)
        self.assertNotIn("Manual entry", all_out)

        month_buf = io.StringIO()
        with patch("sys.stdout", month_buf):
            exit_code = main.main(["--contributions", "--month", "2026-12"])
        month_out = month_buf.getvalue()
        self.assertEqual(exit_code, 0)
        self.assertIn("=== Savings Contributions (2026-12) ===", month_out)
        self.assertIn("Total Contributed :   8,000.00 (1 entries)", month_out)
        self.assertIn("Emergency Fund", month_out)
        self.assertNotIn("Laptop", month_out)

        range_buf = io.StringIO()
        with patch("sys.stdout", range_buf):
            exit_code = main.main(
                [
                    "--contributions",
                    "--from",
                    "2026-11-25",
                    "--to",
                    "2026-12-02",
                ]
            )
        range_out = range_buf.getvalue()
        self.assertEqual(exit_code, 0)
        self.assertIn(
            "=== Savings Contributions (2026-11-25 to 2026-12-02) ===", range_out
        )
        self.assertIn("Total Contributed :   9,500.00 (2 entries)", range_out)

        bad_month_buf = io.StringIO()
        with patch("sys.stdout", bad_month_buf):
            bad_code = main.main(["--contributions", "--month", "2026-99"])
        self.assertEqual(bad_code, 1)
        self.assertIn("Error:", bad_month_buf.getvalue())

    def test_interactive_menu_option_20_savings_contributions(self) -> None:
        emergency_id = db.set_savings_goal("Emergency Fund", 10000.0)
        laptop_id = db.set_savings_goal("Laptop", 5000.0)

        db.contribute_to_goal(
            laptop_id, 1500.0, tx_date="2026-11-25", log_transaction=True
        )
        db.contribute_to_goal(
            emergency_id, 8000.0, tx_date="2026-12-02", log_transaction=True
        )

        menu_buf = io.StringIO()
        with (
            patch("builtins.input", side_effect=["20", "2026-12", "0"]),
            patch("sys.stdout", menu_buf),
        ):
            main.interactive_loop()

        out = menu_buf.getvalue()
        self.assertIn("20. View savings contributions", out)
        self.assertIn("=== Savings Contributions (2026-12) ===", out)
        self.assertIn("Total Contributed :   8,000.00 (1 entries)", out)
        self.assertIn("Emergency Fund", out)
        self.assertNotIn("Laptop", out)
        self.assertIn("Goodbye.", out)

    def test_invalid_date_ranges_and_iso_weeks(self) -> None:
        reversed_buf = io.StringIO()
        with patch("sys.stdout", reversed_buf):
            code = main.main(
                ["--report", "--from", "2026-12-10", "--to", "2026-12-01"]
            )
        self.assertEqual(code, 1)
        self.assertIn("Error:", reversed_buf.getvalue())

        bad_date_buf = io.StringIO()
        with patch("sys.stdout", bad_date_buf):
            code = main.main(["--summary", "--from", "2026-02-30"])
        self.assertEqual(code, 1)
        self.assertIn("Error:", bad_date_buf.getvalue())

        bad_month_buf = io.StringIO()
        with patch("sys.stdout", bad_month_buf):
            code = main.main(["--budgets", "--month", "2026-13"])
        self.assertEqual(code, 1)
        self.assertIn("Error:", bad_month_buf.getvalue())

        bad_week_buf = io.StringIO()
        with patch("sys.stdout", bad_week_buf):
            code = main.main(["--week", "2026-W54"])
        self.assertEqual(code, 1)
        self.assertIn("Error:", bad_week_buf.getvalue())

        with self.assertRaises(ValueError):
            main.validate_date_range_input("2026-12-05", "2026-12-01")
        with self.assertRaises(ValueError):
            main.validate_iso_week_input("invalid-week")
        with self.assertRaises(ValueError):
            main.validate_month_input("2026-00")

    def test_net_worth_summary_and_cli(self) -> None:
        g1 = db.set_savings_goal("Emergency Fund", 10000.0)
        g2 = db.set_savings_goal("Laptop", 5000.0)
        db.contribute_to_goal(g1, 3000.0, log_transaction=False)
        db.contribute_to_goal(g2, 1500.0, log_transaction=False)
        db.add_transaction("income", 12000.0, "Allowance", "2026-12-01", "Stipend")
        db.add_transaction("expense", 2500.0, "Food", "2026-12-02", "Groceries")

        nw = cast(dict[str, Any], _db_attr("get_net_worth_summary")())
        self.assertEqual(nw["cash_balance"], 9500.0)
        self.assertEqual(nw["total_savings_goals"], 4500.0)
        self.assertEqual(nw["total_goal_targets"], 15000.0)
        self.assertEqual(nw["goal_count"], 2)
        self.assertEqual(nw["net_worth"], 14000.0)

        cli_buf = io.StringIO()
        with patch("sys.stdout", cli_buf):
            main.main(["--net-worth"])
        out = cli_buf.getvalue()
        self.assertIn("=== Net Worth Summary ===", out)
        self.assertIn("Net Balance    :   9,500.00", out)
        self.assertIn("Savings Goals  :   4,500.00", out)
        self.assertIn("Combined Total :  14,000.00", out)

    def test_csv_import_and_export(self) -> None:
        import_fn = _db_attr("import_transactions_from_csv")
        export_fn = _db_attr("export_transactions_to_csv")

        with self.assertRaises(FileNotFoundError):
            import_fn(Path(self._tmp_dir.name) / "missing.csv")

        empty_csv = Path(self._tmp_dir.name) / "empty.csv"
        empty_csv.write_text("", encoding="utf-8")
        with self.assertRaises(ValueError):
            import_fn(empty_csv)

        bad_header_csv = Path(self._tmp_dir.name) / "bad_header.csv"
        bad_header_csv.write_text(
            "type,amount,category\nexpense,100,Food\n", encoding="utf-8"
        )
        with self.assertRaises(ValueError):
            import_fn(bad_header_csv)

        import_csv = Path(self._tmp_dir.name) / "import.csv"
        with import_csv.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["Type", "Amount", "Category", "Note", "Date"])
            writer.writerow(
                ["income", "15000", "Allowance", "Dec stipend", "2026-12-01"]
            )
            writer.writerow(["expense", "2500.50", "Food", "Groceries", "2026-12-02"])
            writer.writerow(["expense", "800", "Food", "Dinner", "2026-12-04"])
            writer.writerow(["invalid", "500", "Food", "Bad type", "2026-12-02"])
            writer.writerow(["expense", "-50", "Food", "Negative", "2026-12-02"])
            writer.writerow(["expense", "300", "   ", "Blank cat", "2026-12-02"])
            writer.writerow(["expense", "300", "Food", "Bad date", "02-12-2026"])

        res = cast(dict[str, Any], import_fn(import_csv))
        self.assertEqual(res["imported_count"], 3)
        self.assertEqual(res["skipped_count"], 4)
        errors = cast(list[dict[str, Any]], res["errors"])
        self.assertEqual([e["row"] for e in errors], [5, 6, 7, 8])

        filtered_export = Path(self._tmp_dir.name) / "food_dec04.csv"
        export_fn(
            filtered_export,
            tx_type="expense",
            category="Food",
            date_from="2026-12-04",
            date_to="2026-12-04",
        )
        with filtered_export.open("r", encoding="utf-8") as handle:
            exported_rows = list(csv.DictReader(handle))
        self.assertEqual([r["note"] for r in exported_rows], ["Dinner"])

        cli_export = Path(self._tmp_dir.name) / "cli_export.csv"
        cli_buf = io.StringIO()
        with patch("sys.stdout", cli_buf):
            main.main(
                [
                    "--export-csv",
                    str(cli_export),
                    "--type",
                    "expense",
                    "--category",
                    "Food",
                    "--month",
                    "2026-12",
                ]
            )
        self.assertIn(
            f"Exported 2 transaction(s) to {cli_export}.", cli_buf.getvalue()
        )
        with cli_export.open("r", encoding="utf-8") as handle:
            cli_rows = list(csv.DictReader(handle))
        self.assertEqual([r["note"] for r in cli_rows], ["Groceries", "Dinner"])

    def test_monthly_and_period_report_edge_cases(self) -> None:
        empty_report = db.get_monthly_report("2026-12")
        self.assertEqual(empty_report["tx_count"], 0)
        self.assertEqual(empty_report["income"], 0.0)
        self.assertEqual(empty_report["expense"], 0.0)
        self.assertEqual(empty_report["net_savings"], 0.0)
        self.assertEqual(empty_report["savings_rate"], 0.0)
        self.assertEqual(empty_report["categories"], [])

        db.add_transaction("expense", 1200.0, "Food", "2026-11-05", "Zero-income month")
        zero_inc = db.get_monthly_report("2026-11")
        self.assertEqual(zero_inc["income"], 0.0)
        self.assertEqual(zero_inc["expense"], 1200.0)
        self.assertEqual(zero_inc["net_savings"], -1200.0)
        self.assertEqual(zero_inc["savings_rate"], 0.0)

        db.add_transaction("income", 5000.0, "Salary", "2026-12-01", "Income")
        db.add_transaction("expense", 1500.0, "Food", "2026-12-02", "Groceries")
        db.add_transaction("expense", 500.0, "Transport", "2026-12-03", "Bus")

        period = db.get_period_report(date_from="2026-12-01", date_to="2026-12-03")
        self.assertEqual(period["tx_count"], 3)
        self.assertEqual(period["income"], 5000.0)
        self.assertEqual(period["expense"], 2000.0)
        self.assertEqual(period["net_savings"], 3000.0)
        self.assertAlmostEqual(cast(float, period["savings_rate"]), 60.0)
        cats = cast(list[dict[str, Any]], period["categories"])
        self.assertEqual([c["category"] for c in cats], ["Food", "Transport"])

        rep_buf = io.StringIO()
        with patch("sys.stdout", rep_buf):
            main.main(
                ["--report", "--from", "2026-12-01", "--to", "2026-12-03"]
            )
        rep_out = rep_buf.getvalue()
        self.assertIn("=== Period Report (2026-12-01 to 2026-12-03) ===", rep_out)
        self.assertIn("Net Savings  :   3,000.00", rep_out)

        with self.assertRaises(ValueError):
            db.get_monthly_report("2026-13")
        with self.assertRaises(ValueError):
            db.get_period_report(date_from="2026-12-10", date_to="2026-12-01")

    def test_category_spending_trend_edge_cases(self) -> None:
        self.assertEqual(db.get_category_spending_trend("Food", months=3), [])
        self.assertEqual(
            db.format_category_trend_chart("Food", months=3),
            "No spending trend data available.",
        )

        db.add_transaction("expense", 500.0, "Food", "2026-08-10", "Aug")
        single_trend = db.get_category_spending_trend("food", months=6)
        self.assertEqual(len(single_trend), 1)
        self.assertEqual(single_trend[0]["month"], "2026-08")
        self.assertIsNone(single_trend[0]["delta_amount"])
        self.assertIsNone(single_trend[0]["delta_pct"])

        db.add_transaction("expense", 750.0, "Food", "2026-09-10", "Sep")
        db.add_transaction("expense", 600.0, "Food", "2026-10-10", "Oct")
        db.add_transaction("expense", 900.0, "Food", "2026-11-10", "Nov")
        db.add_transaction("expense", 1200.0, "Food", "2026-12-02", "Dec")

        sliced = db.get_category_spending_trend("Food", months=3)
        self.assertEqual(
            [item["month"] for item in sliced], ["2026-10", "2026-11", "2026-12"]
        )
        self.assertIsNone(sliced[0]["delta_amount"])
        self.assertEqual(sliced[1]["delta_amount"], 300.0)
        self.assertAlmostEqual(cast(float, sliced[1]["delta_pct"]), 50.0)
        self.assertEqual(sliced[2]["delta_amount"], 300.0)
        self.assertAlmostEqual(
            cast(float, sliced[2]["delta_pct"]), 33.33333333333333
        )

        trend_buf = io.StringIO()
        with patch("sys.stdout", trend_buf):
            main.main(["--trend", "--category", "Food", "--months", "3"])
        trend_out = trend_buf.getvalue()
        self.assertIn("=== Spending Trend (Food - Last 3 Months) ===", trend_out)
        self.assertIn("baseline", trend_out)
        self.assertIn("--- Trend Chart ---", trend_out)

        with self.assertRaises(ValueError):
            db.get_category_spending_trend("Food", months=0)

    def test_backup_and_restore_round_trip_and_errors(self) -> None:
        backup_fn = _db_attr("backup_database")
        list_backups_fn = _db_attr("list_backups")
        restore_fn = _db_attr("restore_database")

        backup_dir = Path(self._tmp_dir.name) / "custom_backups"
        empty_dir = Path(self._tmp_dir.name) / "empty_backups"
        empty_dir.mkdir(parents=True, exist_ok=True)
        self.assertEqual(list_backups_fn(empty_dir), [])

        db.add_transaction("income", 8000.0, "Salary", "2026-12-01", "Initial")
        b1_path = cast(Path, backup_fn(backup_dir=backup_dir))
        b2_path = cast(Path, backup_fn(backup_dir=backup_dir))
        self.assertTrue(b1_path.exists())
        self.assertTrue(b2_path.exists())

        listed = cast(list[Path], list_backups_fn(backup_dir=backup_dir))
        self.assertEqual(listed, sorted([b1_path, b2_path], key=lambda p: p.name))

        db.add_transaction("expense", 4500.0, "Rent", "2026-12-02", "Extra tx")
        self.assertEqual(len(db.list_transactions()), 2)

        restored_path = cast(
            Path, restore_fn(b1_path.name, backup_dir=backup_dir)
        )
        self.assertEqual(restored_path, cast(Path, _db_attr("DB_PATH")))
        restored_txs = db.list_transactions()
        self.assertEqual(len(restored_txs), 1)
        self.assertEqual(restored_txs[0]["note"], "Initial")

        with self.assertRaises(FileNotFoundError):
            restore_fn("nonexistent_backup.db", backup_dir=backup_dir)

    def test_interactive_update_delete_budget_and_bulk_handlers(self) -> None:
        tx1 = db.add_transaction("expense", 500.0, "Snacks", "2026-12-01", "Chips")
        tx2 = db.add_transaction("expense", 700.0, "Snacks", "2026-12-02", "Soda")

        bad_id_buf = io.StringIO()
        with (
            patch("builtins.input", side_effect=["abc"]),
            patch("sys.stdout", bad_id_buf),
        ):
            main.handle_update()
        self.assertIn("Invalid ID.", bad_id_buf.getvalue())

        missing_upd_buf = io.StringIO()
        with (
            patch(
                "builtins.input",
                side_effect=["9999", "expense", "600", "Food", "2026-12-01", "Lunch"],
            ),
            patch("sys.stdout", missing_upd_buf),
        ):
            main.handle_update()
        self.assertIn("Transaction #9999 not found.", missing_upd_buf.getvalue())

        upd_buf = io.StringIO()
        with (
            patch(
                "builtins.input",
                side_effect=[str(tx1), "expense", "650", "Food", "2026-12-01", "Lunch"],
            ),
            patch("sys.stdout", upd_buf),
        ):
            main.handle_update()
        self.assertIn(f"Updated transaction #{tx1}.", upd_buf.getvalue())
        tx1_row = {r["id"]: r for r in db.list_transactions()}[tx1]
        self.assertEqual(tx1_row["amount"], 650.0)
        self.assertEqual(tx1_row["category"], "Food")

        del_bad_buf = io.StringIO()
        with (
            patch("builtins.input", side_effect=["not_an_id"]),
            patch("sys.stdout", del_bad_buf),
        ):
            main.handle_delete()
        self.assertIn("Invalid ID.", del_bad_buf.getvalue())

        del_ok_buf = io.StringIO()
        with (
            patch("builtins.input", side_effect=[str(tx2)]),
            patch("sys.stdout", del_ok_buf),
        ):
            main.handle_delete()
        self.assertIn(f"Deleted transaction #{tx2}.", del_ok_buf.getvalue())

        del_miss_buf = io.StringIO()
        with (
            patch("builtins.input", side_effect=[str(tx2)]),
            patch("sys.stdout", del_miss_buf),
        ):
            main.handle_delete()
        self.assertIn(f"Transaction #{tx2} not found.", del_miss_buf.getvalue())

        b_bad_amt = io.StringIO()
        with (
            patch("builtins.input", side_effect=["Food", "abc"]),
            patch("sys.stdout", b_bad_amt),
        ):
            main.handle_set_budget()
        self.assertIn("Invalid amount.", b_bad_amt.getvalue())

        b_err = io.StringIO()
        with (
            patch("builtins.input", side_effect=["Food", "0"]),
            patch("sys.stdout", b_err),
        ):
            main.handle_set_budget()
        self.assertIn("Error:", b_err.getvalue())

        b_ok = io.StringIO()
        with (
            patch("builtins.input", side_effect=["Food", "2500"]),
            patch("sys.stdout", b_ok),
        ):
            main.handle_set_budget()
        self.assertIn("Saved budget for 'Food': 2,500.00.", b_ok.getvalue())

        db.add_transaction("expense", 400.0, "Misc", "2026-12-03", "Item A")
        db.add_transaction("expense", 450.0, "Misc", "2026-12-03", "Item B")

        reassign_buf = io.StringIO()
        with (
            patch(
                "builtins.input",
                side_effect=[
                    "2",
                    "expense",
                    "Misc",
                    "2026-12",
                    "",
                    "",
                    "Utilities",
                    "y",
                ],
            ),
            patch("sys.stdout", reassign_buf),
        ):
            main.handle_bulk_actions()
        self.assertIn(
            "Reassigned 2 transaction(s) to 'Utilities'.", reassign_buf.getvalue()
        )

        delete_bulk_buf = io.StringIO()
        with (
            patch(
                "builtins.input",
                side_effect=[
                    "1",
                    "expense",
                    "Utilities",
                    "2026-12",
                    "",
                    "",
                    "y",
                ],
            ),
            patch("sys.stdout", delete_bulk_buf),
        ):
            main.handle_bulk_actions()
        self.assertIn("Deleted 2 transaction(s)", delete_bulk_buf.getvalue())

    def test_cli_exclude_savings_flag_across_views(self) -> None:
        goal_id = db.set_savings_goal("Emergency Fund", 10000.0)
        db.add_transaction("income", 10000.0, "Allowance", "2026-12-01", "Monthly")
        db.add_transaction("expense", 1500.0, "Food", "2026-12-02", "Groceries")
        db.contribute_to_goal(
            goal_id, 2000.0, tx_date="2026-12-03", log_transaction=True
        )

        inc_buf = io.StringIO()
        with patch("sys.stdout", inc_buf):
            main.main(["--summary"])
        self.assertIn("Total Expenses :   3,500.00", inc_buf.getvalue())

        excl_buf = io.StringIO()
        with patch("sys.stdout", excl_buf):
            main.main(["--summary", "--exclude-savings"])
        excl_out = excl_buf.getvalue()
        self.assertIn("Total Expenses :   1,500.00", excl_out)
        self.assertNotIn("Savings              |", excl_out)

        rep_buf = io.StringIO()
        with patch("sys.stdout", rep_buf):
            main.main(["--report", "--month", "2026-12", "--exclude-savings"])
        rep_out = rep_buf.getvalue()
        self.assertIn("Expenses     :   1,500.00", rep_out)
        self.assertIn("Net Savings  :   8,500.00", rep_out)

        wk_buf = io.StringIO()
        with patch("sys.stdout", wk_buf):
            main.main(["--week", "2026-W49", "--exclude-savings"])
        wk_out = wk_buf.getvalue()
        self.assertIn("Total Expenses :   1,500.00 (1 entries)", wk_out)
        self.assertNotIn("Savings              |", wk_out)

        trend_buf = io.StringIO()
        with patch("sys.stdout", trend_buf):
            main.main(["--trend", "--months", "3", "--exclude-savings"])
        trend_out = trend_buf.getvalue()
        self.assertIn("2026-12    |     1,500.00 |       1 |", trend_out)

    def test_connections_are_closed_after_every_call(self) -> None:
        opened: list[sqlite3.Connection] = []
        real_connect = db._connect

        def tracking_connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
            conn = real_connect(*args, **kwargs)
            opened.append(conn)
            return conn

        with patch.object(db, "_connect", tracking_connect):
            tx_id = db.add_transaction("expense", 100.0, "Food", "2026-12-01", "Lunch")
            db.list_transactions()
            db.get_summary()
            db.update_transaction(
                tx_id, "expense", 120.0, "Food", "2026-12-01", "Lunch"
            )
            goal_id = db.set_savings_goal("Laptop", 5000.0)
            db.contribute_to_goal(goal_id, 100.0, tx_date="2026-12-02")
            db.delete_transaction(tx_id)

        self.assertGreater(len(opened), 5)
        for conn in opened:
            with self.assertRaises(sqlite3.ProgrammingError):
                conn.execute("SELECT 1")

    def test_session_rolls_back_and_closes_on_error(self) -> None:
        conn: sqlite3.Connection | None = None
        with self.assertRaises(RuntimeError):
            with db._session() as session_conn:
                conn = session_conn
                conn.execute(
                    "INSERT INTO budgets (category, monthly_limit) VALUES ('Temp', 10)"
                )
                raise RuntimeError("boom")
        self.assertIsNotNone(conn)
        with self.assertRaises(sqlite3.ProgrammingError):
            assert conn is not None
            conn.execute("SELECT 1")
        self.assertEqual(db.get_budget_status("2026-12"), [])

    def test_bill_paid_matching_is_strict(self) -> None:
        db.add_recurring_bill("Gas", 1000.0, "Utilities", 5)
        db.add_recurring_bill("Rent", 15000.0, "Housing", 1)
        db.add_transaction(
            "expense", 1000.0, "Utilities", "2026-12-03", "Gasoline for the car"
        )
        db.add_transaction(
            "expense", 1000.0, "Transport", "2026-12-03", "Gas for the stove"
        )

        def by_name() -> dict[str, dict[str, Any]]:
            reminders = db.get_bill_reminders(
                month_prefix="2026-12", reference_date=date(2026, 12, 2)
            )
            return {str(r["name"]): r for r in reminders}

        # Wrong word ("Gasoline") and wrong category ("Transport"): still unpaid.
        self.assertFalse(by_name()["Gas"]["is_paid"])

        # Manual entry naming the bill as a whole word, same amount, same category
        # (case-insensitive) counts as paid.
        db.add_transaction("expense", 15000.0, "housing", "2026-12-01", "December RENT")
        self.assertTrue(by_name()["Rent"]["is_paid"])

        db.add_transaction("expense", 1000.0, "Utilities", "2026-12-04", "Gas")
        self.assertTrue(by_name()["Gas"]["is_paid"])

    def test_cli_transactions_flag_filters(self) -> None:
        db.add_transaction("income", 5000.0, "Salary", "2026-12-01", "Pay")
        db.add_transaction("expense", 300.0, "Food", "2026-12-02", "Lunch")
        db.add_transaction("expense", 90.0, "Transport", "2026-11-30", "Bus")

        buf = io.StringIO()
        with patch("sys.stdout", buf):
            code = main.main(
                ["--transactions", "--type", "expense", "--month", "2026-12"]
            )
        out = buf.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("=== Transactions (type=expense, month=2026-12) ===", out)
        self.assertIn("Lunch", out)
        self.assertNotIn("Salary", out)
        self.assertNotIn("Bus", out)


class TestCleanTestData(unittest.TestCase):
    KEYWORDS = ["test", "sample", "dummy", "demo", "mock", "temp"]

    def test_keyword_matching_is_whole_word(self) -> None:
        for text in (
            "TestCategory",
            "test data",
            "My_Test",
            "tests",
            "TEMP",
            "Demo entry",
            "mock-up",
        ):
            self.assertTrue(
                clean_test_data.matches_keywords(self.KEYWORDS, text), text
            )
        for text in (
            "Latest news",
            "Contest prize",
            "Attempt",
            "Template",
            "Temperature",
            "Democracy",
            "Mockingbird",
        ):
            self.assertFalse(
                clean_test_data.matches_keywords(self.KEYWORDS, text), text
            )

    def test_find_delete_candidates_and_safety_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "t.db"
            with closing(sqlite3.connect(path)) as conn:
                db.init_db(conn)
                conn.execute(
                    "INSERT INTO transactions (tx_type, amount, category, tx_date, note) "
                    "VALUES ('expense', 10, 'TestCategory', '2026-12-01', '')"
                )
                conn.execute(
                    "INSERT INTO transactions (tx_type, amount, category, tx_date, note) "
                    "VALUES ('expense', 20, 'Food', '2026-12-01', 'Latest news')"
                )
                conn.execute("INSERT INTO budgets VALUES ('Sample', 100)")
                conn.execute("INSERT INTO budgets VALUES ('Food', 200)")
                conn.execute(
                    "INSERT INTO savings_goals (name, target_amount, saved_amount) "
                    "VALUES ('Demo goal', 100, 50)"
                )
                conn.execute(
                    "INSERT INTO savings_goals (name, target_amount, saved_amount) "
                    "VALUES ('Laptop', 1000, 0)"
                )
                conn.execute(
                    "INSERT INTO goal_contributions (goal_id, amount, tx_date, note) "
                    "VALUES (1, 50, '2026-12-01', '')"
                )
                conn.commit()

            cands = clean_test_data.find_candidates(db_file=path)
            self.assertEqual(
                [r["category"] for r in cands["transactions"]], ["TestCategory"]
            )
            self.assertEqual([r["category"] for r in cands["budgets"]], ["Sample"])
            self.assertEqual([r["name"] for r in cands["savings_goals"]], ["Demo goal"])

            backup = clean_test_data.create_safety_backup(path, Path(tmp) / "backups")
            self.assertTrue(backup.exists())

            deleted = clean_test_data.delete_candidates(cands, db_file=path)
            self.assertEqual(
                deleted,
                {
                    "transactions": 1,
                    "budgets": 1,
                    "recurring_bills": 0,
                    "savings_goals": 1,
                },
            )
            with closing(sqlite3.connect(path)) as conn:
                self.assertEqual(
                    conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0], 1
                )
                # The deleted goal's contribution history is removed with it.
                self.assertEqual(
                    conn.execute("SELECT COUNT(*) FROM goal_contributions").fetchone()[0],
                    0,
                )
            # The safety backup still holds everything that was deleted.
            with closing(sqlite3.connect(backup)) as conn:
                self.assertEqual(
                    conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0], 2
                )


if __name__ == "__main__":
    unittest.main()