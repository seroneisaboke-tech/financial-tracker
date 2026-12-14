from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest

import auth
import db


class TestSimultaneousUsers(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(setattr, auth, "DATA_DIR", auth.DATA_DIR)
        self.addCleanup(db.use_database, None)
        auth.DATA_DIR = Path(tmp.name)

    def test_many_users_at_once(self) -> None:
        def work(number: int) -> tuple[int, float]:
            user = auth.register(f"user{number}", "correct-horse")
            db.use_database(auth.database_path(user))
            for _ in range(10):
                db.add_transaction("expense", number + 1, "Food", "2026-12-01")
            db.use_database(auth.database_path(auth.login(f"user{number}", "correct-horse")))
            return len(db.list_transactions()), db.get_summary()["total_expense"]

        with ThreadPoolExecutor(max_workers=20) as pool:
            results = list(pool.map(work, range(20)))
        self.assertEqual(results, [(10, 10.0 * (n + 1)) for n in range(20)])

    def test_one_account_in_many_tabs_loses_no_savings(self) -> None:
        path = Path(auth.DATA_DIR) / "one.db"
        db.use_database(path)
        goal = db.set_savings_goal("Trip", 1000)

        def add(_: int) -> None:
            db.use_database(path)
            db.contribute_to_goal(goal, 1)

        with ThreadPoolExecutor(max_workers=10) as pool:
            list(pool.map(add, range(40)))
        self.assertEqual(db.get_savings_goals()[0]["saved_amount"], 40.0)


if __name__ == "__main__":
    unittest.main()