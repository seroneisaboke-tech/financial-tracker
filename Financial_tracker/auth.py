"""User accounts for the web app. No Streamlit here, so it can be tested.

Accounts live in users.db. Each user's money data lives in a separate SQLite
file, so one account's queries can never reach another account's records.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time

DATA_DIR = Path(os.environ.get("BANKER_DATA_DIR") or Path(__file__).resolve().parent / "user_data")

ITERATIONS = 600_000  # PBKDF2-SHA256 rounds: slows down password guessing
MIN_PASSWORD = 8
MAX_PASSWORD = 128
MAX_USERS = 200  # so a flood of sign-ups cannot fill the disk
MAX_ATTEMPTS = 5
LOCK_SECONDS = 60

COMMON_PASSWORDS = {
    "password", "password1", "password123", "12345678", "123456789", "1234567890",
    "qwerty123", "qwertyuiop", "11111111", "00000000", "iloveyou", "abc12345",
}

_USERNAME_RE = re.compile(r"[a-z0-9_]{3,30}")


@contextmanager
def _users() -> Iterator[sqlite3.Connection]:
    DATA_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    conn = sqlite3.connect(DATA_DIR / "users.db")
    conn.row_factory = sqlite3.Row
    try:
        with conn:  # commit on success, roll back on error
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE,
                    salt BLOB NOT NULL,
                    password_hash BLOB NOT NULL,
                    data_key TEXT NOT NULL UNIQUE,
                    failed INTEGER NOT NULL DEFAULT 0,
                    locked_until REAL NOT NULL DEFAULT 0
                )
                """
            )
            yield conn
    finally:
        conn.close()


def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)


def _public(row: sqlite3.Row) -> dict:
    """What the app may keep about a signed-in user (never the hash)."""
    # "stamp" changes with the password, which signs out other sessions.
    return {"username": row["username"], "data_key": row["data_key"], "stamp": row["salt"].hex()}


def _check_new_password(password: str, name: str) -> None:
    if not MIN_PASSWORD <= len(password or "") <= MAX_PASSWORD:
        raise ValueError(f"Password must be {MIN_PASSWORD} to {MAX_PASSWORD} characters.")
    if password.lower() in COMMON_PASSWORDS or password.lower() == name:
        raise ValueError("That password is too easy to guess. Choose another.")


def still_valid(user: dict) -> bool:
    """False once the account is deleted or its password has changed."""
    with _users() as conn:
        row = conn.execute("SELECT * FROM users WHERE username = ?", (user.get("username"),)).fetchone()
    return row is not None and _public(row) == user


def change_password(user: dict, current: str, new: str) -> dict:
    login(user["username"], current)  # wrong guesses count towards the lock here too
    _check_new_password(new, user["username"])
    salt = secrets.token_bytes(16)
    with _users() as conn:
        conn.execute(
            "UPDATE users SET salt = ?, password_hash = ? WHERE data_key = ?",
            (salt, _hash(new, salt), user["data_key"]),
        )
    return {**user, "stamp": salt.hex()}


def delete_account(user: dict, password: str) -> None:
    """Remove the account and its live data."""
    login(user["username"], password)
    with _users() as conn:
        conn.execute("DELETE FROM users WHERE data_key = ?", (user["data_key"],))
    database_path(user).unlink(missing_ok=True)


def register(username: str, password: str) -> dict:
    name = (username or "").strip().lower()
    if not _USERNAME_RE.fullmatch(name):
        raise ValueError("Username must be 3 to 30 characters: letters, numbers or underscore.")
    _check_new_password(password, name)
    salt = secrets.token_bytes(16)
    digest = _hash(password, salt)
    try:
        with _users() as conn:
            if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] >= MAX_USERS:
                raise ValueError("Sign-ups are closed: the account limit has been reached.")
            conn.execute(
                "INSERT INTO users (username, salt, password_hash, data_key) VALUES (?, ?, ?, ?)",
                (name, salt, digest, secrets.token_hex(16)),
            )
            row = conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone()
    except sqlite3.IntegrityError:
        raise ValueError("That username is taken.") from None
    return _public(row)


def login(username: str, password: str, now: float | None = None) -> dict:
    """Return the user, or raise ValueError. Too many wrong tries locks the account briefly."""
    name = (username or "").strip().lower()
    password = (password or "")[: MAX_PASSWORD + 1]
    now = time.time() if now is None else now
    wrong = "Wrong username or password."
    with _users() as conn:
        row = conn.execute("SELECT * FROM users WHERE username = ?", (name,)).fetchone()
    if row is None:
        _hash(password, b"0" * 16)  # take about as long as a real check
        raise ValueError(wrong)
    # Count this try before checking it, so parallel guesses cannot slip past the lock.
    with _users() as conn:
        counted = conn.execute(
            "UPDATE users SET failed = failed + 1 WHERE id = ? AND locked_until <= ?", (row["id"], now)
        ).rowcount
        if counted:
            conn.execute(
                "UPDATE users SET failed = 0, locked_until = ? WHERE id = ? AND failed >= ?",
                (now + LOCK_SECONDS, row["id"], MAX_ATTEMPTS),
            )
        locked_until = conn.execute("SELECT locked_until FROM users WHERE id = ?", (row["id"],)).fetchone()[0]
    if not counted:
        raise ValueError(f"Too many attempts. Try again in {locked_until - now:.0f} seconds.")
    if not hmac.compare_digest(_hash(password, row["salt"]), row["password_hash"]):
        raise ValueError(wrong)
    with _users() as conn:
        conn.execute("UPDATE users SET failed = 0, locked_until = 0 WHERE id = ?", (row["id"],))
    return _public(row)


def database_path(user: dict) -> Path:
    """The private database file for a signed-in user."""
    return DATA_DIR / f"{user['data_key']}.db"