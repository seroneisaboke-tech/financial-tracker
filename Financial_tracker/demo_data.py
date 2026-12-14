"""Sample data for the public demo.

Everything is generated relative to "today", so the demo always shows the last
three months with a realistic mix of income, spending, bills, budgets and
savings goals. The numbers are made up. Amounts carry no currency symbol.
"""

from __future__ import annotations

import calendar
from datetime import date
from pathlib import Path
import random

import db

_TABLES = (
    "goal_contributions",
    "transactions",
    "budgets",
    "recurring_bills",
    "savings_goals",
)


def _shift_month(today: date, months_back: int) -> tuple[int, int]:
    index = today.year * 12 + (today.month - 1) - months_back
    return index // 12, index % 12 + 1


def _day(year: int, month: int, day: int, today: date) -> date | None:
    """The date for `day` of that month, or None if it is still in the future."""
    last_day = calendar.monthrange(year, month)[1]
    candidate = date(year, month, min(day, last_day))
    return candidate if candidate <= today else None


def clear_all_data() -> None:
    """Remove every record from the current database."""
    db.init_db()
    with db._session() as conn:
        for table in _TABLES:
            conn.execute(f"DELETE FROM {table}")


def load_sample_data(today: date | None = None, seed: int = 7) -> dict[str, int]:
    """Replace the current database's contents with sample data.

    The same `today` and `seed` always give the same data.
    """
    today = today or date.today()
    rng = random.Random(seed)
    clear_all_data()

    bills = [
        ("Rent", 1200.0, "Housing", 2, "Apartment"),
        ("Internet", 60.0, "Utilities", 8, "Fiber plan"),
        ("Electricity", 85.0, "Utilities", 15, "Monthly bill"),
        ("Phone", 30.0, "Utilities", 20, "Mobile plan"),
    ]
    bill_ids = [
        (due_day, db.add_recurring_bill(name, amount, category, due_day, note))
        for name, amount, category, due_day, note in bills
    ]

    for category, limit in (
        ("Groceries", 500.0),
        ("Transport", 150.0),
        ("Dining out", 150.0),
        ("Entertainment", 120.0),
    ):
        db.set_budget(category, limit)

    emergency_id = db.set_savings_goal("Emergency fund", 5000.0)
    laptop_id = db.set_savings_goal("New laptop", 1800.0)

    grocery_notes = ["Weekly shop", "Supermarket", "Fresh produce", "Market"]
    transport_notes = ["Bus fare", "Taxi", "Fuel", "Train ticket"]
    dining_notes = ["Lunch with friends", "Takeaway", "Coffee and cake", "Dinner out"]
    fun_notes = ["Cinema", "Concert ticket", "Book", "Game"]

    for months_back in (2, 1, 0):
        year, month = _shift_month(today, months_back)

        def add(
            tx_type: str, amount: float, category: str, day: int, note: str
        ) -> None:
            when = _day(year, month, day, today)
            if when is not None:
                db.add_transaction(tx_type, round(amount, 2), category, when.isoformat(), note)

        add("income", 4500.0, "Salary", 1, "Monthly salary")
        if months_back != 1:
            add("income", 600.0, "Freelance", 18, "Side project invoice")

        for due_day, bill_id in bill_ids:
            when = _day(year, month, due_day, today)
            if when is not None:
                db.pay_recurring_bill(bill_id, tx_date=when.isoformat())

        for day in (4, 11, 18, 25):
            add("expense", rng.uniform(85, 140), "Groceries", day, rng.choice(grocery_notes))
        for day in sorted(rng.sample(range(1, 29), 6)):
            add("expense", rng.uniform(8, 28), "Transport", day, rng.choice(transport_notes))
        for day in sorted(rng.sample(range(1, 29), 4)):
            add("expense", rng.uniform(25, 55), "Dining out", day, rng.choice(dining_notes))
        for day in sorted(rng.sample(range(1, 29), 2)):
            add("expense", rng.uniform(10, 45), "Entertainment", day, rng.choice(fun_notes))
        add("expense", 12.99, "Entertainment", 5, "Streaming subscription")
        if months_back == 1:
            add("expense", 40.0, "Health", 14, "Pharmacy")

        for goal_id, amount, day in ((emergency_id, 300.0, 3), (laptop_id, 150.0, 10)):
            when = _day(year, month, day, today)
            if when is not None:
                db.contribute_to_goal(
                    goal_id, amount, tx_date=when.isoformat(), log_transaction=True
                )

    return {
        "transactions": len(db.list_transactions()),
        "budgets": len(db.get_budget_status(today.strftime("%Y-%m"))),
        "bills": len(db.list_recurring_bills()),
        "goals": len(db.get_savings_goals()),
    }


def new_demo_database(path: Path | str, today: date | None = None) -> Path:
    """Create a fresh sample database at `path` and make this thread use it."""
    target = Path(path)
    if target.exists():
        target.unlink()
    getattr(db, "use_database")(target)
    load_sample_data(today=today)
    return target