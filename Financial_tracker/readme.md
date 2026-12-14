# Banker: Personal Finance & Expense Tracker

A personal finance tracker built with Python and SQLite, with a command-line app and a web demo. It keeps income, expenses, budgets, recurring bills and savings goals in one database, and gives you summaries, reports and charts.

**Live demo:** _link added after deployment_. The demo starts with made-up sample data that only you can see. Nothing is saved permanently, and your real data is never uploaded anywhere.

## Web demo (Streamlit)

```powershell
pip install -r requirements.txt
streamlit run app.py
```

Tabs: Dashboard, Transactions, Budgets, Bills, Goals, Reports, Currency and Data (CSV import/export, reset). Each visitor session gets its own temporary database, which is deleted after a few hours.

### Assistant, exchange rates and the transfer simulation

- **Assistant** (button at the bottom right): reads the tracker and suggests how to use a salary with the 50/30/20 guideline, reviews spending, flags unpaid bills and goals, and converts currencies. It follows simple rules, is not an AI model, only reads data and cannot move money.
- **Currency tab**: live exchange rates from the free [ExchangeRate-API open endpoint](https://www.exchangerate-api.com) (updated about daily, with approximate sample rates as a backup), a converter, and your income shown in other currencies.
- **Send money (simulation)**: shows the rate, an illustrative 1% fee and what a recipient would get. **No real money moves** and phone numbers are never stored.

**Real M-Pesa payouts are not included.** They would need a registered business, a Safaricom M-Pesa business shortcode with B2C access, approval from Safaricom, and the legal and security work that goes with moving customers' money. If you want to explore it later, start with Safaricom's Daraja API in its free sandbox, in a private deployment rather than this public demo.

### Security

Amounts and text are validated (no `inf`/`nan`, size limits), queries are parameterised, uploads and CSV exports are sanitised, each visitor gets a private temporary database with caps, and the demo can be password-protected by setting an `APP_PASSWORD` secret.

## Features

- **Transactions**: add, list, filter (type, category, month, date range), search, update, delete. Adding warns about duplicates before saving.
- **Bulk actions**: delete or re-categorise every transaction that matches a filter, with a preview and confirmation first.
- **Budgets**: monthly limit per category, with a budget vs. actual chart.
- **Recurring bills**: due-day reminders (OVERDUE / DUE SOON / UPCOMING), PAID / UNPAID status, one-step payment logging, and alerts at startup.
- **Savings goals**: targets with progress bars, contributions (optionally logged as a "Savings" expense), and a contribution history.
- **Reports**: summary, net worth, monthly and custom-period reports with savings rate, weekly (ISO week) breakdown, and category spending trends. `--exclude-savings` leaves goal contributions out.
- **CSV**: export any filtered view; import with per-row error reporting. Exported files can be imported back.
- **Backup and restore**: consistent database backups; restoring first saves a copy of your current data.

## Project structure

| File | Purpose |
| --- | --- |
| `db.py` | Database layer: schema, validation, all queries and reports, CSV, backup and restore. |
| `main.py` | Command-line entry point and the interactive 20-option menu. |
| `app.py` | Streamlit web demo. |
| `web_core.py` | Web helpers: per-visitor databases, CSV upload/download, cleanup. |
| `demo_data.py` | Generates the sample data used by the demo. |
| `fx.py` | Exchange rates, currency conversion and the transfer estimate. |
| `advisor.py` | The rule-based assistant. |
| `ui_style.py` | Custom CSS: animated statement button, checkbox, cards. |
| `test_dp.py`, `test_demo.py`, `test_web.py`, `test_security.py`, `test_assistant.py` | Unit tests (`unittest`), each run against a temporary database. |
| `clean_test_data.py` | Finds and removes leftover test records, after making a backup. |
| `finance_tracker.db` | Your data. Created on first run (the name is set by `DB_PATH` in `db.py`). |
| `backups/` | Backups and safety copies. Created when needed. |

## Setup

1. Open the project folder (`Financial_tracker`) in VS Code.
2. Activate the virtual environment if you use one:

```powershell
.\.venv\Scripts\Activate.ps1
```

3. Python 3.10 or newer is needed. The command-line app has no third-party packages; the web demo needs Streamlit (`pip install -r requirements.txt`).

## Usage

Run with no options for the interactive menu:

```powershell
python main.py
```

Or run one report straight from the command line:

```powershell
python main.py --summary
python main.py --transactions --type expense --month 2026-12
python main.py --report --from 2026-12-01 --to 2026-12-31 --exclude-savings
python main.py --trend --category Food --months 3
python main.py --export-csv exports\december.csv --month 2026-12
```

### Options

| Option | Meaning |
| --- | --- |
| `--summary` | Income, expenses and balance, with spending by category |
| `--net-worth` | Cash balance plus savings goals |
| `--transactions` | List transactions (narrow with the filters below) |
| `--budgets` | Budget status and chart |
| `--goals` | Savings goals and progress bars |
| `--contributions` | Savings goal contribution history |
| `--reminders` | Recurring bill reminders |
| `--report` | Monthly report, or a period report with `--from` / `--to` |
| `--weekly` | Weekly spending breakdown |
| `--week YYYY-Www` | One ISO week, for example `2026-W49` |
| `--trend` | Month-by-month spending trend |
| `--export-csv PATH` | Export transactions to a CSV file |
| `--type income\|expense` | Filter by type |
| `--category NAME` | Filter by category |
| `--month YYYY-MM` | Filter by month |
| `--from YYYY-MM-DD`, `--to YYYY-MM-DD` | Filter by date range |
| `--months N` | Number of months for `--trend` (default 6) |
| `--exclude-savings` | Leave goal contributions out of summaries and reports |

### Interactive menu

1 Add, 2 List, 3 Filter, 4 Search, 5 Update, 6 Delete transaction. 7 Summary, 8 Set budget, 9 Budget status, 10 Spending chart, 11 Reports (monthly, period, weekly), 12 Category trend. 13 Export CSV, 14 Import CSV. 15 Recurring bills, 16 Savings goals. 17 Bulk actions, 18 Backup and restore. 19 Net worth, 20 Savings contributions. 0 Exit.

### CSV import format

Required columns: `Type`, `Amount`, `Category`, `Date` (YYYY-MM-DD). `Note` is optional. Column names are not case-sensitive, and the `tx_type` / `tx_date` names used by the exporter are accepted. Invalid rows are skipped and reported with their row number.

## Tests

```powershell
python -m unittest discover -v
```

To save the output to a file without PowerShell's error noise:

```powershell
cmd /c "python -m unittest -v test_dp > test_output.log 2>&1"
```

## Cleaning up test data

```powershell
python clean_test_data.py
```

It makes a backup in `backups/`, lists records whose category, name or note contains a test word (`test`, `sample`, `dummy`, `demo`, `mock`, `temp`) as a whole word, and asks before deleting. "TestCategory" matches; "Latest" and "Template" do not. Use `--keywords` to change the words, or `--tx-ids`, `--budget-ids`, `--bill-ids`, `--goal-ids` to add specific records. Check the list carefully before confirming, and avoid `--yes` unless you have.