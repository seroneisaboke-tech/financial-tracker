"""Banker: web demo of a personal finance tracker (Streamlit).

Run locally:  streamlit run app.py
Each user signs in and gets a separate database of their own.
"""

from __future__ import annotations

import calendar
from datetime import date
import hashlib
import logging
import secrets
import sqlite3
import time

import pandas as pd
import streamlit as st

import advisor
import auth
import db
import demo_data
import fx
import logs
import policies
import ratelimit
import ui_style
import web_core
import widgets

st.set_page_config(page_title="Banker", page_icon="💰", layout="wide")
ui_style.apply()


def _cached(name: str, inputs: tuple, build):
    """Reuse a built file until the inputs or this account's data change.

    Kept in the visitor's own session, so one account can never be served another's.
    """
    info = db.current_db_path().stat()
    key = (str(db.current_db_path()), info.st_mtime_ns, info.st_size, date.today(), *inputs)
    saved = st.session_state.get(f"cache_{name}")
    if saved is None or saved[0] != key:
        saved = (key, build())
        st.session_state[f"cache_{name}"] = saved
    return saved[1]


def _report(what: str) -> None:
    """Log the details for the owner; show the visitor only a reference code."""
    ref = secrets.token_hex(4)
    logging.getLogger("finance_app").exception("%s [ref %s]", what, ref)
    st.error(f"{what}. Please try again. If it keeps happening, quote reference {ref}.")


def _change(action, success: str | None = None):
    """Like _run, for anything that changes data: limited to 30 changes a minute per account."""
    who = st.session_state["user"]["username"]
    return _run(lambda: _limited(f"change:{who}", 30, 60, action), success)


def _no_repeat(what: tuple, action, window: float = 10, message: str | None = None):
    """Wrap `action` so the same submission is not saved twice by a double click."""
    key = f"{st.session_state['user']['username']}:{what!r}"
    message = message or "That was just saved, so it was not added again. Wait a few seconds if you meant to repeat it."
    return lambda: ratelimit.once(key, window, action, message)


def _spend(category: str, amount: float, tx_date: str, action, success: str, replacing_id: int | None = None, once: tuple | None = None):
    """Save an expense, but ask first if it would break the category's budget.

    `once` guards a direct save against double clicks. A save the user has just
    confirmed is deliberate, so it is not guarded.
    """
    over = web_core.budget_overrun(category, amount, tx_date, replacing_id)
    if over is None:
        return _change(_no_repeat(once, action) if once else action, success)
    st.session_state["pending_spend"] = {"over": over, "action": action, "success": success}
    st.rerun()


def _confirm_spend(symbol: str) -> None:
    """The "are you sure?" box for an expense that is over budget."""
    pending = st.session_state.get("pending_spend")
    if not pending:
        return
    over = pending["over"]
    st.warning(web_core.md_escape(
        f"Not saved yet. This takes {over['category']} to {web_core.money(over['total'], symbol)} for {over['month']}, "
        f"which is {web_core.money(over['over'], symbol)} over its {web_core.money(over['limit'], symbol)} budget."
    ))
    c1, c2 = st.columns(2)
    if c1.button("Save anyway"):
        if _change(pending["action"]):
            del st.session_state["pending_spend"]
            _flash(pending["success"])
            st.rerun()
    if c2.button("Cancel"):
        del st.session_state["pending_spend"]
        st.rerun()


def _run(action, success: str | None = None):
    """Run a db action; show friendly errors instead of a traceback."""
    try:
        result = action()
    except (ValueError, FileNotFoundError) as exc:
        st.error(web_core.md_escape(exc))
        return None
    except (sqlite3.Error, OSError):
        _report("The data could not be read or saved")
        return None
    if success:
        st.success(success)
    return result if result is not None else True


def _limited(key: str, limit: int, window: float, action):
    """Run `action` only if this kind of request is not happening too often."""
    ratelimit.check(key, limit, window)
    return action()


IDLE_SECONDS = 30 * 60  # sign out after half an hour without activity


def _show_policies() -> None:
    with st.expander("Privacy policy"):
        st.markdown(policies.PRIVACY)
    with st.expander("Terms of use"):
        st.markdown(policies.TERMS)


def _account_section() -> None:
    user = st.session_state["user"]
    st.subheader("Change password")
    with st.form("change_password", clear_on_submit=True):
        current = st.text_input("Current password", type="password", max_chars=auth.MAX_PASSWORD)
        new = st.text_input("New password", type="password", max_chars=auth.MAX_PASSWORD)
        again = st.text_input("Type the new password again", type="password", max_chars=auth.MAX_PASSWORD)
        if st.form_submit_button("Change password"):
            if new != again:
                st.error("The two new passwords do not match.")
            else:
                changed = _run(lambda: _limited(f"account:{user['username']}", 5, 60,
                                                lambda: auth.change_password(user, current, new)))
                if isinstance(changed, dict):
                    st.session_state["user"] = changed
                    st.success("Password changed. Other devices are signed out.")

    st.subheader("Delete account")
    st.caption("This removes your account and data for good. Export first if you want a copy.")
    with st.form("delete_account", clear_on_submit=True):
        password = st.text_input("Your password", type="password", max_chars=auth.MAX_PASSWORD, key="delete_pw")
        sure = st.checkbox("Yes, delete my account and everything in it")
        if st.form_submit_button("Delete my account"):
            if not sure:
                st.warning("Tick the box first.")
            elif _run(lambda: _limited(f"account:{user['username']}", 5, 60,
                                       lambda: auth.delete_account(user, password))):
                st.session_state.clear()
                st.rerun()


def _login_gate() -> None:
    """Nothing below this runs until someone is signed in."""
    user = st.session_state.get("user")
    if user:
        idle = time.time() - st.session_state.get("last_seen", time.time())
        if idle <= IDLE_SECONDS and auth.still_valid(user):
            st.session_state["last_seen"] = time.time()
            return
        st.session_state.clear()
        st.info("You were signed out. Please sign in again.")
    widgets.sign_in_style()
    with st.container(key="auth_card"):
        widgets.sign_in_heading()
        sign_in, sign_up = st.tabs(["Sign in", "Create account"])
        with sign_in:
            with st.form("login", border=False):
                name = st.text_input("Username", max_chars=30, placeholder="Username", label_visibility="collapsed")
                password = st.text_input("Password", type="password", max_chars=auth.MAX_PASSWORD,
                                         placeholder="Password", label_visibility="collapsed")
                if st.form_submit_button("Sign In", width="stretch"):
                    with st.spinner("Signing in..."):
                        user = _run(lambda: _limited("login", 30, 60, lambda: auth.login(name, password)))
                    if isinstance(user, dict):
                        _sign_in(user)
        with sign_up:
            st.caption("This is a test version. Do not enter real financial details, "
                       "and do not reuse a password from another site.")
            with st.form("register", border=False):
                name = st.text_input("Choose a username", max_chars=30, placeholder="Choose a username", label_visibility="collapsed")
                password = st.text_input("Choose a password (8 characters or more)", type="password", max_chars=auth.MAX_PASSWORD,
                                         placeholder="Password (8 or more characters)", label_visibility="collapsed")
                again = st.text_input("Type the password again", type="password", max_chars=auth.MAX_PASSWORD,
                                      placeholder="Type the password again", label_visibility="collapsed")
                agreed = st.checkbox("I accept the privacy policy and terms below")
                if st.form_submit_button("Create account", width="stretch"):
                    if not agreed:
                        st.error("Please accept the privacy policy and terms first.")
                    elif password != again:
                        st.error("The two passwords do not match.")
                    else:
                        with st.spinner("Creating your account..."):
                            user = _run(lambda: _limited("register", 20, 3600, lambda: auth.register(name, password)))
                        if isinstance(user, dict):
                            _sign_in(user)
    _show_policies()
    st.stop()


def _sign_in(user: dict) -> None:
    st.session_state.clear()  # nothing carries over from whoever used this tab before
    st.session_state["user"] = user
    st.session_state["last_seen"] = time.time()
    st.rerun()


def _flash(message: str) -> None:
    """Show a message after the next rerun."""
    st.session_state["flash"] = message


def _frame(rows: list[dict], columns: list[str] | None = None) -> pd.DataFrame:
    frame = pd.DataFrame(rows)
    if columns and not frame.empty:
        frame = frame.loc[:, columns]
    return frame


def _start_session() -> None:
    # Streamlit may run each rerun on a different thread, so select the DB every time.
    db.use_database(auth.database_path(st.session_state["user"]))
    db.init_db()


def _sidebar() -> tuple[str, str, bool]:
    with st.sidebar:
        st.header("Banker")
        st.write(f"Signed in as **{web_core.md_escape(st.session_state['user']['username'])}**")
        if st.button("Log out"):
            st.session_state.clear()
            st.rerun()
        st.info("Test version. Do not enter real financial details yet.")
        symbol = st.text_input("Currency symbol", value="KES ", max_chars=4)
        months = web_core.available_months()
        current = date.today().strftime("%Y-%m")
        if current not in months:
            months.insert(0, current)
        month = st.selectbox("Month", months)
        exclude_savings = st.checkbox("Leave savings contributions out of reports")
    return month, symbol or "", exclude_savings


def _income_editor(month: str, symbol: str) -> None:
    with st.expander(f"Edit monthly income ({month})"):
        entries = db.list_filtered_transactions(tx_type="income", month_prefix=month)
        if entries:
            st.dataframe(_frame(entries, ["id", "tx_date", "category", "amount", "note"]), hide_index=True)
        else:
            st.caption("No income recorded for this month yet.")
        salary = [e for e in entries if str(e["category"]).strip().lower() == "salary"]
        current = float(salary[0]["amount"]) if len(salary) == 1 else 0.0
        with st.form(f"income_{month}"):
            c1, c2 = st.columns(2)
            category = c1.text_input("Income source", value="Salary", max_chars=db.MAX_NAME_LEN)
            amount = c2.number_input(
                "Amount for this month", min_value=0.0, step=100.0, format="%.2f",
                value=current, key=f"inc_amount_{month}_{current}",
            )
            if st.form_submit_button("Save income"):
                result = _change(lambda: web_core.set_month_income(month, amount, category.strip() or "Salary"))
                if result:
                    _flash(f"Income for {month} saved.")
                    st.rerun()
        st.caption("Other income, such as freelance work, can be edited one entry at a time in the Transactions tab.")


def _welcome() -> None:
    """A starting point for an account with nothing in it yet."""
    if db.count_transactions() or db.get_budget_status() or db.list_recurring_bills() or db.get_savings_goals():
        return
    st.info("Your tracker is empty. Add your monthly income below or your first expense in the "
            "Transactions tab, or try it out with made-up sample data.")
    if st.button("Load sample data", key="welcome_sample"):
        with st.spinner("Loading sample data..."):
            done = _change(demo_data.load_sample_data)
        if done:
            st.rerun()


def _safe_to_spend(month: str, symbol: str) -> None:
    """One number: what can be spent today. Only for the current month."""
    if month != date.today().strftime("%Y-%m"):
        return
    s = web_core.safe_to_spend()
    text = lambda value: web_core.md_escape(web_core.money(value, symbol))
    with st.container(border=True):
        if not s["income"]:
            st.markdown("**Safe to spend today**")
            st.caption("Add this month's income below and I'll work this out for you.")
            return
        st.metric("Safe to spend today", web_core.money(s["per_day"], symbol))
        if s["left"] < 0:
            st.warning(f"Spending and unpaid bills are {text(-s['left'])} more than this month's income.")
        days = f"{s['days']} day{'s' if s['days'] != 1 else ''}"
        st.caption(f"Income {text(s['income'])}, less {text(s['spent'])} spent or saved and "
                   f"{text(s['unpaid'])} in unpaid bills, shared over {days} left (today included).")


def _dashboard(month: str, symbol: str, exclude_savings: bool) -> None:
    _welcome()
    _safe_to_spend(month, symbol)
    report = db.get_monthly_report(month, exclude_savings=exclude_savings)
    net = db.get_net_worth_summary()
    a, b, c, d = st.columns(4)
    a.metric("Income", web_core.money(report["income"], symbol))
    b.metric("Expenses", web_core.money(report["expense"], symbol))
    c.metric("Saved this month", web_core.money(report["net_savings"], symbol), f"{report['savings_rate']:.0f}% of income")
    d.metric("Net worth", web_core.money(net["net_worth"], symbol))

    _income_editor(month, symbol)

    if report["categories"] and report["expense"] > 0:
        top = report["categories"][0]
        share = top["total_spent"] / report["expense"] * 100
        st.caption(f"Biggest expense this month: **{web_core.md_escape(top['category'])}** ({web_core.md_escape(web_core.money(top['total_spent'], symbol))}, {share:.0f}% of spending).")

    left, right = st.columns(2)
    with left:
        st.subheader("Spending by category")
        if report["categories"]:
            cats = _frame(report["categories"]).set_index("category")[["total_spent"]]
            st.bar_chart(cats, color="#0b7a3b", horizontal=True, sort="-total_spent")
        else:
            st.caption("No spending recorded for this month yet.")
    with right:
        st.subheader("Income vs expenses")
        totals = web_core.monthly_totals()
        if totals:
            st.bar_chart(_frame(totals).set_index("month"), color=["#0b7a3b", "#e5484d"], stack=False)
        else:
            st.caption("Add some transactions to see this chart.")

    st.subheader("Budgets this month")
    budgets = db.get_budget_status(month)
    if not budgets:
        st.caption("No budgets set. Add one in the Budgets tab.")
    for item in budgets:
        label = web_core.md_escape(f"{item['category']}: {web_core.money(item['spent'], symbol)} of {web_core.money(item['monthly_limit'], symbol)}")
        st.progress(min(item["pct_used"] / 100.0, 1.0), text=label + (" (over budget)" if item["over_budget"] else ""))


PAGE_SIZE = 50


def _transactions_tab(symbol: str) -> None:
    st.subheader("Add a transaction")
    with st.form("add_tx", clear_on_submit=True):
        c1, c2, c3 = st.columns(3)
        tx_type = c1.selectbox("Type", ["expense", "income"]) or "expense"
        amount = c2.number_input("Amount", min_value=0.0, step=1.0, format="%.2f")
        category = c3.text_input("Category", max_chars=db.MAX_NAME_LEN)
        c4, c5 = st.columns(2)
        when = c4.date_input("Date", value=date.today())
        note = c5.text_input("Note (optional)", max_chars=db.MAX_NOTE_LEN)
        if st.form_submit_button("Add"):
            if web_core.transaction_limit_reached():
                st.error("This demo session is full. Use Reset in the Data tab.")
            else:
                add = lambda: db.add_transaction(tx_type, amount, category, when.isoformat(), note)
                same = ("add", tx_type, amount, category, when.isoformat(), note)
                if tx_type == "expense":
                    _spend(category, amount, when.isoformat(), add, "Transaction added.", once=same)
                else:
                    _change(_no_repeat(same, add), "Transaction added.")

    st.subheader("All transactions")
    if not db.count_transactions():
        st.caption("No transactions yet. Add your first one above.")
        return
    f1, f2, f3 = st.columns(3)
    type_filter = f1.selectbox("Show", ["all", "income", "expense"])
    cat_filter = f2.text_input("Category contains / equals", key="cat_filter", max_chars=db.MAX_NAME_LEN)
    keyword = f3.text_input("Search notes", key="keyword", max_chars=db.MAX_NOTE_LEN)
    # Changing a filter goes back to the first page.
    filters = (type_filter, cat_filter.strip(), keyword.strip())
    if st.session_state.get("tx_filters") != filters:
        st.session_state["tx_filters"] = filters
        st.session_state["tx_page"] = 1
    rows, total, page = db.page_transactions(
        tx_type=None if type_filter == "all" else type_filter,
        category=cat_filter.strip() or None,
        keyword=keyword,
        page=st.session_state.get("tx_page", 1),
        per_page=PAGE_SIZE,
    )
    pages = max(1, -(-total // PAGE_SIZE))
    st.session_state["tx_page"] = page  # keeps it in range after deletes
    st.caption(f"{total} transaction(s), newest first.")
    if rows:
        st.dataframe(_frame(rows, ["id", "tx_date", "tx_type", "category", "amount", "note"]), hide_index=True)
    else:
        st.caption("Nothing matches. Try clearing the filters.")
    if pages > 1:
        st.number_input(f"Page (of {pages})", min_value=1, max_value=pages, step=1, key="tx_page")

    st.subheader("Edit a transaction")
    if rows:
        labels = {
            f"#{r['id']}  {r['tx_date']}  {r['category']}  {r['amount']:.2f}": r for r in rows
        }
        picked = labels[st.selectbox("Pick one (from the page shown above)", list(labels))]
        key = picked["id"]
        with st.form(f"edit_tx_{key}"):
            c1, c2, c3 = st.columns(3)
            e_type = c1.selectbox("Type", ["expense", "income"], index=0 if picked["tx_type"] == "expense" else 1, key=f"et_{key}") or "expense"
            e_amount = c2.number_input("Amount", min_value=0.0, step=1.0, format="%.2f", value=float(picked["amount"]), key=f"ea_{key}")
            e_category = c3.text_input("Category", value=str(picked["category"]), key=f"ec_{key}", max_chars=db.MAX_NAME_LEN)
            c4, c5 = st.columns(2)
            e_date = c4.date_input("Date", value=date.fromisoformat(str(picked["tx_date"])), key=f"ed_{key}")
            e_note = c5.text_input("Note", value=str(picked["note"] or ""), key=f"en_{key}", max_chars=db.MAX_NOTE_LEN)
            if st.form_submit_button("Save changes"):
                update = lambda: db.update_transaction(key, e_type, e_amount, e_category, e_date.isoformat(), e_note)
                if e_type == "expense":
                    saved = _spend(e_category, e_amount, e_date.isoformat(), update, "Transaction updated.", replacing_id=key)
                else:
                    saved = _change(update, "Transaction updated.")
                if saved:
                    st.rerun()

    st.subheader("Delete a transaction")
    if rows:
        choices = {f"#{r['id']}  {r['tx_date']}  {r['category']}  {r['amount']:.2f}": r["id"] for r in rows}
        tx_id = choices[st.selectbox("Entry to delete (from the page shown above)", list(choices), key="delete_pick")]
        st.caption("Press and hold the button for two seconds. This cannot be undone.")
        if widgets.hold_button("Hold to delete", key=f"hold_tx_{tx_id}"):
            deleted = _change(lambda: db.delete_transaction(tx_id))
            if deleted:
                _flash(f"Deleted transaction {tx_id}.")
                st.rerun()
            elif deleted is False:
                st.error("That entry is already gone.")


def _budgets_tab(month: str, symbol: str) -> None:
    st.subheader(f"Budgets for {month}")
    budgets = db.get_budget_status(month)
    if budgets:
        frame = _frame(budgets, ["category", "monthly_limit", "spent", "remaining", "pct_used"])
        st.dataframe(frame, hide_index=True)
        for item in budgets:
            if item["over_budget"]:
                st.warning(f"{web_core.md_escape(item['category'])} is over budget by {web_core.md_escape(web_core.money(-item['remaining'], symbol))}.")
    else:
        st.caption("No budgets yet. Set one below.")
    with st.form("set_budget"):
        c1, c2 = st.columns(2)
        category = c1.text_input("Category", max_chars=db.MAX_NAME_LEN)
        limit = c2.number_input("Monthly limit", min_value=0.0, step=10.0, format="%.2f")
        if st.form_submit_button("Save budget"):
            if web_core.item_limit_reached("budget"):
                st.error(f"Demo limit reached ({web_core.MAX_ITEMS} budgets).")
            else:
                if _change(lambda: db.set_budget(category, limit)):
                    _flash("Budget saved.")
                    st.rerun()


def _bills_tab(month: str, symbol: str) -> None:
    st.subheader(f"Recurring bills for {month}")
    reminders = db.get_bill_reminders(month_prefix=month)
    if not reminders:
        st.caption("No recurring bills yet. Add one below.")
    for bill in reminders:
        c1, c2, c3 = st.columns([3, 2, 2])
        c1.write(f"**{web_core.md_escape(bill['name'])}**  ({web_core.md_escape(bill['category'])}), due {bill['due_date']}")
        c2.write(f"{web_core.md_escape(web_core.money(bill['amount'], symbol))}: {bill['payment_status']}" + ("" if bill["is_paid"] else f" ({bill['status']})"))
        if not bill["is_paid"]:
            if c3.button("Mark paid", key=f"pay_{bill['id']}"):
                pay_date = min(date.fromisoformat(bill["due_date"]), date.today()).isoformat()
                if web_core.transaction_limit_reached():
                    st.error("Your account has reached the transaction limit.")
                elif _spend(
                    bill["category"], bill["amount"], pay_date,
                    lambda bill_id=bill["id"], day=pay_date: web_core.pay_bill_once(bill_id, day),
                    f"{web_core.md_escape(bill['name'])} paid.",
                ):
                    st.rerun()
    st.subheader("Add a bill")
    with st.form("add_bill", clear_on_submit=True):
        c1, c2, c3, c4 = st.columns(4)
        name = c1.text_input("Name", max_chars=db.MAX_NAME_LEN)
        amount = c2.number_input("Amount", min_value=0.0, step=5.0, format="%.2f")
        category = c3.text_input("Category", max_chars=db.MAX_NAME_LEN)
        due_day = c4.number_input("Due day of month", min_value=1, max_value=31, value=1, step=1)
        if st.form_submit_button("Add bill"):
            if web_core.item_limit_reached("bill"):
                st.error(f"Demo limit reached ({web_core.MAX_ITEMS} bills).")
            else:
                if _change(lambda: web_core.add_bill_once(name, amount, category, int(due_day))):
                    _flash("Bill added.")
                    st.rerun()
    if reminders:
        names = {f"{b['name']} (#{b['id']})": b["id"] for b in reminders}
        bill_id = names[st.selectbox("Remove a bill", list(names))]
        st.caption("You have four seconds to undo. Stay on this page until the ring finishes.")
        if widgets.fuse_button("Remove bill", key=f"fuse_bill_{bill_id}"):
            if _change(lambda: db.delete_recurring_bill(bill_id)):
                _flash("Bill removed.")
                st.rerun()


def _jar_party(goal_id: int, pct: float) -> int:
    """A counter that goes up each time a goal passes 25, 50 or 100 percent."""
    seen = st.session_state.setdefault("jar_seen", {})
    before, parties = seen.get(goal_id, (pct, 0))
    if any(before < mark <= pct for mark in (25, 50, 100)):
        parties += 1
    seen[goal_id] = (pct, parties)
    return parties


def _jari(goals: list[dict], symbol: str) -> None:
    """The savings jar and the "what if" slider, for one goal at a time."""
    if not goals:
        widgets.savings_jar("jar_none", 0, "Hi, I'm Jari. Create a goal below and I'll hold it for you.")
        return
    names = {f"{g['name']} (#{g['id']})": g for g in goals}
    goal = names[st.selectbox("Which goal is Jari holding?", list(names), key="jar_goal")]
    pct = goal["pct_complete"]
    say = ("You did it!" if goal["completed"] else "More than halfway. Keep going!" if pct >= 50
           else "A great start." if pct >= 25 else "Feed me a contribution.")
    left, right = st.columns([2, 3], gap="large")
    with left:
        widgets.savings_jar(f"jar_{goal['id']}", pct, say, _jar_party(goal["id"], pct))
    with right:
        st.markdown(web_core.md_escape(
            f"{web_core.money(goal['saved_amount'], symbol)} saved of {web_core.money(goal['target_amount'], symbol)}"
        ))
        if goal["completed"]:
            st.success("This goal is fully saved.")
            return
        per_day = st.select_slider(
            "What if I save this much a day?",
            options=[10, 20, 50, 100, 200, 300, 500, 1000, 2000, 5000, 10000],
            value=100, format_func=lambda v: f"{symbol}{v:,}", key="jar_per_day",
        ) or 100
        when = web_core.goal_date(goal["remaining"], per_day)
        if when is None:
            st.info("That would take more than ten years. Try a bigger daily amount.")
        else:
            days = (when - date.today()).days
            st.metric("You'd get there on", f"{when.day} {when:%B %Y}", f"in {days:,} day{'s' if days != 1 else ''}", delta_color="off", delta_arrow="off")
        st.caption("An estimate only. It assumes you save that amount every day.")


def _goals_tab(symbol: str) -> None:
    st.subheader("Savings goals")
    goals = db.get_savings_goals()
    _jari(goals, symbol)
    if not goals:
        st.caption("No goals yet. Create one below.")
    for goal in goals:
        st.write(f"**{web_core.md_escape(goal['name'])}**: {web_core.md_escape(web_core.money(goal['saved_amount'], symbol))} of {web_core.md_escape(web_core.money(goal['target_amount'], symbol))}")
        st.progress(min(goal["pct_complete"] / 100.0, 1.0), text=f"{goal['pct_complete']:.0f}%" + (" complete!" if goal["completed"] else ""))
    c1, c2 = st.columns(2)
    with c1:
        st.subheader("New goal")
        with st.form("new_goal", clear_on_submit=True):
            name = st.text_input("Goal name", max_chars=db.MAX_NAME_LEN)
            target = st.number_input("Target amount", min_value=0.0, step=50.0, format="%.2f")
            if st.form_submit_button("Create goal"):
                if web_core.item_limit_reached("goal"):
                    st.error(f"Demo limit reached ({web_core.MAX_ITEMS} goals).")
                else:
                    if _change(lambda: db.set_savings_goal(name, target)):
                        _flash("Goal saved.")
                        st.rerun()
    with c2:
        st.subheader("Contribute")
        if goals:
            with st.form("contribute", clear_on_submit=True):
                names = {f"{g['name']} (#{g['id']})": g["id"] for g in goals}
                choice = st.selectbox("Goal", list(names))
                amount = st.number_input("Amount", min_value=0.0, step=10.0, format="%.2f")
                if st.form_submit_button("Add contribution"):
                    if web_core.transaction_limit_reached():
                        st.error("Your account has reached the transaction limit.")
                    else:
                        if _spend(
                            "Savings", amount, date.today().isoformat(),
                            lambda: db.contribute_to_goal(names[choice], amount),
                            "Contribution added.", once=("goal", names[choice], amount),
                        ):
                            _flash("Contribution added.")
                            st.rerun()
        else:
            st.caption("Create a goal first.")
    history = db.get_savings_contributions()
    if goals and not history["contributions"]:
        st.caption("No contributions yet. Add your first one above.")
    if history["contributions"]:
        st.subheader("Contribution history")
        st.caption(f"{history['tx_count']} contributions, {web_core.md_escape(web_core.money(history['total_contributed'], symbol))} in total.")
        newest = list(reversed(history["contributions"]))
        pages = -(-len(newest) // PAGE_SIZE)
        page = st.number_input(f"History page (of {pages})", min_value=1, max_value=pages, step=1) if pages > 1 else 1
        shown = newest[(page - 1) * PAGE_SIZE : page * PAGE_SIZE]
        st.dataframe(_frame(shown, ["tx_date", "goal_name", "amount", "note"]), hide_index=True)


def _reports_tab(month: str, symbol: str, exclude_savings: bool) -> None:
    st.subheader(f"Monthly report: {month}")
    report = db.get_monthly_report(month, exclude_savings=exclude_savings)
    a, b, c = st.columns(3)
    a.metric("Income", web_core.money(report["income"], symbol))
    b.metric("Expenses", web_core.money(report["expense"], symbol))
    c.metric("Savings rate", f"{report['savings_rate']:.1f}%")
    if report["categories"]:
        st.dataframe(_frame(report["categories"], ["category", "total_spent", "tx_count"]), hide_index=True)
    st.download_button(
        "Download statement",
        _cached("statement", (month, symbol), lambda: web_core.build_statement_html(month, symbol)),
        file_name=f"statement-{month}.html",
        mime="text/html",
        key=ui_style.STATEMENT_BUTTON_KEY,
        icon=":material/description:",
    )
    st.caption("Open the file in your browser. Use Print, then Save as PDF, for a PDF copy.")

    st.subheader(f"Weekly spending in {month}")
    year, mon = int(month[:4]), int(month[5:7])
    last_day = calendar.monthrange(year, mon)[1]
    weekly = db.get_weekly_spending_breakdown(date_from=f"{month}-01", date_to=f"{month}-{last_day:02d}", exclude_savings=exclude_savings)
    if weekly["weeks"]:
        week_rows = [
            {"week": w["iso_week"], "from": w["week_start"], "to": w["week_end"], "spent": w["total_spent"], "transactions": w["tx_count"]}
            for w in weekly["weeks"]
        ]
        st.bar_chart(_frame(week_rows).set_index("week")[["spent"]], color="#0b7a3b")
        st.dataframe(_frame(week_rows), hide_index=True)
        st.caption("Weeks run Monday to Sunday. Only days inside this month are counted.")
    else:
        st.caption("No spending this month.")

    st.subheader("Custom period")
    p1, p2 = st.columns(2)
    start = p1.date_input("From", value=date.today().replace(day=1), key="period_from")
    end = p2.date_input("To", value=date.today(), key="period_to")
    period = _run(lambda: db.get_period_report(start.isoformat(), end.isoformat(), exclude_savings=exclude_savings))
    if isinstance(period, dict):
        st.write(
            web_core.md_escape(
                f"Income {web_core.money(period['income'], symbol)}, expenses {web_core.money(period['expense'], symbol)}, "
                f"net {web_core.money(period['net_savings'], symbol)}"
            )
            + f" across {period['tx_count']} transactions."
        )

    st.subheader("Spending trend")
    categories = ["All categories"] + sorted({str(t["category"]) for t in db.list_filtered_transactions(tx_type="expense")})
    pick = st.selectbox("Category", categories)
    trend = db.get_category_spending_trend(None if pick == categories[0] else pick, months=6, exclude_savings=exclude_savings)
    if trend:
        st.line_chart(_frame(trend).set_index("month")[["total_spent"]], color="#0b7a3b")
    else:
        st.caption("Not enough data for a trend yet.")


def _currency_tab(month: str, symbol: str) -> None:
    with st.spinner("Loading exchange rates..."):
        info = fx.get_rates()
    rates = info["rates"]
    codes = sorted(rates)

    def label(code: str) -> str:
        return f"{code}  {fx.CURRENCY_NAMES.get(code, '')}".strip()

    st.subheader("Exchange rates")
    if info.get("stale"):
        st.warning(f"Could not refresh the rates, so these are from {web_core.md_escape(info['as_of'])}.")
    elif info["live"]:
        st.caption(f"Live rates, updated about once a day. Source time: {web_core.md_escape(info['as_of'])}. For information only.")
    else:
        st.warning("Live rates could not be loaded, so approximate sample rates are shown. Do not rely on them.")

    if info["live"]:  # the rate service's terms ask for this credit
        st.markdown("[Rates By Exchange Rate API](https://www.exchangerate-api.com)")

    c1, c2, c3 = st.columns(3)
    amount = c1.number_input("Amount", min_value=0.0, value=100.0, step=10.0, format="%.2f", key="fx_amount")
    src = c2.selectbox("From", codes, index=codes.index("USD"), format_func=label, key="fx_src")
    dst = c3.selectbox("To", codes, index=codes.index("KES") if "KES" in codes else 0, format_func=label, key="fx_dst")
    if amount > 0 and src is not None and dst is not None:
        result = _run(lambda: fx.convert(amount, src, dst, rates))
        if result:
            st.metric(f"{amount:,.2f} {src} is about", f"{result:,.2f} {dst}", f"1 {src} = {fx.rate_between(src, dst, rates):,.4f} {dst}", delta_color="off")

    st.subheader(f"Your income for {month} in other currencies")
    income = db.get_monthly_report(month)["income"]
    home = st.selectbox("Your income is in", codes, index=codes.index("USD"), format_func=label, key="fx_home")
    if income > 0 and home is not None:
        popular = [c for c in ("USD", "EUR", "GBP", "KES", "NGN", "ZAR", "INR", "AED") if c in rates and c != home]
        table = [{"currency": label(c), "amount": f"{fx.convert(income, home, c, rates):,.2f}"} for c in popular]
        st.dataframe(pd.DataFrame(table), hide_index=True)
    else:
        st.caption("No income for this month yet. Add it on the Dashboard.")

    st.subheader("Send money (simulation)")
    st.warning("This is a simulation. No real money is sent, and the phone number is not saved. "
               "Real M-Pesa payouts need a registered business and Safaricom approval.")
    with st.form("send_sim"):
        name = st.text_input("Recipient name", max_chars=db.MAX_NAME_LEN)
        phone = st.text_input("Recipient phone (with country code)", max_chars=20, placeholder="+254712345678")
        d1, d2, d3 = st.columns(3)
        send_amount = d1.number_input("You send", min_value=0.0, value=50.0, step=10.0, format="%.2f")
        from_code = d2.selectbox("Your currency", codes, index=codes.index("USD"), format_func=label)
        to_code = d3.selectbox("They receive in", codes, index=codes.index("KES") if "KES" in codes else 0, format_func=label)
        record = st.checkbox("Also record it as an expense in my tracker")
        if st.form_submit_button("Preview transfer"):
            def preview() -> dict:
                who = db._clean_text(name, "Recipient name", db.MAX_NAME_LEN, required=True)
                number = fx.normalize_phone(phone)
                if from_code is None or to_code is None:
                    raise ValueError("Select valid currencies.")
                est = fx.estimate_transfer(send_amount, from_code, to_code, rates)
                return {"who": who, "number": number, "est": est}
            out = _run(preview)
            if isinstance(out, dict):
                est = out["est"]
                st.success(
                    web_core.md_escape(
                        f"Simulated transfer to {out['who']} ({fx.mask_phone(out['number'])}): "
                        f"you send {est['send']:,.2f} {from_code}, fee {est['fee']:,.2f} (illustrative 1%), "
                        f"they would receive about {est['received']:,.2f} {to_code} at 1 {from_code} = {est['rate']:,.4f} {to_code}."
                    )
                )
                if record:
                    st.session_state["transfer"] = {
                        "who": out["who"], "amount": send_amount, "attempt": 0, "status": "idle",
                        "code": f"{secrets.randbelow(1_000_000):06d}",
                    }
                else:
                    st.session_state.pop("transfer", None)
    _confirm_transfer()


def _confirm_transfer() -> None:
    """Type the code shown to record a simulated transfer. A confirmation step, not a security check."""
    transfer = st.session_state.get("transfer")
    if not transfer:
        return
    st.write(f"To record this simulated transfer, type **{transfer['code']}**")
    typed = widgets.code_slots("transfer_code", transfer["status"], transfer["attempt"])
    if st.button("Cancel transfer"):
        del st.session_state["transfer"]
        st.rerun()
    if not typed:
        return
    if typed != transfer["code"]:
        transfer["attempt"] += 1
        transfer["status"] = "error"
        st.rerun()
    del st.session_state["transfer"]
    if web_core.transaction_limit_reached():
        st.error("Your account has reached the transaction limit.")
        return
    who, amount = transfer["who"], transfer["amount"]
    _spend(
        "Transfers", amount, date.today().isoformat(),
        lambda: db.add_transaction("expense", amount, "Transfers", date.today().isoformat(), f"Simulated transfer to {who}"),
        "Recorded in your tracker as an expense (amount as entered).",
        once=("transfer", who, amount),
    )


def _assistant(month: str, symbol: str) -> None:
    """The floating helper at the bottom right of the page."""
    if "chat" not in st.session_state:
        st.session_state["chat"] = []
    history = st.session_state["chat"]
    with st.container(key="assistant_box"):
        with st.popover("💬 Assistant"):
            st.caption("Reads your tracker and converts currencies. It follows simple rules (it is not an AI model) and cannot move money.")
            with st.form("assistant_form", clear_on_submit=True):
                question = st.text_input("Ask about your money", max_chars=advisor.MAX_QUESTION_LEN, placeholder="How should I use my salary?")
                asked = st.form_submit_button("Ask")
            if asked and question.strip():
                if len(history) >= 40:
                    st.warning("Question limit reached for this demo session.")
                else:
                    who = st.session_state["user"]["username"]
                    reply = _run(lambda: _limited(
                        f"assistant:{who}", 20, 60,
                        lambda: advisor.answer(question, month, symbol, fx.get_rates()["rates"]),
                    ))
                    if isinstance(reply, list):
                        history.append((question.strip(), reply))
            if not history:
                for line in advisor.HELP:
                    st.write(web_core.md_escape(line))
            for asked_text, reply in reversed(history[-5:]):
                st.markdown("**You:** " + web_core.md_escape(asked_text))
                for line in reply:
                    st.write(web_core.md_escape(line))
                st.divider()


def _data_tab() -> None:
    st.subheader("Export")
    if db.count_transactions():
        st.download_button("Download all transactions (CSV)", _cached("csv", (), web_core.export_csv_bytes), file_name="transactions.csv", mime="text/csv")
    else:
        st.caption("Nothing to export yet.")

    st.subheader("Import")
    st.caption("Columns: Type, Amount, Category, Date (YYYY-MM-DD), optional Note. Max 200 KB.")
    upload = st.file_uploader("Choose a CSV file", type=["csv"], max_upload_size=1)
    if upload is not None and st.button("Import this file"):
        who = st.session_state["user"]["username"]
        with st.spinner("Importing your file..."):
            data = upload.getvalue()
            importer = _no_repeat(
                ("import", hashlib.sha256(data).hexdigest()), lambda: web_core.import_csv_bytes(data),
                window=3600, message="You already imported this file in the last hour.",
            )
            result = _run(lambda: _limited(f"import:{who}", 5, 60, importer))
        if isinstance(result, dict):
            st.success(f"Imported {result['imported_count']} row(s), skipped {result['skipped_count']}.")
            for err in result["errors"][:10]:
                st.warning(f"Row {err['row']}: {web_core.md_escape(err['error'])}")

    st.subheader("Start over")
    confirmed = st.checkbox("Yes, replace my current data", key="confirm_reset")
    c1, c2 = st.columns(2)
    if c1.button("Reset to sample data"):
        if confirmed:
            with st.spinner("Loading sample data..."):
                done = _change(demo_data.load_sample_data)
            if done:
                st.rerun()
        else:
            st.warning("Tick the box above first, so nothing is replaced by accident.")
    if c2.button("Start with an empty tracker"):
        if confirmed:
            with st.spinner("Clearing your data..."):
                done = _change(demo_data.clear_all_data)
            if done:
                ratelimit.forget(f"{st.session_state['user']['username']}:('import'")
                st.rerun()
        else:
            st.warning("Tick the box above first, so nothing is replaced by accident.")


def _safe(section: str, render, *args) -> None:
    """Draw one section. If it fails, say so there and keep the rest of the page working."""
    try:
        render(*args)
    except Exception:
        _report(f"The {section} section hit a problem")


def main() -> None:
    logs.setup()
    _login_gate()
    _start_session()
    st.title("💰 Banker")
    st.caption("Your personal money tracker. Test version, and not a real bank.")
    notices = st.container()  # always here, so a message coming or going does not reset the tabs
    with notices:
        if "flash" in st.session_state:
            st.success(st.session_state["flash"])
            del st.session_state["flash"]
    month, symbol, exclude_savings = _sidebar()
    with notices:
        _safe("budget check", _confirm_spend, symbol)
    _safe("assistant", _assistant, month, symbol)
    tabs = st.tabs(["Dashboard", "Transactions", "Budgets", "Bills", "Goals", "Reports", "Currency", "Data"], key="main_tabs")
    with tabs[0]:
        _safe("dashboard", _dashboard, month, symbol, exclude_savings)
    with tabs[1]:
        _safe("transactions", _transactions_tab, symbol)
    with tabs[2]:
        _safe("budgets", _budgets_tab, month, symbol)
    with tabs[3]:
        _safe("bills", _bills_tab, month, symbol)
    with tabs[4]:
        _safe("goals", _goals_tab, symbol)
    with tabs[5]:
        _safe("reports", _reports_tab, month, symbol, exclude_savings)
    with tabs[6]:
        _safe("currency", _currency_tab, month, symbol)
    with tabs[7]:
        _safe("data", _data_tab)
        _safe("account", _account_section)
        _show_policies()

try:
    main()
except Exception:  # a safety net: never show a stack trace to a visitor
    _report("Something went wrong")