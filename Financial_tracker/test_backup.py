from pathlib import Path
import tempfile
import unittest

import auth
import backup
import db


class TestBackupRestore(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(setattr, auth, "DATA_DIR", auth.DATA_DIR)
        self.addCleanup(db.use_database, None)
        auth.DATA_DIR = Path(tmp.name) / "user_data"

    def _use(self, user: dict) -> None:
        db.use_database(auth.database_path(user))

    def test_accounts_and_data_come_back(self) -> None:
        user = auth.register("alice", "correct-horse")
        self._use(user)
        db.add_transaction("expense", 5, "Food", "2026-12-01")
        saved = backup.backup()

        db.delete_transaction(db.list_transactions()[0]["id"])
        (auth.DATA_DIR / "users.db").unlink()  # simulate losing the accounts

        backup.restore(saved.name)
        self._use(auth.login("alice", "correct-horse"))
        self.assertEqual([t["amount"] for t in db.list_transactions()], [5.0])

    def test_damaged_backup_changes_nothing(self) -> None:
        user = auth.register("alice", "correct-horse")
        self._use(user)
        db.add_transaction("expense", 5, "Food", "2026-12-01")
        saved = backup.backup()
        (saved / auth.database_path(user).name).write_bytes(b"not a database" * 100)
        db.add_transaction("expense", 6, "Food", "2026-12-02")
        with self.assertRaises(ValueError):
            backup.restore(saved.name)
        self.assertEqual(len(db.list_transactions()), 2)

    def test_unknown_backup_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            backup.restore("web_nope")


if __name__ == "__main__":
    unittest.main()