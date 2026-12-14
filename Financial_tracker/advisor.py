"""A rule-based money assistant. It is NOT a language model: it reads the tracker's own
numbers and applies simple, well-known rules (the 50/30/20 guideline), so it costs nothing,
works offline and cannot be talked into doing something it was not built to do.
It only reads data. It never changes anything and never moves money.
"""

from __future__ import annotations

import re

import db
import fx

NEEDS = {"housing", "rent", "utilities", "groceries", "food", "transport", "fuel", "health", "insurance", "bills", "education"}
WANTS = {"dining out", "dining", "entertainment", "shopping", "subscriptions", "travel", "fun", "hobbies"}
MAX_QUESTION_LEN = 200
HELP = [
    "I can look at your tracker and help with:",
    "- 'How should I use my salary?' (a 50/30/20 plan)",
    "- 'Review my spending' or 'What is my biggest expense?'",
    "- 'How can I save more?'",
    "- 'Any bills due?' or 'How are my goals?'",
    "- 'Convert 100 USD to KES' or 'USD to EUR rate'",
    "I only read your data. I cannot move money.",
]


def kind_of(category: str) -> str:
    name = category.strip().lower()
    if name == "savings":
        return "savings"
    if name in NEEDS:
        return "needs"
    if name in WANTS:
        return "wants"
    return "other"


def review(month: str) -> dict:
    """Numbers and findings for one month."""
    report = db.get_monthly_report(month)
    income = report["income"]
    groups = {"needs": 0.0, "wants": 0.0, "savings": 0.0, "other": 0.0}
    for item in report["categories"]:
        groups[kind_of(item["category"])] += float(item["total_spent"])
    top = report["categories"][0] if report["categories"] else None
    over = [b for b in db.get_budget_status(month) if b["over_budget"]]
    unpaid = [b for b in db.get_bill_reminders(month_prefix=month) if not b["is_paid"]]
    goals = [g for g in db.get_savings_goals() if not g["completed"]]
    return {
        "income": income, "expense": report["expense"], "groups": groups, "top": top,
        "over": over, "unpaid": unpaid, "goals": goals, "savings_rate": report["savings_rate"],
    }


def plan(income: float) -> dict:
    return {"needs": round(income * 0.5, 2), "wants": round(income * 0.3, 2), "savings": round(income * 0.2, 2)}


def _m(value: float, symbol: str) -> str:
    return f"{symbol}{value:,.2f}"


def salary_plan(month: str, symbol: str) -> list[str]:
    info = review(month)
    income = info["income"]
    if income <= 0:
        return ["I can't see any income for this month yet. Add it on the Dashboard under 'Edit monthly income', then ask me again."]
    target = plan(income)
    lines = [
        f"Income for {month}: {_m(income, symbol)}. A common starting point is 50/30/20:",
        f"- Needs (rent, food, transport, bills): about {_m(target['needs'], symbol)}",
        f"- Wants (eating out, fun): about {_m(target['wants'], symbol)}",
        f"- Savings and goals: about {_m(target['savings'], symbol)}",
        "Compared with what you actually did this month:",
    ]
    g = info["groups"]
    for label, key in (("Needs", "needs"), ("Wants", "wants"), ("Savings", "savings")):
        lines.append(f"- {label}: {_m(g[key], symbol)} ({g[key] / income * 100:.0f}% of income, target {int(target[key] / income * 100)}%)")
    if g["other"] > 0:
        lines.append(f"- Other categories: {_m(g['other'], symbol)} ({g['other'] / income * 100:.0f}%)")
    lines.extend(_findings(info, symbol))
    lines.append("This is a general guideline, not financial advice. Adjust it to your life.")
    return lines


def _findings(info: dict, symbol: str) -> list[str]:
    income, g = info["income"], info["groups"]
    out: list[str] = []
    if income <= 0:
        return out
    if g["needs"] > income * 0.5:
        out.append(f"Needs take {g['needs'] / income * 100:.0f}% of income, above the 50% guide. Housing and bills are usually the place to look.")
    if g["wants"] > income * 0.3:
        out.append(f"Wants take {g['wants'] / income * 100:.0f}% of income, above the 30% guide.")
    gap = income * 0.2 - g["savings"]
    if gap > 0:
        out.append(f"You are {_m(gap, symbol)} short of saving 20% this month. Setting that aside first, on payday, makes it easier.")
    else:
        out.append("You are at or above the 20% savings guide. Well done.")
    for b in info["over"]:
        out.append(f"{b['category']} is over its budget by {_m(-b['remaining'], symbol)}.")
    return out


def spending_review(month: str, symbol: str) -> list[str]:
    info = review(month)
    if info["expense"] <= 0:
        return [f"No spending recorded for {month} yet."]
    lines = [f"Spending for {month}: {_m(info['expense'], symbol)} in total."]
    top = info["top"]
    lines.append(f"Biggest category: {top['category']} at {_m(top['total_spent'], symbol)} ({top['total_spent'] / info['expense'] * 100:.0f}% of spending).")
    report = db.get_monthly_report(month)
    for item in report["categories"][1:4]:
        lines.append(f"- {item['category']}: {_m(item['total_spent'], symbol)}")
    lines.extend(_findings(info, symbol))
    return lines


def saving_tips(month: str, symbol: str) -> list[str]:
    info = review(month)
    if info["income"] <= 0:
        return ["Add your income first (Dashboard, 'Edit monthly income') so I can size a savings target."]
    gap = info["income"] * 0.2 - info["groups"]["savings"]
    lines = [f"Savings this month: {_m(info['groups']['savings'], symbol)} ({info['savings_rate']:.0f}% net rate on income)."]
    lines.append(f"To reach the 20% guide you would set aside {_m(max(gap, 0), symbol)} more." if gap > 0 else "You already meet the 20% guide.")
    wants = sorted((i for i in db.get_monthly_report(month)["categories"] if kind_of(i["category"]) in ("wants", "other")), key=lambda i: -i["total_spent"])
    if wants:
        lines.append(f"Easiest place to trim: {wants[0]['category']} ({_m(wants[0]['total_spent'], symbol)}). Cutting a quarter frees {_m(wants[0]['total_spent'] / 4, symbol)}.")
    for goal in info["goals"][:2]:
        lines.append(f"Goal '{goal['name']}': {goal['pct_complete']:.0f}% done, {_m(goal['remaining'], symbol)} to go.")
    return lines


def bills_and_goals(month: str, symbol: str, which: str) -> list[str]:
    info = review(month)
    if which == "bills":
        if not info["unpaid"]:
            return [f"All recurring bills for {month} look paid."]
        return [f"Unpaid bills for {month}:"] + [f"- {b['name']}: {_m(b['amount'], symbol)}, due {b['due_date']} ({b['status']})" for b in info["unpaid"]]
    goals = db.get_savings_goals()
    if not goals:
        return ["You have no savings goals yet. Create one in the Goals tab."]
    return ["Your goals:"] + [f"- {g['name']}: {_m(g['saved_amount'], symbol)} of {_m(g['target_amount'], symbol)} ({g['pct_complete']:.0f}%)" for g in goals]


def currency_answer(question: str, rates: dict[str, float]) -> list[str] | None:
    q = question.upper()
    match = re.search(r"(\d[\d,]*\.?\d*)\s*([A-Z]{3})\s*(?:TO|IN|INTO)\s*([A-Z]{3})", q)
    if match:
        amount = float(match.group(1).replace(",", ""))
        src, dst = match.group(2), match.group(3)
        try:
            return [f"{amount:,.2f} {src} is about {fx.convert(amount, src, dst, rates):,.2f} {dst}.", "Rates are for information. A real transfer service adds its own fee and rate."]
        except ValueError as exc:
            return [str(exc)]
    codes = [c for c in re.findall(r"\b[A-Z]{3}\b", q) if c in rates]
    if "RATE" in q and len(codes) >= 2:
        return [f"1 {codes[0]} is about {fx.rate_between(codes[0], codes[1], rates):,.4f} {codes[1]}."]
    return None


def answer(question: str, month: str, symbol: str = "$", rates: dict[str, float] | None = None) -> list[str]:
    """Reply to a question with a list of plain-text lines."""
    q = re.sub(r"[\x00-\x1f\x7f]", " ", question or "").strip()[:MAX_QUESTION_LEN]
    if not q:
        return HELP
    lowered = q.lower()
    found = currency_answer(q, rates or fx.FALLBACK_RATES)
    if found:
        return found
    if re.search(r"\b(send|transfer|m-?pesa|wire|remit)", lowered):
        return [
            "The Currency tab has a transfer simulation: it shows the rate, an illustrative fee and what the recipient would get.",
            "It does not move real money. Real M-Pesa payouts need a registered business and Safaricom approval.",
        ]
    if re.search(r"salary|income|budget|plan|50/30/20|how (should|do) i (use|spend|split)", lowered):
        return salary_plan(month, symbol)
    if re.search(r"\bsav(e|ing)", lowered):
        return saving_tips(month, symbol)
    if re.search(r"spend|expens|biggest|review|where.*money", lowered):
        return spending_review(month, symbol)
    if re.search(r"\bbills?\b|\bdue\b", lowered):
        return bills_and_goals(month, symbol, "bills")
    if re.search(r"\bgoals?\b", lowered):
        return bills_and_goals(month, symbol, "goals")
    return ["I didn't catch that."] + HELP