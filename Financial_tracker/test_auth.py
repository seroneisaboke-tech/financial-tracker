from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest

import auth
import db


class TestAccounts(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(setattr, auth, "DATA_DIR", auth.DATA_DIR)
        self.addCleanup(db.use_database, None)
        auth.DATA_DIR = Path(tmp.name)

    def test_register_then_login(self) -> None:
        made = auth.register("Alice", "correct-horse")
        self.assertEqual(auth.login(" alice ", "correct-horse"), made)

    def test_password_is_not_stored_as_text(self) -> None:
        auth.register("alice", "correct-horse")
        self.assertNotIn(b"correct-horse", (auth.DATA_DIR / "users.db").read_bytes())

    def test_wrong_password_and_unknown_user(self) -> None:
        auth.register("alice", "correct-horse")
        for name, password in (("alice", "wrong-password"), ("nobody", "correct-horse")):
            with self.assertRaises(ValueError):
                auth.login(name, password)

    def test_bad_sign_ups_are_refused(self) -> None:
        auth.register("alice", "correct-horse")
        for name, password in (("ALICE", "another-pass"), ("../x", "long-enough"), ("bob", "short")):
            with self.subTest(name=name), self.assertRaises(ValueError):
                auth.register(name, password)

    def test_lock_after_five_wrong_tries(self) -> None:
        auth.register("alice", "correct-horse")
        for _ in range(auth.MAX_ATTEMPTS):
            with self.assertRaises(ValueError):
                auth.login("alice", "wrong-password", now=1000)
        with self.assertRaisesRegex(ValueError, "Too many"):
            auth.login("alice", "correct-horse", now=1001)
        auth.login("alice", "correct-horse", now=1000 + auth.LOCK_SECONDS + 1)

    def test_parallel_guesses_cannot_beat_the_lock(self) -> None:
        auth.register("alice", "correct-horse")

        def guess(_: int) -> str:
            try:
                auth.login("alice", "wrong-password", now=1000)
            except ValueError as exc:
                return str(exc)
            return "signed in"

        with ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(guess, range(12)))
        self.assertEqual(sum(r.startswith("Wrong") for r in results), auth.MAX_ATTEMPTS)

    def test_easy_passwords_are_refused(self) -> None:
        for name, password in (("alice", "Password123"), ("longusername", "longusername")):
            with self.assertRaises(ValueError):
                auth.register(name, password)

    def test_change_password_signs_out_old_sessions(self) -> None:
        old = auth.register("alice", "correct-horse")
        new = auth.change_password(old, "correct-horse", "battery-staple")
        self.assertFalse(auth.still_valid(old))
        self.assertTrue(auth.still_valid(new))
        auth.login("alice", "battery-staple")
        with self.assertRaises(ValueError):
            auth.login("alice", "correct-horse")

    def test_delete_account_needs_the_password(self) -> None:
        user = auth.register("alice", "correct-horse")
        db.use_database(auth.database_path(user))
        db.add_transaction("expense", 5, "Food", "2026-12-01")
        with self.assertRaises(ValueError):
            auth.delete_account(user, "wrong-password")
        self.assertTrue(auth.database_path(user).exists())
        auth.delete_account(user, "correct-horse")
        self.assertFalse(auth.database_path(user).exists())
        self.assertFalse(auth.still_valid(user))

    def test_users_cannot_see_each_other(self) -> None:
        alice = auth.register("alice", "correct-horse")
        bob = auth.register("bob", "battery-staple")
        db.use_database(auth.database_path(alice))
        tx_id = db.add_transaction("expense", 5, "Food", "2026-12-01")
        db.use_database(auth.database_path(bob))
        self.assertEqual(db.list_transactions(), [])
        self.assertFalse(db.delete_transaction(tx_id))


if __name__ == "__main__":
    unittest.main()