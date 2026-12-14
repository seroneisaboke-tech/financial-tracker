from datetime import date
from pathlib import Path
import tempfile
import threading
import unittest

import db
import demo_data


class TestPerVisitorDatabase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(db.use_database, None)

    def test_default_database_is_db_path(self) -> None:
        db.use_database(None)
        self.assertEqual(db.current_db_path(), Path(db.DB_PATH))

    def test_use_database_switches_and_resets(self) -> None:
        other = Path(self._tmp.name) / "other.db"
        db.use_database(other)
        self.assertEqual(db.current_db_path(), other)
        db.use_database(None)
        self.assertEqual(db.current_db_path(), Path(db.DB_PATH))

    def test_two_threads_get_separate_databases(self) -> None:
        results: dict[str, list[tuple[str, float]]] = {}
        both_written = threading.Barrier(2)

        def visitor(name: str, amount: float) -> None:
            db.use_database(Path(self._tmp.name) / f"{name}.db")
            db.add_transaction("income", amount, "Pay", "2026-12-01", name)
            both_written.wait(timeout=10)  # each has written before either reads
            results[name] = [(r["note"], r["amount"]) for r in db.list_transactions()]

        threads = [
            threading.Thread(target=visitor, args=("alice", 100.0)),
            threading.Thread(target=visitor, args=("bob", 200.0)),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=20)

        self.assertEqual(results["alice"], [("alice", 100.0)])
        self.assertEqual(results["bob"], [("bob", 200.0)])
        self.assertTrue((Path(self._tmp.name) / "alice.db").exists())
        self.assertTrue((Path(self._tmp.name) / "bob.db").exists())
        # The main thread never switched, so it still points at the default.
        self.assertEqual(db.current_db_path(), Path(db.DB_PATH))

    def test_backup_and_restore_follow_the_active_database(self) -> None:
        mine = Path(self._tmp.name) / "mine.db"
        backups = Path(self._tmp.name) / "backups"
        db.use_database(mine)
        db.add_transaction("income", 50.0, "Pay", "2026-12-01", "Before")
        backup = db.backup_database(backup_dir=backups)
        db.add_transaction("income", 70.0, "Pay", "2026-12-02", "After")
        db.restore_database(backup.name, backup_dir=backups)
        self.assertEqual([r["note"] for r in db.list_transactions()], ["Before"])


class TestSampleData(unittest.TestCase):
    TODAY = date(2026, 12, 15)

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(db.use_database, None)
        db.use_database(Path(self._tmp.name) / "demo.db")

    @staticmethod
    def _without_ids(rows: list[dict]) -> list[tuple]:
        return [tuple(v for k, v in r.items() if k != "id") for r in rows]

    def test_covers_three_months_and_nothing_in_the_future(self) -> None:
        counts = demo_data.load_sample_data(today=self.TODAY)
        txs = db.list_transactions()
        self.assertGreater(len(txs), 60)
        self.assertEqual(counts["transactions"], len(txs))
        self.assertEqual({t["tx_date"][:7] for t in txs}, {"2026-10", "2026-11", "2026-12"})
        self.assertTrue(all(t["tx_date"] <= "2026-12-15" for t in txs))
        self.assertEqual(
            (counts["budgets"], counts["bills"], counts["goals"]), (4, 4, 2)
        )

    def test_same_inputs_give_the_same_data(self) -> None:
        demo_data.load_sample_data(today=self.TODAY, seed=7)
        first = self._without_ids(db.list_transactions())
        demo_data.load_sample_data(today=self.TODAY, seed=7)
        second = self._without_ids(db.list_transactions())
        self.assertEqual(first, second)

    def test_loading_again_replaces_instead_of_duplicating(self) -> None:
        demo_data.load_sample_data(today=self.TODAY)
        count = len(db.list_transactions())
        demo_data.load_sample_data(today=self.TODAY)
        self.assertEqual(len(db.list_transactions()), count)
        self.assertEqual(len(db.get_savings_goals()), 2)

    def test_looks_like_real_use(self) -> None:
        demo_data.load_sample_data(today=self.TODAY)
        summary = db.get_summary()
        self.assertGreater(summary["balance"], 0)

        reminders = db.get_bill_reminders(
            month_prefix="2026-12", reference_date=self.TODAY
        )
        paid = {str(r["name"]) for r in reminders if r["is_paid"]}
        unpaid = {str(r["name"]) for r in reminders if not r["is_paid"]}
        self.assertEqual(paid, {"Rent", "Internet", "Electricity"})
        self.assertEqual(unpaid, {"Phone"})

        for goal in db.get_savings_goals():
            self.assertGreater(goal["saved_amount"], 0)
            self.assertFalse(goal["completed"])
        contributions = db.get_savings_contributions()
        self.assertEqual(contributions["tx_count"], 6)

        report = db.get_monthly_report("2026-11")
        self.assertGreater(report["income"], 0)
        self.assertGreater(report["expense"], 0)

    def test_new_demo_database_creates_and_selects_the_file(self) -> None:
        target = Path(self._tmp.name) / "fresh.db"
        path = demo_data.new_demo_database(target, today=self.TODAY)
        self.assertEqual(path, target)
        self.assertTrue(target.exists())
        self.assertEqual(db.current_db_path(), target)
        self.assertGreater(len(db.list_transactions()), 60)


if __name__ == "__main__":
    unittest.main()