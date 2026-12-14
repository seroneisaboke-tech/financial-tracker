"""Helpers for the web app that do not depend on Streamlit (so they can be tested)."""

from __future__ import annotations

import csv
from datetime import date, timedelta
import html
import io
import math
from pathlib import Path
import re
import tempfile
import threading

import db

MAX_UPLOAD_BYTES = 200_000
MAX_TRANSACTIONS = 3000
MAX_IMPORT_ROWS = 2000
MAX_ITEMS = 50  # budgets, recurring bills and savings goals per account


def money(value: float, symbol: str = "$") -> str:
    sign = "-" if value < 0 else ""
    return f"{sign}{symbol}{abs(value):,.2f}"


def available_months() -> list[str]:
    """Months that have transactions, newest first."""
    return [row["month"] for row in reversed(db.monthly_totals())]


def monthly_totals(months: int = 6) -> list[dict]:
    """Income and expense per month for the latest `months` months, oldest first."""
    return db.monthly_totals()[-months:]


def transaction_limit_reached() -> bool:
    return db.count_transactions() >= MAX_TRANSACTIONS


def item_limit_reached(kind: str) -> bool:
    """True when this session already holds MAX_ITEMS budgets, bills or goals."""
    counts = {
        "budget": lambda: len(db.get_budget_status()),
        "bill": lambda: len(db.list_recurring_bills()),
        "goal": lambda: len(db.get_savings_goals()),
    }
    return counts[kind]() >= MAX_ITEMS


def budget_overrun(category: str, amount: float, tx_date: str, replacing_id: int | None = None) -> dict | None:
    """If this expense would take its category past the monthly budget, say by how much.

    `replacing_id` is the transaction being edited, so it is not counted twice.
    Returns None when there is no budget for the category or it stays within it.
    """
    wanted = str(category).strip().lower()
    month = str(tx_date)[:7]
    budget = next((b for b in db.get_budget_status(month) if b["category"].strip().lower() == wanted), None)
    if budget is None:
        return None
    before = budget["spent"]
    others = before
    for row in db.list_filtered_transactions(tx_type="expense", category=wanted, month_prefix=month):
        if row["id"] == replacing_id:
            others -= float(row["amount"])
    after = round(others + float(amount), 2)
    if after <= budget["monthly_limit"] or after <= before:
        return None
    return {
        "category": budget["category"],
        "month": month,
        "limit": budget["monthly_limit"],
        "total": after,
        "over": round(after - budget["monthly_limit"], 2),
    }


_bill_lock = threading.Lock()  # one bill change at a time, so two clicks cannot both pass the check


def add_bill_once(name: str, amount: float, category: str, due_day: int) -> int:
    """Add a recurring bill unless one with the same name already exists."""
    wanted = str(name).strip().lower()
    with _bill_lock:
        if wanted and any(b["name"].strip().lower() == wanted for b in db.list_recurring_bills()):
            raise ValueError("You already have a bill with that name.")
        return db.add_recurring_bill(name, amount, category, due_day)


def pay_bill_once(bill_id: int, tx_date: str) -> int:
    """Mark a bill paid unless it is already paid for that month."""
    with _bill_lock:
        reminders = db.get_bill_reminders(month_prefix=tx_date[:7])
        if any(b["id"] == bill_id and b["is_paid"] for b in reminders):
            raise ValueError("This bill is already paid for that month.")
        return db.pay_recurring_bill(bill_id, tx_date=tx_date)


def goal_date(remaining: float, per_day: float, today: date | None = None) -> date | None:
    """The day a goal is reached at `per_day`. None if that is more than ten years away."""
    if per_day <= 0:
        return None
    days = math.ceil(round(max(0.0, remaining) / per_day, 6))
    if days > 3650:
        return None
    return (today or date.today()) + timedelta(days=days)


def safe_to_spend(today: date | None = None) -> dict:
    """What can be spent per day for the rest of this month.

    This month's income, less what is already spent (savings included) and the
    bills not yet paid, shared over the days left including today.
    """
    today = today or date.today()
    month = today.strftime("%Y-%m")
    report = db.get_monthly_report(month)
    bills = db.get_bill_reminders(month_prefix=month, reference_date=today)
    unpaid = sum(float(b["amount"]) for b in bills if not b["is_paid"])
    next_month = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
    days = (next_month - today).days
    left = round(report["income"] - report["expense"] - unpaid, 2)
    return {"income": report["income"], "spent": report["expense"], "unpaid": unpaid,
            "left": left, "days": days, "per_day": max(0.0, left) / days}


def md_escape(text: object) -> str:
    """Make user text safe to put inside Streamlit markdown.

    Stops names and notes from becoming links, images or formatting, and stops
    two dollar signs from turning the text between them into maths.
    """
    return re.sub(r"([\\`*_\[\]<>$~|#])", r"\\\1", str(text))


def set_month_income(month: str, amount: float, category: str = "Salary") -> str:
    """Set the income of one category for a month. Returns "updated" or "added".

    If the month has exactly one entry in that category its amount is changed;
    if it has none, one is added on the 1st; if it has several, nothing is
    guessed and the person is asked to edit them one by one.
    """
    wanted = (category or "Salary").strip().lower()
    entries = [
        r
        for r in db.list_filtered_transactions(tx_type="income", month_prefix=month)
        if str(r["category"]).strip().lower() == wanted
    ]
    if len(entries) > 1:
        raise ValueError(
            f"This month has {len(entries)} '{category.strip()}' entries. "
            "Edit them one by one in the Transactions tab."
        )
    if entries:
        row = entries[0]
        db.update_transaction(row["id"], "income", amount, row["category"], row["tx_date"], row["note"])
        return "updated"
    if transaction_limit_reached():
        raise ValueError("This demo session is full. Use Reset in the Data tab.")
    db.add_transaction("income", amount, category, f"{month}-01", "Monthly income")
    return "added"


def import_csv_bytes(data: bytes) -> dict:
    """Import an uploaded CSV into the current session database."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError(f"File is too large for the demo (limit {MAX_UPLOAD_BYTES // 1000} KB).")
    if b"\x00" in data:
        raise ValueError("This does not look like a text CSV file.")
    lines = max(data.count(b"\n"), data.count(b"\r"))
    if lines > MAX_IMPORT_ROWS:
        raise ValueError(f"Too many rows for the demo (limit {MAX_IMPORT_ROWS}).")
    if db.count_transactions() + lines > MAX_TRANSACTIONS:
        raise ValueError("This file would make the demo session too big. Use 'Reset' to start again.")
    tmp = Path(tempfile.mkdtemp(prefix="upload_")) / "upload.csv"
    try:
        tmp.write_bytes(data)
        return db.import_transactions_from_csv(tmp)
    except (csv.Error, UnicodeError) as exc:
        raise ValueError("Could not read this file as a CSV. Check the format and try again.") from exc
    finally:
        tmp.unlink(missing_ok=True)
        tmp.parent.rmdir()


_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _neutralize_formula(text: str) -> str:
    """Excel and Sheets run cells that start with = + - @ as formulas. Defuse them."""
    return "'" + text if text.startswith(_FORMULA_START) else text


def export_csv_bytes(**filters: str | None) -> bytes:
    """The filtered transactions as CSV bytes, ready for a download button."""
    tmp = Path(tempfile.mkdtemp(prefix="export_")) / "export.csv"
    try:
        db.export_transactions_to_csv(tmp, **filters)
        reader = csv.DictReader(io.StringIO(tmp.read_text(encoding="utf-8")))
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=reader.fieldnames or [])
        writer.writeheader()
        for row in reader:
            for column in ("category", "note"):
                if column in row:
                    row[column] = _neutralize_formula(row[column] or "")
            writer.writerow(row)
        return out.getvalue().encode("utf-8")
    finally:
        tmp.unlink(missing_ok=True)
        tmp.parent.rmdir()


def build_statement_html(month: str, symbol: str = "$") -> bytes:
    """A printable monthly statement as a self-contained HTML page.

    Open it in a browser; Print > Save as PDF gives a PDF copy.
    """
    report = db.get_monthly_report(month)
    rows = db.list_filtered_transactions(month_prefix=month)
    esc = html.escape

    def m(value: float) -> str:
        return esc(money(value, symbol))

    def tr(cells: list[str], cls: str = "") -> str:
        return f'<tr class="{cls}">' + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"

    categories = "".join(
        tr([esc(str(c["category"])), str(c["tx_count"]), m(float(c["total_spent"]))])
        for c in report["categories"]
    ) or tr(["No spending this month", "", ""])
    lines = "".join(
        tr(
            [
                esc(str(r["tx_date"])),
                esc(str(r["category"])),
                esc(str(r["note"] or "")),
                m(float(r["amount"]) * (1 if r["tx_type"] == "income" else -1)),
            ],
            "income" if r["tx_type"] == "income" else "expense",
        )
        for r in rows
    ) or tr(["No transactions this month", "", "", ""])

    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Statement {esc(month)}</title>
<style>
body {{ font-family: system-ui, sans-serif; color: #1b2430; max-width: 760px; margin: 2rem auto; padding: 0 1rem; }}
h1 {{ margin-bottom: 0; }} .sub {{ color: #5b6673; margin-top: .25rem; }}
table {{ border-collapse: collapse; width: 100%; margin: 1rem 0 2rem; }}
td, th {{ padding: .4rem .6rem; border-bottom: 1px solid #dde3d6; text-align: left; }}
th {{ background: #f6f8f4; }} td:last-child, th:last-child {{ text-align: right; }}
tr.income td:last-child {{ color: #0b7a3b; }}
.summary td:first-child {{ font-weight: 600; }}
@media print {{ body {{ margin: 0; }} }}
</style></head><body>
<h1>Banker: account statement</h1>
<p class="sub">Period: {esc(month)} &middot; Generated {date.today().isoformat()}</p>
<h2>Summary</h2>
<table class="summary">
{tr(["Income", m(report["income"])])}
{tr(["Expenses", m(report["expense"])])}
{tr(["Net", m(report["net_savings"])])}
{tr(["Savings rate", f"{report['savings_rate']:.1f}%"])}
</table>
<h2>Spending by category</h2>
<table><tr><th>Category</th><th>Transactions</th><th>Spent</th></tr>{categories}</table>
<h2>Transactions</h2>
<table><tr><th>Date</th><th>Category</th><th>Note</th><th>Amount</th></tr>{lines}</table>
</body></html>"""
    return page.encode("utf-8")