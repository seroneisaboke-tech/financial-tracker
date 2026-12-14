from __future__ import annotations

import calendar
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
import csv
import math
from datetime import date, datetime
from pathlib import Path
import re
import sqlite3
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "finance_tracker.db"
DEFAULT_BACKUP_DIR = BASE_DIR / "backups"

# Optional per-thread database override. Left unset, everything uses DB_PATH.
# A web app gives each visitor's session its own database by calling
# use_database() at the start of every request.
_active_db_path: ContextVar[Path | None] = ContextVar("active_db_path", default=None)


def use_database(db_path: Path | str | None) -> None:
    """Point this thread's database calls at db_path (None goes back to DB_PATH)."""
    _active_db_path.set(Path(db_path) if db_path is not None else None)


def current_db_path() -> Path:
    """The database file this thread is currently using."""
    return _active_db_path.get() or Path(DB_PATH)

_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_WEEK_RE = re.compile(r"^(\d{4})-W(\d{2})$", re.IGNORECASE)


MAX_AMOUNT = 1_000_000_000.0
MAX_NAME_LEN = 60
MAX_NOTE_LEN = 200


def _clean_amount(value: Any, label: str = "Amount") -> float:
    """A finite number above zero and not absurdly large."""
    try:
        amt = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a number.") from None
    if not math.isfinite(amt):
        raise ValueError(f"{label} must be a real number.")
    if amt <= 0:
        raise ValueError(f"{label} must be greater than zero.")
    if amt > MAX_AMOUNT:
        raise ValueError(f"{label} is too large (maximum {MAX_AMOUNT:,.0f}).")
    return amt


def _clean_text(value: Any, label: str, max_len: int, required: bool = False) -> str:
    """Trim, drop control characters, and enforce a length limit."""
    text = re.sub(r"[\x00-\x1f\x7f]", " ", "" if value is None else str(value)).strip()
    if required and not text:
        raise ValueError(f"{label} cannot be empty.")
    if len(text) > max_len:
        raise ValueError(f"{label} is too long (maximum {max_len} characters).")
    return text


def _normalize_month(month_prefix: str | None) -> str | None:
    if month_prefix is None:
        return None
    cleaned = month_prefix.strip()
    if not cleaned:
        return None
    if not _MONTH_RE.match(cleaned):
        raise ValueError(f"Invalid month '{month_prefix}'. Expected YYYY-MM.")
    return cleaned


def _normalize_date(value: str | None, label: str = "date") -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    try:
        parsed = date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError(f"Invalid {label} '{value}'. Expected YYYY-MM-DD.") from exc
    return parsed.isoformat()


def _normalize_date_range(
    date_from: str | None = None, date_to: str | None = None
) -> tuple[str | None, str | None]:
    clean_from = _normalize_date(date_from, "start date")
    clean_to = _normalize_date(date_to, "end date")
    if (
        clean_from
        and clean_to
        and date.fromisoformat(clean_from) > date.fromisoformat(clean_to)
    ):
        raise ValueError(
            f"Start date ({clean_from}) cannot be after end date ({clean_to})."
        )
    return clean_from, clean_to


def _parse_iso_week(iso_week: str) -> tuple[str, date, date]:
    cleaned = iso_week.strip().upper()
    match = _WEEK_RE.match(cleaned)
    if not match:
        raise ValueError(f"Invalid ISO week '{iso_week}'. Expected YYYY-Www.")
    year = int(match.group(1))
    week = int(match.group(2))
    try:
        start_dt = date.fromisocalendar(year, week, 1)
        end_dt = date.fromisocalendar(year, week, 7)
    except ValueError as exc:
        raise ValueError(f"Invalid ISO week '{iso_week}'.") from exc
    return f"{year:04d}-W{week:02d}", start_dt, end_dt


def _connect(db_path: Path | None = None) -> sqlite3.Connection:
    target = Path(db_path) if db_path is not None else current_db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def _session(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Open a connection, commit on success, roll back on error, always close."""
    conn = _connect(db_path)
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(conn: sqlite3.Connection | None = None) -> None:
    owns_conn = conn is None
    active_conn = conn if conn is not None else _connect()
    try:
        cur = active_conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tx_type TEXT NOT NULL CHECK(tx_type IN ('income', 'expense')),
                amount REAL NOT NULL CHECK(amount > 0),
                category TEXT NOT NULL,
                tx_date TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT ''
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS budgets (
                category TEXT PRIMARY KEY,
                monthly_limit REAL NOT NULL CHECK(monthly_limit > 0)
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS recurring_bills (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                amount REAL NOT NULL CHECK(amount > 0),
                category TEXT NOT NULL,
                due_day INTEGER NOT NULL CHECK(due_day >= 1 AND due_day <= 31),
                note TEXT NOT NULL DEFAULT ''
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS savings_goals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                target_amount REAL NOT NULL CHECK(target_amount > 0),
                saved_amount REAL NOT NULL DEFAULT 0 CHECK(saved_amount >= 0)
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS goal_contributions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                goal_id INTEGER NOT NULL,
                amount REAL NOT NULL CHECK(amount > 0),
                tx_date TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                FOREIGN KEY(goal_id) REFERENCES savings_goals(id) ON DELETE CASCADE
            )
            """
        )
        for statement in (
            "CREATE INDEX IF NOT EXISTS idx_tx_date ON transactions(tx_date, id)",
            "CREATE INDEX IF NOT EXISTS idx_tx_type_date ON transactions(tx_type, tx_date)",
            "CREATE INDEX IF NOT EXISTS idx_contrib_goal ON goal_contributions(goal_id)",
            "CREATE INDEX IF NOT EXISTS idx_contrib_date ON goal_contributions(tx_date, id)",
        ):
            cur.execute(statement)
        active_conn.commit()
    finally:
        if owns_conn:
            active_conn.close()


def _validate_tx_inputs(
    tx_type: str, amount: float, category: str, tx_date: str
) -> tuple[str, float, str, str]:
    clean_type = tx_type.strip().lower()
    if clean_type not in ("income", "expense"):
        raise ValueError("Transaction type must be 'income' or 'expense'.")
    amt = _clean_amount(amount, "Amount")
    clean_cat = _clean_text(category, "Category", MAX_NAME_LEN, required=True)
    clean_date = _normalize_date(tx_date, "transaction date")
    if not clean_date:
        raise ValueError("Transaction date is required (YYYY-MM-DD).")
    return clean_type, amt, clean_cat, clean_date


def add_transaction(
    tx_type: str,
    amount: float,
    category: str,
    tx_date: str,
    note: str = "",
) -> int:
    clean_type, amt, clean_cat, clean_date = _validate_tx_inputs(
        tx_type, amount, category, tx_date
    )
    clean_note = _clean_text(note, "Note", MAX_NOTE_LEN)
    init_db()
    with _session() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO transactions (tx_type, amount, category, tx_date, note)
            VALUES (?, ?, ?, ?, ?)
            """,
            (clean_type, amt, clean_cat, clean_date, clean_note),
        )
        conn.commit()
        return int(cur.lastrowid or 0)


def list_transactions() -> list[dict[str, Any]]:
    # Same ordering as every other listing: oldest date first, then by id.
    return list_filtered_transactions()


def find_matching_transactions(
    tx_type: str,
    amount: float,
    category: str,
    tx_date: str,
    note: str = "",
) -> list[dict[str, Any]]:
    clean_type = tx_type.strip().lower()
    clean_cat = category.strip().lower()
    clean_date = tx_date.strip()
    clean_note = (note or "").strip().lower()
    amt = float(amount)

    init_db()
    with _session() as conn:
        rows = conn.execute(
            """
            SELECT id, tx_type, amount, category, tx_date, note
            FROM transactions
            WHERE LOWER(tx_type) = ?
              AND amount = ?
              AND LOWER(TRIM(category)) = ?
              AND tx_date = ?
              AND LOWER(TRIM(note)) = ?
            ORDER BY id DESC
            """,
            (clean_type, amt, clean_cat, clean_date, clean_note),
        ).fetchall()
    return [dict(r) for r in rows]


def update_transaction(
    tx_id: int,
    tx_type: str,
    amount: float,
    category: str,
    tx_date: str,
    note: str = "",
) -> bool:
    clean_type, amt, clean_cat, clean_date = _validate_tx_inputs(
        tx_type, amount, category, tx_date
    )
    clean_note = _clean_text(note, "Note", MAX_NOTE_LEN)
    init_db()
    with _session() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            UPDATE transactions
            SET tx_type = ?, amount = ?, category = ?, tx_date = ?, note = ?
            WHERE id = ?
            """,
            (clean_type, amt, clean_cat, clean_date, clean_note, int(tx_id)),
        )
        conn.commit()
        return cur.rowcount > 0


def delete_transaction(tx_id: int) -> bool:
    init_db()
    with _session() as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM transactions WHERE id = ?", (int(tx_id),))
        conn.commit()
        return cur.rowcount > 0


def _build_tx_filter_sql(
    tx_type: str | None = None,
    category: str | None = None,
    month_prefix: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    exclude_savings: bool = False,
) -> tuple[str, list[Any]]:
    clean_month = _normalize_month(month_prefix)
    clean_from, clean_to = _normalize_date_range(date_from, date_to)

    clauses: list[str] = []
    params: list[Any] = []

    if tx_type and tx_type.strip():
        clean_type = tx_type.strip().lower()
        if clean_type not in ("income", "expense"):
            raise ValueError("Type filter must be 'income' or 'expense'.")
        clauses.append("tx_type = ?")  # always stored in lower case
        params.append(clean_type)

    if category and category.strip():
        clauses.append("LOWER(TRIM(category)) = ?")
        params.append(category.strip().lower())

    if clean_month:
        clauses.append("tx_date >= ? AND tx_date <= ?")
        params.extend([f"{clean_month}-01", f"{clean_month}-31"])

    if clean_from:
        clauses.append("tx_date >= ?")
        params.append(clean_from)

    if clean_to:
        clauses.append("tx_date <= ?")
        params.append(clean_to)

    if exclude_savings:
        clauses.append("LOWER(TRIM(category)) != 'savings'")

    where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    return where_sql, params


def list_filtered_transactions(
    tx_type: str | None = None,
    category: str | None = None,
    month_prefix: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    exclude_savings: bool = False,
) -> list[dict[str, Any]]:
    where_sql, params = _build_tx_filter_sql(
        tx_type=tx_type,
        category=category,
        month_prefix=month_prefix,
        date_from=date_from,
        date_to=date_to,
        exclude_savings=exclude_savings,
    )
    init_db()
    with _session() as conn:
        rows = conn.execute(
            f"SELECT id, tx_type, amount, category, tx_date, note FROM transactions{where_sql} ORDER BY tx_date ASC, id ASC",
            params,
        ).fetchall()
    return [dict(r) for r in rows]


def count_transactions() -> int:
    init_db()
    with _session() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0])


def page_transactions(
    tx_type: str | None = None,
    category: str | None = None,
    keyword: str | None = None,
    page: int = 1,
    per_page: int = 50,
) -> tuple[list[dict[str, Any]], int, int]:
    """One page of matching transactions, newest first: (rows, total matches, page shown)."""
    where_sql, params = _build_tx_filter_sql(tx_type=tx_type, category=category)
    term = (keyword or "").strip().lower()
    if term:
        where_sql += (" AND " if where_sql else " WHERE ") + "(LOWER(category) LIKE ? OR LOWER(note) LIKE ?)"
        params += [f"%{term}%", f"%{term}%"]
    init_db()
    with _session() as conn:
        total = int(conn.execute("SELECT COUNT(*) FROM transactions" + where_sql, params).fetchone()[0])
        page = max(1, min(int(page), -(-total // per_page) or 1))
        rows = conn.execute(
            "SELECT id, tx_type, amount, category, tx_date, note FROM transactions"
            + where_sql
            + " ORDER BY tx_date DESC, id DESC LIMIT ? OFFSET ?",
            [*params, per_page, (page - 1) * per_page],
        ).fetchall()
    return [dict(r) for r in rows], total, page


def monthly_totals() -> list[dict[str, Any]]:
    """Income and expense for every month that has transactions, oldest first."""
    init_db()
    with _session() as conn:
        rows = conn.execute(
            """
            SELECT SUBSTR(tx_date, 1, 7) AS month,
                   TOTAL(CASE WHEN tx_type = 'income' THEN amount END) AS income,
                   TOTAL(CASE WHEN tx_type = 'expense' THEN amount END) AS expense
            FROM transactions
            GROUP BY month
            ORDER BY month
            """
        ).fetchall()
    return [
        {"month": r["month"], "income": round(r["income"], 2), "expense": round(r["expense"], 2)}
        for r in rows
    ]


def search_transactions(keyword: str) -> list[dict[str, Any]]:
    term = f"%{(keyword or '').strip().lower()}%"
    init_db()
    with _session() as conn:
        rows = conn.execute(
            """
            SELECT id, tx_type, amount, category, tx_date, note
            FROM transactions
            WHERE LOWER(category) LIKE ? OR LOWER(note) LIKE ?
            ORDER BY tx_date DESC, id DESC
            """,
            (term, term),
        ).fetchall()
    return [dict(r) for r in rows]


def preview_bulk_transactions(
    tx_type: str | None = None,
    category: str | None = None,
    month_prefix: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    rows = list_filtered_transactions(
        tx_type=tx_type,
        category=category,
        month_prefix=month_prefix,
        date_from=date_from,
        date_to=date_to,
    )
    total_amount = round(sum(float(r["amount"]) for r in rows), 2)
    return {
        "count": len(rows),
        "total_amount": total_amount,
        "rows": rows,
    }


def bulk_delete_transactions(
    tx_type: str | None = None,
    category: str | None = None,
    month_prefix: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    where_sql, params = _build_tx_filter_sql(
        tx_type=tx_type,
        category=category,
        month_prefix=month_prefix,
        date_from=date_from,
        date_to=date_to,
    )
    init_db()
    with _session() as conn:
        matched = conn.execute(
            f"SELECT COALESCE(SUM(amount), 0.0) AS total, COUNT(*) AS cnt FROM transactions{where_sql}",
            params,
        ).fetchone()
        total_amount = round(float(matched["total"] or 0.0), 2) if matched else 0.0
        cur = conn.cursor()
        cur.execute(f"DELETE FROM transactions{where_sql}", params)
        deleted_count = cur.rowcount
        conn.commit()
    return {
        "deleted_count": deleted_count,
        "total_amount": total_amount,
    }


def bulk_reassign_category(
    new_category: str,
    tx_type: str | None = None,
    category: str | None = None,
    month_prefix: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    clean_new_cat = _clean_text(new_category, "New category", MAX_NAME_LEN, required=True)
    where_sql, params = _build_tx_filter_sql(
        tx_type=tx_type,
        category=category,
        month_prefix=month_prefix,
        date_from=date_from,
        date_to=date_to,
    )
    init_db()
    with _session() as conn:
        cur = conn.cursor()
        cur.execute(
            f"UPDATE transactions SET category = ?{where_sql}",
            [clean_new_cat, *params],
        )
        updated_count = cur.rowcount
        conn.commit()
    return {
        "updated_count": updated_count,
        "new_category": clean_new_cat,
    }


def get_summary(
    date_from: str | None = None,
    date_to: str | None = None,
    exclude_savings: bool = False,
) -> dict[str, float]:
    rows = list_filtered_transactions(
        date_from=date_from,
        date_to=date_to,
        exclude_savings=exclude_savings,
    )
    income = sum(float(r["amount"]) for r in rows if r["tx_type"] == "income")
    expense = sum(float(r["amount"]) for r in rows if r["tx_type"] == "expense")
    return {
        "total_income": round(income, 2),
        "total_expense": round(expense, 2),
        "balance": round(income - expense, 2),
    }


def get_spending_by_category(
    month_prefix: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    exclude_savings: bool = False,
) -> list[dict[str, Any]]:
    rows = list_filtered_transactions(
        tx_type="expense",
        month_prefix=month_prefix,
        date_from=date_from,
        date_to=date_to,
        exclude_savings=exclude_savings,
    )
    grouped: dict[str, dict[str, Any]] = {}
    for r in rows:
        cat = str(r["category"]).strip()
        key = cat.lower()
        if key not in grouped:
            grouped[key] = {"category": cat, "total_spent": 0.0, "tx_count": 0}
        grouped[key]["total_spent"] = round(
            float(grouped[key]["total_spent"]) + float(r["amount"]), 2
        )
        grouped[key]["tx_count"] = int(grouped[key]["tx_count"]) + 1
    return sorted(
        grouped.values(),
        key=lambda item: (-float(item["total_spent"]), str(item["category"])),
    )


def format_spending_chart(
    month_prefix: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    max_width: int = 24,
) -> str:
    cats = get_spending_by_category(
        month_prefix=month_prefix, date_from=date_from, date_to=date_to
    )
    if not cats:
        return "No expense data to chart."
    max_spent = max(float(c["total_spent"]) for c in cats)
    lines: list[str] = []
    for c in cats:
        spent = float(c["total_spent"])
        bar_len = (
            max(1, int(round((spent / max_spent) * max_width))) if max_spent > 0 else 0
        )
        bar = "#" * bar_len
        lines.append(f"{str(c['category']):<15} | {bar:<{max_width}} | {spent:10,.2f}")
    return "\n".join(lines)


def set_budget(category: str, monthly_limit: float) -> None:
    clean_cat = _clean_text(category, "Budget category", MAX_NAME_LEN, required=True)
    limit_val = _clean_amount(monthly_limit, "Monthly budget limit")
    init_db()
    with _session() as conn:
        conn.execute(
            """
            INSERT INTO budgets (category, monthly_limit)
            VALUES (?, ?)
            ON CONFLICT(category) DO UPDATE SET monthly_limit = excluded.monthly_limit
            """,
            (clean_cat, limit_val),
        )
        conn.commit()


def get_budget_status(
    month_prefix: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> list[dict[str, Any]]:
    clean_month = _normalize_month(month_prefix)
    clean_from, clean_to = _normalize_date_range(date_from, date_to)
    has_range = bool(clean_from or clean_to)
    effective_month = None if has_range else (clean_month or date.today().strftime("%Y-%m"))

    spent_rows = get_spending_by_category(
        month_prefix=effective_month,
        date_from=clean_from,
        date_to=clean_to,
    )
    spent_by_lower = {
        str(item["category"]).strip().lower(): float(item["total_spent"])
        for item in spent_rows
    }

    init_db()
    with _session() as conn:
        budget_rows = conn.execute(
            "SELECT category, monthly_limit FROM budgets ORDER BY category ASC"
        ).fetchall()

    results: list[dict[str, Any]] = []
    for row in budget_rows:
        cat_name = str(row["category"])
        limit_val = round(float(row["monthly_limit"]), 2)
        spent_val = round(spent_by_lower.get(cat_name.strip().lower(), 0.0), 2)
        remaining = round(limit_val - spent_val, 2)
        pct_used = round((spent_val / limit_val) * 100.0, 1) if limit_val > 0 else 0.0
        results.append(
            {
                "category": cat_name,
                "spent": spent_val,
                "monthly_limit": limit_val,
                "remaining": remaining,
                "pct_used": pct_used,
                "over_budget": spent_val > limit_val,
            }
        )
    return results


def format_budget_chart(
    month_prefix: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    max_width: int = 20,
) -> str:
    statuses = get_budget_status(
        month_prefix=month_prefix, date_from=date_from, date_to=date_to
    )
    if not statuses:
        return "No budgets set yet."

    peak = max(
        max(float(s["monthly_limit"]), float(s["spent"])) for s in statuses
    )
    lines: list[str] = []
    for s in statuses:
        cat = str(s["category"])
        limit_val = float(s["monthly_limit"])
        spent_val = float(s["spent"])
        cap_len = (
            max(1, int(round((limit_val / peak) * max_width))) if peak > 0 else 0
        )
        spent_len = (
            max(1, int(round((spent_val / peak) * max_width)))
            if spent_val > 0 and peak > 0
            else 0
        )
        lines.append(f"{cat:<15} | Cap   : {'=' * cap_len:<{max_width}} | {limit_val:10,.2f}")
        lines.append(f"{'':<15} | Spent : {'#' * spent_len:<{max_width}} | {spent_val:10,.2f}")
    return "\n".join(lines)


def _clamp_day_to_month(year: int, month: int, day: int) -> date:
    last_day = calendar.monthrange(year, month)[1]
    safe_day = max(1, min(int(day), last_day))
    return date(year, month, safe_day)


def add_recurring_bill(
    name: str,
    amount: float,
    category: str,
    due_day: int,
    note: str = "",
) -> int:
    clean_name = _clean_text(name, "Bill name", MAX_NAME_LEN, required=True)
    amt = _clean_amount(amount, "Bill amount")
    clean_cat = _clean_text(category, "Bill category", MAX_NAME_LEN, required=True)
    day_val = int(due_day)
    if day_val < 1 or day_val > 31:
        raise ValueError("Due day must be between 1 and 31.")
    clean_note = _clean_text(note, "Note", MAX_NOTE_LEN)

    init_db()
    with _session() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO recurring_bills (name, amount, category, due_day, note)
            VALUES (?, ?, ?, ?, ?)
            """,
            (clean_name, amt, clean_cat, day_val, clean_note),
        )
        conn.commit()
        return int(cur.lastrowid or 0)


def list_recurring_bills() -> list[dict[str, Any]]:
    init_db()
    with _session() as conn:
        rows = conn.execute(
            "SELECT id, name, amount, category, due_day, note FROM recurring_bills ORDER BY due_day ASC, id ASC"
        ).fetchall()
    return [dict(r) for r in rows]


def update_recurring_bill(
    bill_id: int,
    name: str,
    amount: float,
    category: str,
    due_day: int,
    note: str = "",
) -> bool:
    clean_name = _clean_text(name, "Bill name", MAX_NAME_LEN, required=True)
    amt = _clean_amount(amount, "Bill amount")
    clean_cat = _clean_text(category, "Bill category", MAX_NAME_LEN, required=True)
    day_val = int(due_day)
    if day_val < 1 or day_val > 31:
        raise ValueError("Due day must be between 1 and 31.")
    clean_note = _clean_text(note, "Note", MAX_NOTE_LEN)

    init_db()
    with _session() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            UPDATE recurring_bills
            SET name = ?, amount = ?, category = ?, due_day = ?, note = ?
            WHERE id = ?
            """,
            (clean_name, amt, clean_cat, day_val, clean_note, int(bill_id)),
        )
        conn.commit()
        return cur.rowcount > 0


def delete_recurring_bill(bill_id: int) -> bool:
    init_db()
    with _session() as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM recurring_bills WHERE id = ?", (int(bill_id),))
        conn.commit()
        return cur.rowcount > 0


def get_bill_reminders(
    month_prefix: str | None = None,
    reference_date: date | None = None,
    upcoming_days: int = 5,
) -> list[dict[str, Any]]:
    clean_month = _normalize_month(month_prefix)
    ref_dt = reference_date or date.today()
    target_month = clean_month or ref_dt.strftime("%Y-%m")
    yr_str, mo_str = target_month.split("-")
    year_num = int(yr_str)
    month_num = int(mo_str)

    bills = list_recurring_bills()
    month_txs = list_filtered_transactions(tx_type="expense", month_prefix=target_month)

    reminders: list[dict[str, Any]] = []
    for b in bills:
        b_name = str(b["name"])
        b_note = str(b.get("note") or "")
        due_dt = _clamp_day_to_month(year_num, month_num, int(b["due_day"]))
        days_until = (due_dt - ref_dt).days

        if days_until < 0:
            due_status = "OVERDUE"
        elif days_until <= int(upcoming_days):
            due_status = "DUE SOON"
        else:
            due_status = "UPCOMING"

        default_note = f"Bill: {b_name} ({b_note})" if b_note else f"Bill: {b_name}"
        # Paid = the exact note written by pay_recurring_bill, or a manual entry
        # that names the bill as a whole word with the same amount and category.
        # ("Gas" is not paid by a "Gasoline" expense.)
        name_pattern = re.compile(rf"(?<!\w){re.escape(b_name)}(?!\w)", re.IGNORECASE)
        bill_category = str(b["category"]).strip().lower()
        bill_amount = float(b["amount"])
        is_paid = any(
            str(tx.get("note") or "") == default_note
            or (
                name_pattern.search(str(tx.get("note") or "")) is not None
                and float(tx.get("amount") or 0.0) == bill_amount
                and str(tx.get("category") or "").strip().lower() == bill_category
            )
            for tx in month_txs
        )

        reminders.append(
            {
                "id": int(b["id"]),
                "name": b_name,
                "amount": float(b["amount"]),
                "category": str(b["category"]),
                "due_day": int(b["due_day"]),
                "due_date": due_dt.isoformat(),
                "note": b_note,
                "status": due_status,
                "is_paid": is_paid,
                "payment_status": "PAID" if is_paid else "UNPAID",
            }
        )
    return reminders


def pay_recurring_bill(
    bill_id: int,
    tx_date: str | None = None,
    note_override: str | None = None,
) -> int:
    clean_date = _normalize_date(tx_date, "payment date") or date.today().isoformat()
    init_db()
    with _session() as conn:
        row = conn.execute(
            "SELECT id, name, amount, category, note FROM recurring_bills WHERE id = ?",
            (int(bill_id),),
        ).fetchone()
    if not row:
        raise ValueError(f"Recurring bill #{bill_id} not found.")

    b_name = str(row["name"])
    b_note = str(row["note"] or "")
    default_note = f"Bill: {b_name} ({b_note})" if b_note else f"Bill: {b_name}"
    final_note = (
        note_override.strip()
        if note_override and note_override.strip()
        else default_note
    )

    return add_transaction(
        tx_type="expense",
        amount=float(row["amount"]),
        category=str(row["category"]),
        tx_date=clean_date,
        note=final_note,
    )


def set_savings_goal(name: str, target_amount: float) -> int:
    clean_name = _clean_text(name, "Goal name", MAX_NAME_LEN, required=True)
    target_val = _clean_amount(target_amount, "Target amount")

    init_db()
    with _session() as conn:
        existing = conn.execute(
            "SELECT id, saved_amount FROM savings_goals WHERE LOWER(TRIM(name)) = ?",
            (clean_name.lower(),),
        ).fetchone()
        cur = conn.cursor()
        if existing:
            goal_id = int(existing["id"])
            cur.execute(
                "UPDATE savings_goals SET name = ?, target_amount = ? WHERE id = ?",
                (clean_name, target_val, goal_id),
            )
        else:
            cur.execute(
                "INSERT INTO savings_goals (name, target_amount, saved_amount) VALUES (?, ?, 0.0)",
                (clean_name, target_val),
            )
            goal_id = int(cur.lastrowid or 0)
        conn.commit()
        return goal_id


def get_savings_goals() -> list[dict[str, Any]]:
    init_db()
    with _session() as conn:
        rows = conn.execute(
            "SELECT id, name, target_amount, saved_amount FROM savings_goals ORDER BY id ASC"
        ).fetchall()

    goals: list[dict[str, Any]] = []
    for r in rows:
        target_val = round(float(r["target_amount"]), 2)
        saved_val = round(float(r["saved_amount"]), 2)
        remaining = round(max(0.0, target_val - saved_val), 2)
        pct = round((saved_val / target_val) * 100.0, 1) if target_val > 0 else 0.0
        goals.append(
            {
                "id": int(r["id"]),
                "name": str(r["name"]),
                "target_amount": target_val,
                "saved_amount": saved_val,
                "remaining": remaining,
                "pct_complete": pct,
                "completed": saved_val >= target_val,
            }
        )
    return goals


def delete_savings_goal(goal_id: int) -> bool:
    init_db()
    with _session() as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM goal_contributions WHERE goal_id = ?", (int(goal_id),))
        cur.execute("DELETE FROM savings_goals WHERE id = ?", (int(goal_id),))
        conn.commit()
        return cur.rowcount > 0


def contribute_to_goal(
    goal_id: int,
    amount: float,
    tx_date: str | None = None,
    log_transaction: bool = True,
    note: str = "",
) -> dict[str, Any]:
    amt = _clean_amount(amount, "Contribution amount")
    clean_date = _normalize_date(tx_date, "contribution date") or date.today().isoformat()

    init_db()
    with _session() as conn:
        goal_row = conn.execute(
            "SELECT id, name, target_amount, saved_amount FROM savings_goals WHERE id = ?",
            (int(goal_id),),
        ).fetchone()
        if not goal_row:
            raise ValueError(f"Savings goal #{goal_id} not found.")

        goal_name = str(goal_row["name"])
        target_val = round(float(goal_row["target_amount"]), 2)
        contrib_note = (note or "").strip() or f"Goal: {goal_name}"

        cur = conn.cursor()
        # Add inside the database, so two contributions at once cannot overwrite each other.
        cur.execute(
            "UPDATE savings_goals SET saved_amount = ROUND(saved_amount + ?, 2) WHERE id = ?",
            (amt, int(goal_id)),
        )
        new_saved = float(
            cur.execute("SELECT saved_amount FROM savings_goals WHERE id = ?", (int(goal_id),)).fetchone()[0]
        )
        cur.execute(
            """
            INSERT INTO goal_contributions (goal_id, amount, tx_date, note)
            VALUES (?, ?, ?, ?)
            """,
            (int(goal_id), round(amt, 2), clean_date, contrib_note),
        )
        conn.commit()

    if log_transaction:
        add_transaction(
            tx_type="expense",
            amount=round(amt, 2),
            category="Savings",
            tx_date=clean_date,
            note=contrib_note,
        )

    remaining = round(max(0.0, target_val - new_saved), 2)
    pct = round((new_saved / target_val) * 100.0, 1) if target_val > 0 else 0.0
    return {
        "id": int(goal_id),
        "name": goal_name,
        "target_amount": target_val,
        "saved_amount": new_saved,
        "remaining": remaining,
        "pct_complete": pct,
        "completed": new_saved >= target_val,
    }


def get_savings_contributions(
    month_prefix: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    clean_month = _normalize_month(month_prefix)
    clean_from, clean_to = _normalize_date_range(date_from, date_to)

    clauses: list[str] = []
    params: list[Any] = []
    if clean_month:
        clauses.append("gc.tx_date >= ? AND gc.tx_date <= ?")
        params.extend([f"{clean_month}-01", f"{clean_month}-31"])
    if clean_from:
        clauses.append("gc.tx_date >= ?")
        params.append(clean_from)
    if clean_to:
        clauses.append("gc.tx_date <= ?")
        params.append(clean_to)

    where_sql = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    init_db()
    with _session() as conn:
        rows = conn.execute(
            f"""
            SELECT gc.id, gc.goal_id, sg.name AS goal_name, gc.amount, gc.tx_date, gc.note
            FROM goal_contributions gc
            JOIN savings_goals sg ON sg.id = gc.goal_id
            {where_sql}
            ORDER BY gc.tx_date ASC, gc.id ASC
            """,
            params,
        ).fetchall()

    items = [
        {
            "id": int(r["id"]),
            "goal_id": int(r["goal_id"]),
            "goal_name": str(r["goal_name"]),
            "amount": round(float(r["amount"]), 2),
            "tx_date": str(r["tx_date"]),
            "note": str(r["note"] or ""),
        }
        for r in rows
    ]
    total_contributed = round(sum(float(item["amount"]) for item in items), 2)
    return {
        "tx_count": len(items),
        "total_contributed": total_contributed,
        "contributions": items,
    }


def get_net_worth_summary(
    date_from: str | None = None,
    date_to: str | None = None,
    exclude_savings: bool = False,
) -> dict[str, Any]:
    summary = get_summary(
        date_from=date_from,
        date_to=date_to,
        exclude_savings=exclude_savings,
    )
    goals = get_savings_goals()
    total_saved = round(sum(float(g["saved_amount"]) for g in goals), 2)
    total_targets = round(sum(float(g["target_amount"]) for g in goals), 2)
    cash_balance = round(float(summary["balance"]), 2)
    return {
        "cash_balance": cash_balance,
        "total_savings_goals": total_saved,
        "total_goal_targets": total_targets,
        "goal_count": len(goals),
        "net_worth": round(cash_balance + total_saved, 2),
    }


def _compute_period_report(
    rows: list[dict[str, Any]],
    exclude_savings: bool = False,
) -> dict[str, Any]:
    filtered = (
        [r for r in rows if str(r["category"]).strip().lower() != "savings"]
        if exclude_savings
        else rows
    )
    income = round(
        sum(float(r["amount"]) for r in filtered if r["tx_type"] == "income"), 2
    )
    expense = round(
        sum(float(r["amount"]) for r in filtered if r["tx_type"] == "expense"), 2
    )
    net_savings = round(income - expense, 2)
    savings_rate = round((net_savings / income) * 100.0, 2) if income > 0 else 0.0

    cat_map: dict[str, dict[str, Any]] = {}
    for r in filtered:
        if r["tx_type"] != "expense":
            continue
        cat_name = str(r["category"]).strip()
        key = cat_name.lower()
        if key not in cat_map:
            cat_map[key] = {"category": cat_name, "total_spent": 0.0, "tx_count": 0}
        cat_map[key]["total_spent"] = round(
            float(cat_map[key]["total_spent"]) + float(r["amount"]), 2
        )
        cat_map[key]["tx_count"] = int(cat_map[key]["tx_count"]) + 1

    categories = sorted(
        cat_map.values(),
        key=lambda item: (-float(item["total_spent"]), str(item["category"])),
    )
    return {
        "tx_count": len(filtered),
        "income": income,
        "expense": expense,
        "net_savings": net_savings,
        "savings_rate": savings_rate,
        "categories": categories,
    }


def get_monthly_report(
    month_prefix: str, exclude_savings: bool = False
) -> dict[str, Any]:
    clean_month = _normalize_month(month_prefix)
    if not clean_month:
        raise ValueError("Month is required (YYYY-MM).")
    rows = list_filtered_transactions(month_prefix=clean_month)
    return _compute_period_report(rows, exclude_savings=exclude_savings)


def get_period_report(
    date_from: str | None = None,
    date_to: str | None = None,
    exclude_savings: bool = False,
) -> dict[str, Any]:
    clean_from, clean_to = _normalize_date_range(date_from, date_to)
    rows = list_filtered_transactions(date_from=clean_from, date_to=clean_to)
    return _compute_period_report(rows, exclude_savings=exclude_savings)


def get_weekly_spending_breakdown(
    iso_week: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    exclude_savings: bool = False,
) -> dict[str, Any]:
    clean_from, clean_to = _normalize_date_range(date_from, date_to)
    week_code: str | None = None
    range_start = clean_from
    range_end = clean_to

    if iso_week is not None and iso_week.strip():
        week_code, start_dt, end_dt = _parse_iso_week(iso_week)
        range_start = start_dt.isoformat()
        range_end = end_dt.isoformat()

    rows = list_filtered_transactions(
        tx_type="expense",
        date_from=range_start,
        date_to=range_end,
        exclude_savings=exclude_savings,
    )

    weeks_map: dict[str, dict[str, Any]] = {}
    for r in rows:
        tx_dt = date.fromisoformat(str(r["tx_date"]))
        iso_yr, iso_wk, _ = tx_dt.isocalendar()
        wk_key = f"{iso_yr:04d}-W{iso_wk:02d}"
        wk_start = date.fromisocalendar(iso_yr, iso_wk, 1).isoformat()
        wk_end = date.fromisocalendar(iso_yr, iso_wk, 7).isoformat()

        if wk_key not in weeks_map:
            weeks_map[wk_key] = {
                "iso_week": wk_key,
                "week_start": wk_start,
                "week_end": wk_end,
                "total_spent": 0.0,
                "tx_count": 0,
                "_cats": {},
            }
        wk_entry = weeks_map[wk_key]
        amt = float(r["amount"])
        wk_entry["total_spent"] = round(float(wk_entry["total_spent"]) + amt, 2)
        wk_entry["tx_count"] = int(wk_entry["tx_count"]) + 1

        c_name = str(r["category"]).strip()
        c_key = c_name.lower()
        cats_dict: dict[str, dict[str, Any]] = wk_entry["_cats"]
        if c_key not in cats_dict:
            cats_dict[c_key] = {"category": c_name, "total_spent": 0.0, "tx_count": 0}
        cats_dict[c_key]["total_spent"] = round(
            float(cats_dict[c_key]["total_spent"]) + amt, 2
        )
        cats_dict[c_key]["tx_count"] = int(cats_dict[c_key]["tx_count"]) + 1

    ordered_weeks: list[dict[str, Any]] = []
    for wk_key in sorted(weeks_map.keys()):
        wk_entry = weeks_map[wk_key]
        cats_list = sorted(
            wk_entry["_cats"].values(),
            key=lambda item: (-float(item["total_spent"]), str(item["category"])),
        )
        ordered_weeks.append(
            {
                "iso_week": wk_entry["iso_week"],
                "week_start": wk_entry["week_start"],
                "week_end": wk_entry["week_end"],
                "total_spent": wk_entry["total_spent"],
                "tx_count": wk_entry["tx_count"],
                "categories": cats_list,
            }
        )

    total_spent = round(sum(float(r["amount"]) for r in rows), 2)
    return {
        "iso_week": week_code,
        "date_from": range_start,
        "date_to": range_end,
        "total_spent": total_spent,
        "tx_count": len(rows),
        "weeks": ordered_weeks,
    }


def get_category_spending_trend(
    category: str | None = None,
    months: int = 6,
    exclude_savings: bool = False,
) -> list[dict[str, Any]]:
    month_count = int(months)
    if month_count < 1:
        raise ValueError("Months must be at least 1.")

    clean_cat = category.strip() if category and category.strip() else None
    rows = list_filtered_transactions(
        tx_type="expense",
        category=clean_cat,
        exclude_savings=exclude_savings,
    )
    if not rows:
        return []

    by_month: dict[str, dict[str, Any]] = {}
    for r in rows:
        m_key = str(r["tx_date"])[:7]
        if m_key not in by_month:
            by_month[m_key] = {"month": m_key, "total_spent": 0.0, "tx_count": 0}
        by_month[m_key]["total_spent"] = round(
            float(by_month[m_key]["total_spent"]) + float(r["amount"]), 2
        )
        by_month[m_key]["tx_count"] = int(by_month[m_key]["tx_count"]) + 1

    # ======================================================================
    # REBUILT SECTION
    # Everything from this line to the end of the file was rebuilt after the
    # original db.py was overwritten. The code above this banner is your
    # original. If you find an older copy of the tail (VS Code Timeline,
    # Gemini chat history), you can swap it in for this section.
    # ======================================================================
    ordered = [by_month[k] for k in sorted(by_month)][-month_count:]
    result: list[dict[str, Any]] = []
    prev: float | None = None
    for item in ordered:
        spent = float(item["total_spent"])
        if prev is None:
            delta_amt = None
            delta_pct = None
        else:
            delta_amt = round(spent - prev, 2)
            delta_pct = (delta_amt / prev) * 100.0 if prev > 0 else None
        result.append({**item, "delta_amount": delta_amt, "delta_pct": delta_pct})
        prev = spent
    return result


def format_category_trend_chart(
    category: str | None = None,
    months: int = 6,
    exclude_savings: bool = False,
    max_width: int = 24,
) -> str:
    trend = get_category_spending_trend(
        category=category, months=months, exclude_savings=exclude_savings
    )
    if not trend:
        return "No spending trend data available."
    peak = max(float(t["total_spent"]) for t in trend)
    lines: list[str] = []
    for t in trend:
        spent = float(t["total_spent"])
        bar = "#" * max(1, int(round((spent / peak) * max_width)))
        lines.append(f"{t['month']:<10} | {bar:<{max_width}} | {spent:10,.2f}")
    return "\n".join(lines)


_CSV_EXPORT_FIELDS = ["id", "tx_type", "amount", "category", "note", "tx_date"]


def export_transactions_to_csv(
    file_path: str | Path,
    tx_type: str | None = None,
    category: str | None = None,
    month_prefix: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> Path:
    rows = list_filtered_transactions(
        tx_type=tx_type,
        category=category,
        month_prefix=month_prefix,
        date_from=date_from,
        date_to=date_to,
    )
    out = Path(file_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=_CSV_EXPORT_FIELDS)
        writer.writeheader()
        for r in rows:
            writer.writerow({k: r[k] for k in _CSV_EXPORT_FIELDS})
    return out


def import_transactions_from_csv(file_path: str | Path) -> dict[str, Any]:
    """Import rows from a CSV with Type, Amount, Category, Date (and optional Note).

    Files produced by export_transactions_to_csv (tx_type / tx_date headers)
    are accepted too, so an export can be imported back.
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"CSV file not found: {path}")

    imported = 0
    errors: list[dict[str, Any]] = []
    with path.open("r", newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("CSV file is empty or has no header row.")
        cols = {(n or "").strip().lower(): n for n in reader.fieldnames}

        def pick(*names: str) -> str | None:
            for name in names:
                if name in cols:
                    return cols[name]
            return None

        type_col = pick("type", "tx_type")
        amount_col = pick("amount")
        category_col = pick("category")
        date_col = pick("date", "tx_date")
        note_col = pick("note")
        missing = [
            label
            for label, col in (
                ("type", type_col),
                ("amount", amount_col),
                ("category", category_col),
                ("date", date_col),
            )
            if col is None
        ]
        if missing:
            raise ValueError(f"CSV is missing required column(s): {', '.join(missing)}")

        for row_num, row in enumerate(reader, start=2):
            try:
                add_transaction(
                    row[type_col],  # type: ignore[index]
                    float(row[amount_col]),  # type: ignore[index]
                    row[category_col],  # type: ignore[index]
                    row[date_col],  # type: ignore[index]
                    (row[note_col] if note_col else "") or "",
                )
                imported += 1
            except (ValueError, TypeError, AttributeError) as exc:
                errors.append({"row": row_num, "error": str(exc)})
    return {"imported_count": imported, "skipped_count": len(errors), "errors": errors}


def _copy_db(src_path: Path, dest_path: Path) -> None:
    """Copy a SQLite database safely using SQLite's own backup API."""
    src = sqlite3.connect(src_path)
    dst = sqlite3.connect(dest_path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def _unused_path(folder: Path, stem: str) -> Path:
    candidate = folder / f"{stem}.db"
    n = 1
    while candidate.exists():
        candidate = folder / f"{stem}_{n}.db"
        n += 1
    return candidate


def backup_database(backup_dir: Path | None = None) -> Path:
    init_db()
    target_dir = Path(backup_dir) if backup_dir is not None else Path(DEFAULT_BACKUP_DIR)
    target_dir.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    dest = target_dir / f"tracker_backup_{now:%Y%m%d}.db"
    if dest.exists():
        dest = _unused_path(target_dir, f"tracker_backup_{now:%Y%m%d_%H%M%S}")
    _copy_db(current_db_path(), dest)
    return dest


def list_backups(backup_dir: Path | None = None) -> list[Path]:
    target_dir = Path(backup_dir) if backup_dir is not None else Path(DEFAULT_BACKUP_DIR)
    if not target_dir.exists():
        return []
    return sorted(target_dir.glob("*.db"), key=lambda p: p.name)


def restore_database(backup_name: str, backup_dir: Path | None = None) -> Path:
    target_dir = Path(backup_dir) if backup_dir is not None else Path(DEFAULT_BACKUP_DIR)
    src_path = target_dir / Path(backup_name).name
    if not src_path.exists():
        raise FileNotFoundError(f"Backup not found: {src_path}")

    live = current_db_path()
    if live.exists():
        # Safety copy of the current data, so a restore can itself be undone.
        safety = _unused_path(
            target_dir, f"tracker_pre_restore_{datetime.now():%Y%m%d_%H%M%S}"
        )
        _copy_db(live, safety)

    _copy_db(src_path, live)
    init_db()
    return live