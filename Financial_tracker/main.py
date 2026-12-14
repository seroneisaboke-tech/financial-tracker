from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path
import re
from typing import Any

import db

_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_WEEK_RE = re.compile(r"^(\d{4})-W(\d{2})$", re.IGNORECASE)


def validate_month_input(month_prefix: str | None) -> str | None:
    if month_prefix is None:
        return None
    cleaned = month_prefix.strip()
    if not cleaned:
        return None
    if not _MONTH_RE.match(cleaned):
        raise ValueError(f"Invalid month '{month_prefix}'. Expected YYYY-MM.")
    return cleaned


def validate_date_range_input(
    date_from: str | None = None, date_to: str | None = None
) -> tuple[str | None, str | None]:
    clean_from: str | None = None
    clean_to: str | None = None
    if date_from is not None and date_from.strip():
        raw_from = date_from.strip()
        try:
            parsed_from = date.fromisoformat(raw_from)
        except ValueError as exc:
            raise ValueError(
                f"Invalid start date '{date_from}'. Expected YYYY-MM-DD."
            ) from exc
        clean_from = parsed_from.isoformat()
    else:
        parsed_from = None

    if date_to is not None and date_to.strip():
        raw_to = date_to.strip()
        try:
            parsed_to = date.fromisoformat(raw_to)
        except ValueError as exc:
            raise ValueError(
                f"Invalid end date '{date_to}'. Expected YYYY-MM-DD."
            ) from exc
        clean_to = parsed_to.isoformat()
    else:
        parsed_to = None

    if parsed_from is not None and parsed_to is not None and parsed_from > parsed_to:
        raise ValueError(
            f"Start date ({clean_from}) cannot be after end date ({clean_to})."
        )
    return clean_from, clean_to


def validate_iso_week_input(iso_week: str | None) -> str | None:
    if iso_week is None:
        return None
    cleaned = iso_week.strip().upper()
    if not cleaned:
        return None
    match = _WEEK_RE.match(cleaned)
    if not match:
        raise ValueError(f"Invalid ISO week '{iso_week}'. Expected YYYY-Www.")
    year = int(match.group(1))
    week = int(match.group(2))
    try:
        date.fromisocalendar(year, week, 1)
    except ValueError as exc:
        raise ValueError(f"Invalid ISO week '{iso_week}'.") from exc
    return f"{year:04d}-W{week:02d}"


def _format_range_label(
    date_from: str | None = None, date_to: str | None = None
) -> str:
    if date_from and date_to:
        return f"{date_from} to {date_to}"
    if date_from:
        return f"{date_from} to end"
    if date_to:
        return f"beginning to {date_to}"
    return "all dates"


def _as_float(value: Any, default: float = 0.0) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return default
    return default


def _as_int(value: Any, default: int = 0) -> int:
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return default
    return default


def _call_db(attr_name: str, *args: Any, **kwargs: Any) -> Any:
    fn = getattr(db, attr_name)
    return fn(*args, **kwargs)


def format_goal_progress_bar(pct_complete: float, width: int = 20) -> str:
    bar_width = max(1, int(width))
    clamped = max(0.0, min(100.0, float(pct_complete)))
    if clamped <= 0.0:
        filled = 0
    else:
        filled = max(1, min(bar_width, int(round((clamped / 100.0) * bar_width))))
    return "[" + ("#" * filled) + ("-" * (bar_width - filled)) + "]"


def _print_transaction_rows(rows: list[dict[str, Any]]) -> None:
    for row in rows:
        note_str = str(row.get("note") or "")
        note_text = f" | {note_str}" if note_str else ""
        row_id = _as_int(row.get("id"))
        row_date = str(row.get("tx_date", ""))
        row_type = str(row.get("tx_type", "")).upper()
        row_amt = _as_float(row.get("amount"))
        row_cat = str(row.get("category", ""))
        print(
            f"#{row_id} | {row_date} | {row_type:<7} | "
            f"{row_amt:10,.2f} | {row_cat}{note_text}"
        )


def show_summary(
    date_from: str | None = None,
    date_to: str | None = None,
    exclude_savings: bool = False,
) -> None:
    clean_from, clean_to = validate_date_range_input(date_from, date_to)
    summary = db.get_summary(
        date_from=clean_from,
        date_to=clean_to,
        exclude_savings=exclude_savings,
    )
    cats = db.get_spending_by_category(
        date_from=clean_from,
        date_to=clean_to,
        exclude_savings=exclude_savings,
    )
    suffix = " (Excl. Savings)" if exclude_savings else ""
    if clean_from or clean_to:
        header = (
            f"=== Financial Summary ({_format_range_label(clean_from, clean_to)}){suffix} ==="
        )
    else:
        header = f"=== Financial Summary{suffix} ==="

    total_income = _as_float(summary.get("total_income"))
    total_expense = _as_float(summary.get("total_expense"))
    balance = _as_float(summary.get("balance"))

    print(f"\n{header}")
    print(f"Total Income   : {total_income:10,.2f}")
    print(f"Total Expenses : {total_expense:10,.2f}")
    print(f"Net Balance    : {balance:10,.2f}")

    if cats:
        print("--- Spending by Category ---")
        for item in cats:
            cat_name = str(item.get("category", ""))
            spent_val = _as_float(item.get("total_spent"))
            tx_cnt = _as_int(item.get("tx_count"))
            print(f"{cat_name:<17} | {spent_val:10,.2f} ({tx_cnt} entries)")


def show_net_worth(
    date_from: str | None = None,
    date_to: str | None = None,
    exclude_savings: bool = False,
) -> None:
    clean_from, clean_to = validate_date_range_input(date_from, date_to)
    data: dict[str, Any] = _call_db(
        "get_net_worth_summary",
        date_from=clean_from,
        date_to=clean_to,
        exclude_savings=exclude_savings,
    )
    suffix = " (Excl. Savings)" if exclude_savings else ""
    if clean_from or clean_to:
        header = (
            f"=== Net Worth Summary ({_format_range_label(clean_from, clean_to)}){suffix} ==="
        )
    else:
        header = f"=== Net Worth Summary{suffix} ==="

    print(f"\n{header}")
    print(f"Net Balance    : {_as_float(data.get('cash_balance')):10,.2f}")
    print(
        f"Savings Goals  : {_as_float(data.get('total_savings_goals')):10,.2f} "
        f"({_as_int(data.get('goal_count'))} goals, "
        f"Target: {_as_float(data.get('total_goal_targets')):10,.2f})"
    )
    print(f"Combined Total : {_as_float(data.get('net_worth')):10,.2f}")


def show_budgets(
    month_prefix: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> None:
    clean_month = validate_month_input(month_prefix)
    clean_from, clean_to = validate_date_range_input(date_from, date_to)
    has_range = bool(clean_from or clean_to)
    target_month = clean_month or date.today().strftime("%Y-%m")
    if has_range:
        header = f"=== Budget Status ({_format_range_label(clean_from, clean_to)}) ==="
    else:
        header = f"=== Monthly Budget Status ({target_month}) ==="

    statuses = db.get_budget_status(
        month_prefix=target_month, date_from=clean_from, date_to=clean_to
    )
    print(f"\n{header}")
    if not statuses:
        print("No budgets set yet.")
        return

    for item in statuses:
        cat_name = str(item.get("category", ""))
        spent_val = _as_float(item.get("spent"))
        limit_val = _as_float(item.get("monthly_limit"))
        pct_val = _as_float(item.get("pct_used"))
        over_tag = " [OVER BUDGET]" if bool(item.get("over_budget")) else ""
        print(
            f"{cat_name:<15} | "
            f"Spent: {spent_val:10,.2f} / "
            f"{limit_val:10,.2f} "
            f"({pct_val:5.1f}%){over_tag}"
        )

    print("--- Budget vs. Actual Chart ---")
    print(
        db.format_budget_chart(
            month_prefix=target_month, date_from=clean_from, date_to=clean_to
        )
    )


def format_bill_reminder_line(item: dict[str, Any]) -> str:
    paid_tag = "[PAID]" if bool(item.get("is_paid")) else "[UNPAID]"
    due_tag = str(item.get("status", "UPCOMING"))
    note_val = str(item.get("note") or "")
    note_part = f" | Note: {note_val}" if note_val else ""
    bill_id = _as_int(item.get("id"))
    bill_name = str(item.get("name", ""))
    bill_cat = str(item.get("category", ""))
    due_date = str(item.get("due_date", ""))
    amount_val = _as_float(item.get("amount"))
    return (
        f"#{bill_id} | {paid_tag} | {due_tag} | "
        f"{bill_name} ({bill_cat}) | Due: {due_date} | "
        f"Amount: {amount_val:10,.2f}{note_part}"
    )


def show_bill_reminders(month_prefix: str | None = None) -> None:
    clean_month = validate_month_input(month_prefix)
    target_month = clean_month or date.today().strftime("%Y-%m")
    reminders = db.get_bill_reminders(month_prefix=target_month)
    print(f"\n=== Bill Reminders ({target_month}) ===")
    if not reminders:
        print("No recurring bills configured.")
        return

    paid_count = sum(1 for r in reminders if bool(r.get("is_paid")))
    unpaid_count = len(reminders) - paid_count
    print(f"Status Summary: {paid_count} PAID, {unpaid_count} UNPAID")
    for item in reminders:
        print(format_bill_reminder_line(item))


def print_startup_alerts() -> None:
    current_month = date.today().strftime("%Y-%m")
    reminders = db.get_bill_reminders(month_prefix=current_month)
    urgent = [
        r
        for r in reminders
        if not bool(r.get("is_paid"))
        and str(r.get("status", "UPCOMING")) != "UPCOMING"
    ]
    if not urgent:
        return

    print("\n=== Due Bill Alerts ===")
    for item in urgent:
        print(format_bill_reminder_line(item))


def show_savings_goals() -> None:
    goals = db.get_savings_goals()
    print("\n=== Savings Goals ===")
    if not goals:
        print("No savings goals set yet.")
        return

    for goal in goals:
        pct = _as_float(goal.get("pct_complete"))
        bar = format_goal_progress_bar(pct, width=20)
        status_tag = " [GOAL REACHED]" if bool(goal.get("completed")) else ""
        goal_id = _as_int(goal.get("id"))
        goal_name = str(goal.get("name", ""))
        saved_amt = _as_float(goal.get("saved_amount"))
        target_amt = _as_float(goal.get("target_amount"))
        rem_amt = _as_float(goal.get("remaining"))
        print(
            f"#{goal_id} | {goal_name} | {bar} {pct:5.1f}% | "
            f"Saved: {saved_amt:10,.2f} / "
            f"{target_amt:10,.2f} "
            f"(Remaining: {rem_amt:10,.2f}){status_tag}"
        )


def show_savings_contributions(
    month_prefix: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> None:
    clean_month = validate_month_input(month_prefix)
    clean_from, clean_to = validate_date_range_input(date_from, date_to)
    data: dict[str, Any] = _call_db(
        "get_savings_contributions",
        month_prefix=clean_month,
        date_from=clean_from,
        date_to=clean_to,
    )
    if clean_month:
        header = f"=== Savings Contributions ({clean_month}) ==="
    elif clean_from or clean_to:
        header = (
            f"=== Savings Contributions "
            f"({_format_range_label(clean_from, clean_to)}) ==="
        )
    else:
        header = "=== Savings Contributions (All Dates) ==="

    total_contributed = _as_float(data.get("total_contributed"))
    tx_count = _as_int(data.get("tx_count"))
    raw_items = data.get("contributions")

    print(f"\n{header}")
    print(f"Total Contributed : {total_contributed:10,.2f} ({tx_count} entries)")

    if not isinstance(raw_items, list) or not raw_items:
        print("No goal contributions found.")
        return

    print("--- Contribution Entries ---")
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        tx_id = _as_int(item.get("id"))
        tx_date = str(item.get("tx_date", ""))
        goal_name = str(item.get("goal_name", ""))
        amt_val = _as_float(item.get("amount"))
        note_str = str(item.get("note", ""))
        print(
            f"#{tx_id} | {tx_date} | {goal_name:<18} | "
            f"{amt_val:10,.2f} | {note_str}"
        )


def show_report(
    month_prefix: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    exclude_savings: bool = False,
) -> None:
    clean_month = validate_month_input(month_prefix)
    clean_from, clean_to = validate_date_range_input(date_from, date_to)
    suffix = " (Excl. Savings)" if exclude_savings else ""
    if clean_from or clean_to:
        report = db.get_period_report(
            date_from=clean_from,
            date_to=clean_to,
            exclude_savings=exclude_savings,
        )
        header = (
            f"=== Period Report ({_format_range_label(clean_from, clean_to)}){suffix} ==="
        )
    else:
        target_month = clean_month or date.today().strftime("%Y-%m")
        report = db.get_monthly_report(
            target_month, exclude_savings=exclude_savings
        )
        header = f"=== Monthly Report ({target_month}){suffix} ==="

    print(f"\n{header}")
    print(f"Transactions : {_as_int(report.get('tx_count'))}")
    print(f"Income       : {_as_float(report.get('income')):10,.2f}")
    print(f"Expenses     : {_as_float(report.get('expense')):10,.2f}")
    print(f"Net Savings  : {_as_float(report.get('net_savings')):10,.2f}")
    print(f"Savings Rate : {_as_float(report.get('savings_rate')):7.1f}%")

    raw_cats = report.get("categories")
    if isinstance(raw_cats, list) and raw_cats:
        print("--- Spending by Category ---")
        for item in raw_cats:
            if isinstance(item, dict):
                cat_name = str(item.get("category", ""))
                spent_val = _as_float(item.get("total_spent"))
                tx_cnt = _as_int(item.get("tx_count"))
                print(f"{cat_name:<17} | {spent_val:10,.2f} ({tx_cnt} entries)")


def show_weekly_breakdown(
    iso_week: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    exclude_savings: bool = False,
) -> None:
    clean_week = validate_iso_week_input(iso_week)
    clean_from, clean_to = validate_date_range_input(date_from, date_to)
    data = db.get_weekly_spending_breakdown(
        iso_week=clean_week,
        date_from=clean_from,
        date_to=clean_to,
        exclude_savings=exclude_savings,
    )
    suffix = " (Excl. Savings)" if exclude_savings else ""
    week_val = data.get("iso_week")
    if isinstance(week_val, str) and week_val:
        header = (
            f"=== Weekly Spending Breakdown ({week_val}: "
            f"{data.get('date_from', '')} to {data.get('date_to', '')}){suffix} ==="
        )
    elif clean_from or clean_to:
        header = (
            f"=== Weekly Spending Breakdown "
            f"({_format_range_label(clean_from, clean_to)}){suffix} ==="
        )
    else:
        header = f"=== Weekly Spending Breakdown (All Dates){suffix} ==="

    total_spent = _as_float(data.get("total_spent"))
    tx_count = _as_int(data.get("tx_count"))
    raw_weeks = data.get("weeks")

    print(f"\n{header}")
    print(f"Total Expenses : {total_spent:10,.2f} ({tx_count} entries)")

    if not isinstance(raw_weeks, list) or not raw_weeks:
        print("No weekly expense data found.")
        return

    for wk in raw_weeks:
        if not isinstance(wk, dict):
            continue
        w_code = str(wk.get("iso_week", ""))
        w_start = str(wk.get("week_start", ""))
        w_end = str(wk.get("week_end", ""))
        w_spent = _as_float(wk.get("total_spent"))
        w_cnt = _as_int(wk.get("tx_count"))
        print(
            f"\nWeek {w_code} ({w_start} to {w_end}) | "
            f"Spent: {w_spent:10,.2f} ({w_cnt} entries)"
        )
        cats = wk.get("categories")
        if isinstance(cats, list):
            for c in cats:
                if isinstance(c, dict):
                    c_name = str(c.get("category", ""))
                    c_spent = _as_float(c.get("total_spent"))
                    c_cnt = _as_int(c.get("tx_count"))
                    print(f"  {c_name:<15} | {c_spent:10,.2f} ({c_cnt} entries)")


def show_category_trend(
    category: str | None = None,
    months: int = 6,
    exclude_savings: bool = False,
) -> None:
    if months < 1:
        raise ValueError("Months must be at least 1.")
    clean_cat = category.strip() if category and category.strip() else None
    scope = clean_cat if clean_cat else "All Categories"
    suffix = " (Excl. Savings)" if exclude_savings else ""
    trend = db.get_category_spending_trend(
        category=clean_cat,
        months=months,
        exclude_savings=exclude_savings,
    )

    print(f"\n=== Spending Trend ({scope} - Last {months} Months){suffix} ===")
    if not trend:
        print("No spending trend data available.")
        return

    print(f"{'Month':<10} | {'Total Spent':>12} | {'Entries':>7} | {'MoM Change':>18}")
    print("-" * 56)
    for item in trend:
        m_str = str(item.get("month", ""))
        spent_val = _as_float(item.get("total_spent"))
        tx_cnt = _as_int(item.get("tx_count"))
        raw_delta = item.get("delta_amount")
        raw_pct = item.get("delta_pct")

        if raw_delta is None:
            mom_text = "baseline"
        else:
            d_amt = _as_float(raw_delta)
            sign = "+" if d_amt > 0 else ""
            if raw_pct is not None:
                d_pct = _as_float(raw_pct)
                mom_text = f"{sign}{d_amt:,.2f} ({sign}{d_pct:.1f}%)"
            else:
                mom_text = f"{sign}{d_amt:,.2f}"

        print(f"{m_str:<10} | {spent_val:12,.2f} | {tx_cnt:7d} | {mom_text:>18}")

    print("--- Trend Chart ---")
    print(
        db.format_category_trend_chart(
            category=clean_cat,
            months=months,
            exclude_savings=exclude_savings,
        )
    )


def show_transactions(
    tx_type: str | None = None,
    category: str | None = None,
    month_prefix: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> None:
    clean_month = validate_month_input(month_prefix)
    clean_from, clean_to = validate_date_range_input(date_from, date_to)
    filters: list[str] = []
    if tx_type:
        filters.append(f"type={tx_type}")
    if category:
        filters.append(f"category={category}")
    if clean_month:
        filters.append(f"month={clean_month}")
    if clean_from:
        filters.append(f"from={clean_from}")
    if clean_to:
        filters.append(f"to={clean_to}")

    header = (
        f"=== Transactions ({', '.join(filters)}) ==="
        if filters
        else "=== Transactions ==="
    )
    rows = db.list_filtered_transactions(
        tx_type=tx_type,
        category=category,
        month_prefix=clean_month,
        date_from=clean_from,
        date_to=clean_to,
    )
    print(f"\n{header}")
    if not rows:
        print("No matching transactions found.")
        return

    _print_transaction_rows(rows)


def handle_add() -> None:
    tx_type = input("Type (income/expense): ").strip()
    raw_amount = input("Amount: ").strip()
    category = input("Category: ").strip()
    default_date = date.today().isoformat()
    raw_date = input(f"Date YYYY-MM-DD [{default_date}]: ").strip()
    tx_date = raw_date or default_date
    note = input("Note (optional): ").strip()

    try:
        amount = float(raw_amount)
    except ValueError:
        print("Invalid amount. Please enter a valid number.")
        return

    try:
        validate_date_range_input(tx_date, None)
        matches = db.find_matching_transactions(tx_type, amount, category, tx_date, note)
        if matches:
            print(
                f"Warning: Found {len(matches)} matching transaction(s) with the same details."
            )
            confirm = input("Add duplicate transaction anyway? (y/N): ").strip().lower()
            if confirm != "y":
                print("Transaction cancelled.")
                return

        tx_id = db.add_transaction(tx_type, amount, category, tx_date, note)
        print(f"Saved transaction #{tx_id}.")
    except ValueError as exc:
        print(f"Error: {exc}")


def handle_list() -> None:
    show_transactions()


def handle_filter() -> None:
    tx_type = input("Filter type (income/expense or Enter for all): ").strip() or None
    category = input("Filter category (or Enter for all): ").strip() or None
    month = input("Filter month YYYY-MM (or Enter for all): ").strip() or None
    date_from = input("From date YYYY-MM-DD (or Enter for none): ").strip() or None
    date_to = input("To date YYYY-MM-DD (or Enter for none): ").strip() or None
    try:
        show_transactions(
            tx_type=tx_type,
            category=category,
            month_prefix=month,
            date_from=date_from,
            date_to=date_to,
        )
    except ValueError as exc:
        print(f"Error: {exc}")


def handle_search() -> None:
    keyword = input("Search keyword (category or note): ").strip()
    rows = db.search_transactions(keyword)
    print(f"\n=== Search Results for '{keyword}' ===")
    if not rows:
        print("No matching transactions found.")
        return
    _print_transaction_rows(rows)


def handle_update() -> None:
    raw_id = input("Transaction ID to update: ").strip()
    try:
        tx_id = int(raw_id)
    except ValueError:
        print("Invalid ID.")
        return

    tx_type = input("New type (income/expense): ").strip()
    raw_amount = input("New amount: ").strip()
    category = input("New category: ").strip()
    tx_date = input("New date YYYY-MM-DD: ").strip()
    note = input("New note (optional): ").strip()

    try:
        amount = float(raw_amount)
    except ValueError:
        print("Invalid amount.")
        return

    try:
        validate_date_range_input(tx_date, None)
        if db.update_transaction(tx_id, tx_type, amount, category, tx_date, note):
            print(f"Updated transaction #{tx_id}.")
        else:
            print(f"Transaction #{tx_id} not found.")
    except ValueError as exc:
        print(f"Error: {exc}")


def handle_delete() -> None:
    raw_id = input("Transaction ID to delete: ").strip()
    try:
        tx_id = int(raw_id)
    except ValueError:
        print("Invalid ID.")
        return

    if db.delete_transaction(tx_id):
        print(f"Deleted transaction #{tx_id}.")
    else:
        print(f"Transaction #{tx_id} not found.")


def _prompt_bulk_filters() -> (
    tuple[str | None, str | None, str | None, str | None, str | None]
):
    tx_type = input("Filter type (income/expense or Enter for all): ").strip() or None
    category = input("Filter category (or Enter for all): ").strip() or None
    month = input("Filter month YYYY-MM (or Enter for all): ").strip() or None
    date_from = input("From date YYYY-MM-DD (or Enter for none): ").strip() or None
    date_to = input("To date YYYY-MM-DD (or Enter for none): ").strip() or None
    return tx_type, category, month, date_from, date_to


def _print_bulk_preview(preview: dict[str, Any]) -> bool:
    cnt = _as_int(preview.get("count"))
    total_amt = _as_float(preview.get("total_amount"))
    raw_rows = preview.get("rows")
    print(
        f"\n=== Bulk Preview ({cnt} matching transaction(s), Total: {total_amt:,.2f}) ==="
    )
    if cnt == 0 or not isinstance(raw_rows, list):
        print("No matching transactions found.")
        return False

    typed_rows = [r for r in raw_rows if isinstance(r, dict)]
    _print_transaction_rows(typed_rows)
    return True


def handle_bulk_actions() -> None:
    print("\n--- Bulk Transaction Actions ---")
    print("1. Bulk delete matching transactions")
    print("2. Bulk reassign category for matching transactions")
    sub = input("Choose (1-2): ").strip()

    if sub not in ("1", "2"):
        print("Invalid choice.")
        return

    tx_type, category, month, date_from, date_to = _prompt_bulk_filters()
    try:
        clean_month = validate_month_input(month)
        clean_from, clean_to = validate_date_range_input(date_from, date_to)
        preview = db.preview_bulk_transactions(
            tx_type=tx_type,
            category=category,
            month_prefix=clean_month,
            date_from=clean_from,
            date_to=clean_to,
        )
    except ValueError as exc:
        print(f"Error: {exc}")
        return

    has_matches = _print_bulk_preview(preview)
    if not has_matches:
        return

    if sub == "1":
        confirm = (
            input(
                f"Delete {_as_int(preview.get('count'))} matching transaction(s)? (y/N): "
            )
            .strip()
            .lower()
        )
        if confirm != "y":
            print("Bulk delete cancelled.")
            return
        try:
            res = db.bulk_delete_transactions(
                tx_type=tx_type,
                category=category,
                month_prefix=clean_month,
                date_from=clean_from,
                date_to=clean_to,
            )
            print(
                f"Deleted {_as_int(res.get('deleted_count'))} transaction(s) "
                f"(Total: {_as_float(res.get('total_amount')):,.2f})."
            )
        except ValueError as exc:
            print(f"Error: {exc}")
    else:
        new_category = input("New category name: ").strip()
        if not new_category:
            print("Bulk category reassign cancelled.")
            return
        confirm = (
            input(
                f"Reassign {_as_int(preview.get('count'))} transaction(s) to '{new_category}'? (y/N): "
            )
            .strip()
            .lower()
        )
        if confirm != "y":
            print("Bulk category reassign cancelled.")
            return
        try:
            res = db.bulk_reassign_category(
                new_category=new_category,
                tx_type=tx_type,
                category=category,
                month_prefix=clean_month,
                date_from=clean_from,
                date_to=clean_to,
            )
            print(
                f"Reassigned {_as_int(res.get('updated_count'))} transaction(s) "
                f"to '{res.get('new_category', new_category)}'."
            )
        except ValueError as exc:
            print(f"Error: {exc}")


def handle_set_budget() -> None:
    category = input("Budget category: ").strip()
    raw_limit = input("Monthly budget limit: ").strip()
    try:
        limit_val = float(raw_limit)
    except ValueError:
        print("Invalid amount.")
        return
    try:
        db.set_budget(category, limit_val)
        print(f"Saved budget for '{category}': {limit_val:,.2f}.")
    except ValueError as exc:
        print(f"Error: {exc}")


def handle_view_budgets() -> None:
    month = input("Month YYYY-MM (or Enter for current month): ").strip() or None
    date_from = input("From date YYYY-MM-DD (or Enter for none): ").strip() or None
    date_to = input("To date YYYY-MM-DD (or Enter for none): ").strip() or None
    try:
        show_budgets(month_prefix=month, date_from=date_from, date_to=date_to)
    except ValueError as exc:
        print(f"Error: {exc}")


def handle_spending_chart() -> None:
    month = input("Month YYYY-MM (or Enter for all dates): ").strip() or None
    date_from = input("From date YYYY-MM-DD (or Enter for none): ").strip() or None
    date_to = input("To date YYYY-MM-DD (or Enter for none): ").strip() or None
    try:
        clean_month = validate_month_input(month)
        clean_from, clean_to = validate_date_range_input(date_from, date_to)
        print("\n=== Spending Chart ===")
        print(
            db.format_spending_chart(
                month_prefix=clean_month, date_from=clean_from, date_to=clean_to
            )
        )
    except ValueError as exc:
        print(f"Error: {exc}")


def handle_report() -> None:
    choice = (
        input("Report type - (m)onthly, (p)eriod, or (w)eekly [m]: ").strip().lower()
        or "m"
    )
    try:
        if choice.startswith("w"):
            iso_week = (
                input("ISO week YYYY-Www (or Enter for date range/all): ").strip()
                or None
            )
            if iso_week:
                show_weekly_breakdown(iso_week=iso_week)
            else:
                date_from = input("From date YYYY-MM-DD (or Enter): ").strip() or None
                date_to = input("To date YYYY-MM-DD (or Enter): ").strip() or None
                show_weekly_breakdown(date_from=date_from, date_to=date_to)
        elif choice.startswith("p"):
            date_from = input("From date YYYY-MM-DD (or Enter): ").strip() or None
            date_to = input("To date YYYY-MM-DD (or Enter): ").strip() or None
            show_report(date_from=date_from, date_to=date_to)
        else:
            month = input("Month YYYY-MM (or Enter for current month): ").strip() or None
            show_report(month_prefix=month)
    except ValueError as exc:
        print(f"Error: {exc}")


def handle_category_trend() -> None:
    category = input("Category (or Enter for all categories): ").strip() or None
    raw_months = input("Number of months [6]: ").strip()
    try:
        months = int(raw_months) if raw_months else 6
        show_category_trend(category=category, months=months)
    except ValueError as exc:
        print(f"Error: {exc}")


def handle_export_csv() -> None:
    default_file = str(Path("transactions_export.csv"))
    raw_path = input(f"Export CSV path [{default_file}]: ").strip() or default_file
    tx_type = input("Filter type (income/expense or Enter for all): ").strip() or None
    category = input("Filter category (or Enter for all): ").strip() or None
    month = input("Filter month YYYY-MM (or Enter for all): ").strip() or None
    date_from = input("From date YYYY-MM-DD (or Enter for none): ").strip() or None
    date_to = input("To date YYYY-MM-DD (or Enter for none): ").strip() or None
    try:
        clean_month = validate_month_input(month)
        clean_from, clean_to = validate_date_range_input(date_from, date_to)
        matched_rows = db.list_filtered_transactions(
            tx_type=tx_type,
            category=category,
            month_prefix=clean_month,
            date_from=clean_from,
            date_to=clean_to,
        )
        out_path: Path = _call_db(
            "export_transactions_to_csv",
            raw_path,
            tx_type=tx_type,
            category=category,
            month_prefix=clean_month,
            date_from=clean_from,
            date_to=clean_to,
        )
        print(f"Exported {len(matched_rows)} transaction(s) to {out_path}.")
    except ValueError as exc:
        print(f"Error: {exc}")


def handle_import_csv() -> None:
    raw_path = input("CSV file path to import: ").strip()
    if not raw_path:
        print("Import cancelled.")
        return
    try:
        res: dict[str, Any] = _call_db("import_transactions_from_csv", raw_path)
        imported_cnt = _as_int(res.get("imported_count"))
        skipped_cnt = _as_int(res.get("skipped_count"))
        print(
            f"Imported {imported_cnt} transaction(s); "
            f"skipped {skipped_cnt} row(s)."
        )
        raw_errors = res.get("errors")
        if isinstance(raw_errors, list):
            for err in raw_errors:
                if isinstance(err, dict):
                    print(f"  Row {err.get('row')}: {err.get('error')}")
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}")


def handle_recurring_bills() -> None:
    print("\n--- Recurring Bills ---")
    print("1. View bill reminders (with PAID / UNPAID status)")
    print("2. Add recurring bill")
    print("3. Log / mark bill payment")
    print("4. Delete recurring bill")
    print("5. Edit recurring bill")
    sub = input("Choose (1-5): ").strip()

    if sub == "1":
        month = input("Month YYYY-MM (or Enter for current month): ").strip() or None
        try:
            show_bill_reminders(month_prefix=month)
        except ValueError as exc:
            print(f"Error: {exc}")
    elif sub == "2":
        name = input("Bill name: ").strip()
        raw_amt = input("Amount: ").strip()
        category = input("Category: ").strip()
        raw_day = input("Due day (1-31): ").strip()
        note = input("Note (optional): ").strip()
        try:
            bill_id = db.add_recurring_bill(
                name, float(raw_amt), category, int(raw_day), note
            )
            print(f"Added recurring bill #{bill_id}.")
        except ValueError as exc:
            print(f"Error: {exc}")
    elif sub == "3":
        current_month = date.today().strftime("%Y-%m")
        show_bill_reminders(month_prefix=current_month)
        raw_id = input("Bill ID to pay: ").strip()
        try:
            bill_id = int(raw_id)
        except ValueError:
            print("Invalid bill ID.")
            return
        reminders = db.get_bill_reminders(month_prefix=current_month)
        chosen = next(
            (r for r in reminders if _as_int(r.get("id")) == bill_id),
            None,
        )
        if chosen and bool(chosen.get("is_paid")):
            confirm = (
                input(
                    f"'{chosen.get('name', '')}' is already [PAID] for {current_month}. "
                    "Log another payment anyway? (y/N): "
                )
                .strip()
                .lower()
            )
            if confirm != "y":
                print("Cancelled.")
                return
        default_date = date.today().isoformat()
        tx_date = (
            input(f"Payment date YYYY-MM-DD [{default_date}]: ").strip() or default_date
        )
        note_in = input("Payment note (or Enter for default): ").strip()
        note_override = note_in if note_in else None
        try:
            validate_date_range_input(tx_date, None)
            tx_id = db.pay_recurring_bill(
                bill_id, tx_date=tx_date, note_override=note_override
            )
            print(f"Logged bill payment as transaction #{tx_id} [PAID].")
        except ValueError as exc:
            print(f"Error: {exc}")
    elif sub == "4":
        raw_id = input("Bill ID to delete: ").strip()
        try:
            bill_id = int(raw_id)
        except ValueError:
            print("Invalid bill ID.")
            return
        if db.delete_recurring_bill(bill_id):
            print(f"Deleted recurring bill #{bill_id}.")
        else:
            print(f"Recurring bill #{bill_id} not found.")
    elif sub == "5":
        bills = db.list_recurring_bills()
        if bills:
            print("\nConfigured Recurring Bills:")
            for b in bills:
                print(
                    f"#{_as_int(b.get('id'))} | {b.get('name', '')} | "
                    f"Amount: {_as_float(b.get('amount')):10,.2f} | "
                    f"Category: {b.get('category', '')} | Due Day: {_as_int(b.get('due_day'))}"
                )
        raw_id = input("Bill ID to edit: ").strip()
        try:
            bill_id = int(raw_id)
        except ValueError:
            print("Invalid bill ID.")
            return
        name = input("New bill name: ").strip()
        raw_amt = input("New amount: ").strip()
        category = input("New category: ").strip()
        raw_day = input("New due day (1-31): ").strip()
        note = input("New note (optional): ").strip()
        try:
            amt_val = float(raw_amt)
            day_val = int(raw_day)
        except ValueError:
            print("Invalid amount or due day.")
            return
        try:
            if db.update_recurring_bill(bill_id, name, amt_val, category, day_val, note):
                print(f"Updated recurring bill #{bill_id}.")
            else:
                print(f"Recurring bill #{bill_id} not found.")
        except ValueError as exc:
            print(f"Error: {exc}")
    else:
        print("Invalid choice.")


def handle_view_savings_contributions() -> None:
    month = input("Filter month YYYY-MM (or Enter for all/date range): ").strip() or None
    date_from: str | None = None
    date_to: str | None = None
    if not month:
        date_from = input("From date YYYY-MM-DD (or Enter for none): ").strip() or None
        date_to = input("To date YYYY-MM-DD (or Enter for none): ").strip() or None
    try:
        show_savings_contributions(
            month_prefix=month,
            date_from=date_from,
            date_to=date_to,
        )
    except ValueError as exc:
        print(f"Error: {exc}")


def handle_savings_goals() -> None:
    print("\n--- Savings Goals ---")
    print("1. View savings goals & progress bars")
    print("2. Create or update savings goal target")
    print("3. Contribute to savings goal")
    print("4. Delete savings goal")
    print("5. View savings contributions")
    sub = input("Choose (1-5): ").strip()

    if sub == "1":
        show_savings_goals()
    elif sub == "2":
        name = input("Goal name: ").strip()
        raw_target = input("Target amount: ").strip()
        try:
            goal_id = db.set_savings_goal(name, float(raw_target))
            print(f"Saved goal #{goal_id} ('{name}').")
        except ValueError as exc:
            print(f"Error: {exc}")
    elif sub == "3":
        show_savings_goals()
        raw_id = input("Goal ID to contribute to: ").strip()
        raw_amt = input("Contribution amount: ").strip()
        default_date = date.today().isoformat()
        tx_date = input(f"Date YYYY-MM-DD [{default_date}]: ").strip() or default_date
        log_choice = input("Log as 'Savings' expense transaction? (Y/n): ").strip().lower()
        log_tx = log_choice != "n"
        try:
            validate_date_range_input(tx_date, None)
            updated = db.contribute_to_goal(
                int(raw_id), float(raw_amt), tx_date=tx_date, log_transaction=log_tx
            )
            goal_name = str(updated.get("name", ""))
            saved_amt = _as_float(updated.get("saved_amount"))
            target_amt = _as_float(updated.get("target_amount"))
            pct_val = _as_float(updated.get("pct_complete"))
            print(
                f"Updated '{goal_name}': {saved_amt:,.2f} / "
                f"{target_amt:,.2f} ({pct_val:.1f}%)."
            )
        except ValueError as exc:
            print(f"Error: {exc}")
    elif sub == "4":
        raw_id = input("Goal ID to delete: ").strip()
        try:
            goal_id = int(raw_id)
        except ValueError:
            print("Invalid goal ID.")
            return
        if _call_db("delete_savings_goal", goal_id):
            print(f"Deleted savings goal #{goal_id}.")
        else:
            print(f"Savings goal #{goal_id} not found.")
    elif sub == "5":
        handle_view_savings_contributions()
    else:
        print("Invalid choice.")


def handle_backup_restore() -> None:
    print("\n--- Backup & Restore ---")
    print("1. Create database backup")
    print("2. List available backups")
    print("3. Restore database from backup")
    sub = input("Choose (1-3): ").strip()

    if sub == "1":
        path: Path = _call_db("backup_database")
        print(f"Backup created: {path}")
    elif sub == "2":
        files: list[Path] = _call_db("list_backups")
        if not files:
            print("No backups found.")
        else:
            print("\nAvailable backups:")
            for idx, item in enumerate(files, start=1):
                print(f"  {idx}. {item.name}")
    elif sub == "3":
        files: list[Path] = _call_db("list_backups")
        if not files:
            print("No backups available to restore.")
            return
        print("\nAvailable backups:")
        for idx, item in enumerate(files, start=1):
            print(f"  {idx}. {item.name}")
        choice = input("Enter backup number or filename: ").strip()
        if not choice:
            print("Restore cancelled.")
            return
        selected_name: str | None = None
        if choice.isdigit():
            pos = int(choice)
            if 1 <= pos <= len(files):
                selected_name = files[pos - 1].name
        if selected_name is None:
            selected_name = choice
        confirm = (
            input(
                f"Restore database from '{selected_name}'? This overwrites current data. (y/N): "
            )
            .strip()
            .lower()
        )
        if confirm != "y":
            print("Restore cancelled.")
            return
        try:
            restored: Path = _call_db("restore_database", selected_name)
            print(f"Database restored to {restored}.")
        except FileNotFoundError as exc:
            print(f"Error: {exc}")
    else:
        print("Invalid choice.")


def print_menu() -> None:
    print("\n================ Personal Finance Tracker ================")
    print(" 1. Add transaction")
    print(" 2. List all transactions")
    print(" 3. Filter transactions")
    print(" 4. Search transactions")
    print(" 5. Update transaction")
    print(" 6. Delete transaction")
    print(" 7. View summary & category totals")
    print(" 8. Set monthly budget")
    print(" 9. View budget status & chart")
    print("10. View spending chart")
    print("11. View report (monthly / period / weekly)")
    print("12. View category spending trend")
    print("13. Export transactions to CSV")
    print("14. Import transactions from CSV")
    print("15. Manage recurring bills")
    print("16. Manage savings goals")
    print("17. Bulk transaction actions")
    print("18. Backup & restore database")
    print("19. View net worth summary")
    print("20. View savings contributions")
    print(" 0. Exit")
    print("==========================================================")


def interactive_loop() -> None:
    db.init_db()
    print_startup_alerts()
    while True:
        print_menu()
        choice = input("Select an option: ").strip()
        if choice == "1":
            handle_add()
        elif choice == "2":
            handle_list()
        elif choice == "3":
            handle_filter()
        elif choice == "4":
            handle_search()
        elif choice == "5":
            handle_update()
        elif choice == "6":
            handle_delete()
        elif choice == "7":
            show_summary()
        elif choice == "8":
            handle_set_budget()
        elif choice == "9":
            handle_view_budgets()
        elif choice == "10":
            handle_spending_chart()
        elif choice == "11":
            handle_report()
        elif choice == "12":
            handle_category_trend()
        elif choice == "13":
            handle_export_csv()
        elif choice == "14":
            handle_import_csv()
        elif choice == "15":
            handle_recurring_bills()
        elif choice == "16":
            handle_savings_goals()
        elif choice == "17":
            handle_bulk_actions()
        elif choice == "18":
            handle_backup_restore()
        elif choice == "19":
            show_net_worth()
        elif choice == "20":
            handle_view_savings_contributions()
        elif choice == "0":
            print("Goodbye.")
            break
        else:
            print("Invalid option. Please try again.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Personal Finance Tracker CLI"
    )
    parser.add_argument("--summary", action="store_true", help="Show financial summary")
    parser.add_argument(
        "--net-worth", action="store_true", help="Show net worth summary"
    )
    parser.add_argument("--budgets", action="store_true", help="Show budget status")
    parser.add_argument("--goals", action="store_true", help="Show savings goals")
    parser.add_argument(
        "--contributions",
        action="store_true",
        help="Show goal savings contributions",
    )
    parser.add_argument(
        "--reminders", action="store_true", help="Show recurring bill reminders"
    )
    parser.add_argument("--report", action="store_true", help="Show monthly/period report")
    parser.add_argument("--weekly", action="store_true", help="Show weekly breakdown")
    parser.add_argument("--week", type=str, default=None, help="ISO week YYYY-Www")
    parser.add_argument("--trend", action="store_true", help="Show category spending trend")
    parser.add_argument("--category", type=str, default=None, help="Category filter")
    parser.add_argument(
        "--months", type=int, default=6, help="Number of months for trend"
    )
    parser.add_argument("--month", type=str, default=None, help="Month prefix YYYY-MM")
    parser.add_argument(
        "--from", dest="date_from", type=str, default=None, help="Start date YYYY-MM-DD"
    )
    parser.add_argument(
        "--to", dest="date_to", type=str, default=None, help="End date YYYY-MM-DD"
    )
    parser.add_argument(
        "--type", dest="tx_type", type=str, default=None, help="income/expense"
    )
    parser.add_argument(
        "--transactions",
        action="store_true",
        help="List transactions (narrow with --type, --category, --month, --from, --to)",
    )
    parser.add_argument(
        "--export-csv", dest="export_csv", type=str, default=None, help="Export CSV path"
    )
    parser.add_argument(
        "--exclude-savings",
        action="store_true",
        help="Exclude goal contribution savings transactions from summaries and reports",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    has_flag = any(
        [
            args.summary,
            args.net_worth,
            args.budgets,
            args.goals,
            args.contributions,
            args.reminders,
            args.report,
            args.weekly,
            bool(args.week),
            args.trend,
            args.transactions,
            bool(args.export_csv),
        ]
    )

    if not has_flag:
        interactive_loop()
        return 0

    try:
        clean_month = validate_month_input(args.month)
        clean_from, clean_to = validate_date_range_input(args.date_from, args.date_to)
        clean_week = validate_iso_week_input(args.week)
        excl_sav = bool(args.exclude_savings)

        if args.export_csv:
            matched_rows = db.list_filtered_transactions(
                tx_type=args.tx_type,
                category=args.category,
                month_prefix=clean_month,
                date_from=clean_from,
                date_to=clean_to,
            )
            out_path: Path = _call_db(
                "export_transactions_to_csv",
                args.export_csv,
                tx_type=args.tx_type,
                category=args.category,
                month_prefix=clean_month,
                date_from=clean_from,
                date_to=clean_to,
            )
            print(f"Exported {len(matched_rows)} transaction(s) to {out_path}.")
        if args.transactions:
            show_transactions(
                tx_type=args.tx_type,
                category=args.category,
                month_prefix=clean_month,
                date_from=clean_from,
                date_to=clean_to,
            )
        if args.summary:
            show_summary(
                date_from=clean_from,
                date_to=clean_to,
                exclude_savings=excl_sav,
            )
        if args.net_worth:
            show_net_worth(
                date_from=clean_from,
                date_to=clean_to,
                exclude_savings=excl_sav,
            )
        if args.budgets:
            show_budgets(
                month_prefix=clean_month,
                date_from=clean_from,
                date_to=clean_to,
            )
        if args.goals:
            show_savings_goals()
        if args.contributions:
            show_savings_contributions(
                month_prefix=clean_month,
                date_from=clean_from,
                date_to=clean_to,
            )
        if args.reminders:
            show_bill_reminders(month_prefix=clean_month)
        if args.report:
            show_report(
                month_prefix=clean_month,
                date_from=clean_from,
                date_to=clean_to,
                exclude_savings=excl_sav,
            )
        if args.weekly or clean_week:
            show_weekly_breakdown(
                iso_week=clean_week,
                date_from=clean_from,
                date_to=clean_to,
                exclude_savings=excl_sav,
            )
        if args.trend:
            show_category_trend(
                category=args.category,
                months=args.months,
                exclude_savings=excl_sav,
            )
    except ValueError as exc:
        print(f"Error: {exc}")
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())