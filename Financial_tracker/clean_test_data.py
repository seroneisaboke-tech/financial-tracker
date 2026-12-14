import argparse
from contextlib import closing
from datetime import datetime
from pathlib import Path
import re
import sqlite3

from db import DB_PATH, init_db

BACKUP_DIR = DB_PATH.parent / "backups"

DEFAULT_KEYWORDS = ("test", "sample", "dummy", "demo", "mock", "temp")

_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")


def _tokens(text: str) -> set[str]:
    """Split text into lowercase words, also at camelCase and punctuation."""
    spaced = _CAMEL_RE.sub(" ", text)
    return {t for t in re.split(r"[^A-Za-z0-9]+", spaced.lower()) if t}


def matches_keywords(keywords: list[str] | tuple[str, ...], *values: object) -> bool:
    """True if any keyword appears as a whole word in the values.

    "TestCategory", "test data" and "tests" match "test"; "Latest", "Contest",
    "Attempt" and "Template" do not. A keyword containing spaces or punctuation
    falls back to a plain substring match.
    """
    text = " ".join(str(v or "") for v in values)
    words = _tokens(text)
    lowered = text.lower()
    for kw in keywords:
        if re.fullmatch(r"[a-z0-9]+", kw):
            if words & {kw, kw + "s", kw + "ing", kw + "ed"}:
                return True
        elif kw in lowered:
            return True
    return False


def _connect(db_file: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_file)
    conn.row_factory = sqlite3.Row
    return conn


def _has_column(conn: sqlite3.Connection, table_name: str, column_name: str) -> bool:
    cols = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    return any(str(row["name"]).lower() == column_name.lower() for row in cols)


def _fetch_table_rows(
    conn: sqlite3.Connection, table_name: str, columns: list[str]
) -> list[dict]:
    id_expr = "id" if _has_column(conn, table_name, "id") else "rowid AS id"
    select_cols = ", ".join([id_expr, *columns])
    rows = conn.execute(
        f"SELECT {select_cols} FROM {table_name} ORDER BY id ASC"
    ).fetchall()
    return [dict(r) for r in rows]


def create_safety_backup(db_file: Path = DB_PATH, backup_dir: Path = BACKUP_DIR) -> Path:
    with closing(_connect(db_file)) as conn:
        init_db(conn)
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = backup_dir / f"tracker_pre_clean_{stamp}.db"
    n = 1
    while dest.exists():
        dest = backup_dir / f"tracker_pre_clean_{stamp}_{n}.db"
        n += 1
    # SQLite's own backup API gives a consistent copy even if the DB is in use.
    with closing(sqlite3.connect(db_file)) as src, closing(sqlite3.connect(dest)) as dst:
        src.backup(dst)
    return dest.resolve()


def find_candidates(
    db_file: Path = DB_PATH,
    keywords: tuple[str, ...] = DEFAULT_KEYWORDS,
    tx_ids: list[int] | None = None,
    budget_ids: list[int] | None = None,
    bill_ids: list[int] | None = None,
    goal_ids: list[int] | None = None,
) -> dict[str, list[dict]]:
    with closing(_connect(db_file)) as conn:
        init_db(conn)
    clean_keywords = [k.strip().lower() for k in keywords if k and k.strip()]

    tx_id_set = set(tx_ids or [])
    budget_id_set = set(budget_ids or [])
    bill_id_set = set(bill_ids or [])
    goal_id_set = set(goal_ids or [])

    def _matches_text(*values: object) -> bool:
        return matches_keywords(clean_keywords, *values)

    with closing(_connect(db_file)) as conn:
        tx_rows = _fetch_table_rows(
            conn, "transactions", ["tx_type", "amount", "category", "note", "tx_date"]
        )
        budget_rows = _fetch_table_rows(
            conn, "budgets", ["category", "monthly_limit"]
        )
        bill_rows = _fetch_table_rows(
            conn, "recurring_bills", ["name", "amount", "category", "due_day", "note"]
        )
        goal_rows = _fetch_table_rows(
            conn, "savings_goals", ["name", "target_amount", "saved_amount"]
        )

    candidates: dict[str, list[dict]] = {
        "transactions": [
            r
            for r in tx_rows
            if r["id"] in tx_id_set or _matches_text(r["category"], r["note"])
        ],
        "budgets": [
            r
            for r in budget_rows
            if r["id"] in budget_id_set or _matches_text(r["category"])
        ],
        "recurring_bills": [
            r
            for r in bill_rows
            if r["id"] in bill_id_set or _matches_text(r["name"], r["category"], r["note"])
        ],
        "savings_goals": [
            r
            for r in goal_rows
            if r["id"] in goal_id_set or _matches_text(r["name"])
        ],
    }
    return candidates


def print_candidates(candidates: dict[str, list[dict]]) -> int:
    total = 0

    print("\n=== Candidate Test: Transactions ===")
    if candidates["transactions"]:
        for r in candidates["transactions"]:
            total += 1
            print(
                f"  TX #{r['id']} | {r['tx_date']} | {r['tx_type'].upper()} | "
                f"{r['amount']:,.2f} | {r['category']} | {r['note']}"
            )
    else:
        print("  None")

    print("\n=== Candidate Test: Budgets ===")
    if candidates["budgets"]:
        for r in candidates["budgets"]:
            total += 1
            print(
                f"  Budget #{r['id']} | {r['category']} | Limit: {r['monthly_limit']:,.2f}"
            )
    else:
        print("  None")

    print("\n=== Candidate Test: Recurring Bills ===")
    if candidates["recurring_bills"]:
        for r in candidates["recurring_bills"]:
            total += 1
            print(
                f"  Bill #{r['id']} | Day {r['due_day']} | {r['amount']:,.2f} | "
                f"{r['category']} | {r['name']} | {r['note']}"
            )
    else:
        print("  None")

    print("\n=== Candidate Test: Savings Goals ===")
    if candidates["savings_goals"]:
        for r in candidates["savings_goals"]:
            total += 1
            print(
                f"  Goal #{r['id']} | {r['name']} | Saved: {r['saved_amount']:,.2f} / "
                f"{r['target_amount']:,.2f}"
            )
    else:
        print("  None")

    print(f"\nTotal candidate records found: {total}")
    return total


def _delete_by_row_ids(
    conn: sqlite3.Connection, table_name: str, row_ids: list[int]
) -> int:
    if not row_ids:
        return 0
    id_col = "id" if _has_column(conn, table_name, "id") else "rowid"
    placeholders = ",".join("?" for _ in row_ids)
    cur = conn.execute(
        f"DELETE FROM {table_name} WHERE {id_col} IN ({placeholders})", row_ids
    )
    return cur.rowcount


def delete_candidates(
    candidates: dict[str, list[dict]], db_file: Path = DB_PATH
) -> dict[str, int]:
    tx_ids = [r["id"] for r in candidates["transactions"]]
    budget_ids = [r["id"] for r in candidates["budgets"]]
    bill_ids = [r["id"] for r in candidates["recurring_bills"]]
    goal_ids = [r["id"] for r in candidates["savings_goals"]]

    with closing(_connect(db_file)) as conn:
        init_db(conn)
    with closing(_connect(db_file)) as conn:
        with conn:
            # SQLite does not enforce ON DELETE CASCADE unless foreign keys are
            # switched on, so remove a deleted goal's contribution history here.
            if goal_ids:
                placeholders = ",".join("?" for _ in goal_ids)
                conn.execute(
                    f"DELETE FROM goal_contributions WHERE goal_id IN ({placeholders})",
                    goal_ids,
                )
            deleted_counts = {
                "transactions": _delete_by_row_ids(conn, "transactions", tx_ids),
                "budgets": _delete_by_row_ids(conn, "budgets", budget_ids),
                "recurring_bills": _delete_by_row_ids(conn, "recurring_bills", bill_ids),
                "savings_goals": _delete_by_row_ids(conn, "savings_goals", goal_ids),
            }

    return deleted_counts


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Inspect and safely remove test entries from the tracker database after creating a backup."
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Delete matched test records without prompting for interactive confirmation.",
    )
    parser.add_argument(
        "--keywords",
        nargs="+",
        default=list(DEFAULT_KEYWORDS),
        help="Whole-word, case-insensitive keywords used to match test records (default: test sample dummy demo mock temp).",
    )
    parser.add_argument(
        "--tx-ids",
        nargs="+",
        type=int,
        default=[],
        help="Specific transaction IDs to include for removal.",
    )
    parser.add_argument(
        "--budget-ids",
        nargs="+",
        type=int,
        default=[],
        help="Specific budget IDs to include for removal.",
    )
    parser.add_argument(
        "--bill-ids",
        nargs="+",
        type=int,
        default=[],
        help="Specific recurring bill IDs to include for removal.",
    )
    parser.add_argument(
        "--goal-ids",
        nargs="+",
        type=int,
        default=[],
        help="Specific savings goal IDs to include for removal.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    backup_path = create_safety_backup(DB_PATH, BACKUP_DIR)
    print(f"Safety backup created at: {backup_path}")

    candidates = find_candidates(
        db_file=DB_PATH,
        keywords=tuple(args.keywords),
        tx_ids=args.tx_ids,
        budget_ids=args.budget_ids,
        bill_ids=args.bill_ids,
        goal_ids=args.goal_ids,
    )
    total = print_candidates(candidates)
    if total == 0:
        print("No matching test entries to remove. Your backup is intact.")
        return

    if not args.yes:
        confirm = (
            input(
                f"\nDelete these {total} candidate record(s) from '{DB_PATH.name}'? Type 'y' to confirm: "
            )
            .strip()
            .lower()
        )
        if confirm != "y":
            print("Cleanup cancelled. No records were deleted; safety backup is kept.")
            return

    deleted = delete_candidates(candidates, db_file=DB_PATH)
    print(
        f"\nDeleted {deleted['transactions']} transaction(s), "
        f"{deleted['budgets']} budget(s), "
        f"{deleted['recurring_bills']} recurring bill(s), and "
        f"{deleted['savings_goals']} savings goal(s)."
    )
    print(f"Backup preserved at: {backup_path}")


if __name__ == "__main__":
    main()