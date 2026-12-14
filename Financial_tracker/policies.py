"""Privacy policy and terms shown in the app. Edit CONTACT, and keep the text true to what the app does."""

CONTACT = "[paulisaboke55@gmail.com]"
UPDATED = "12 December 2026"

PRIVACY = f"""
**Privacy policy** (last updated {UPDATED})

**What is stored**
- Your username, and a salted hash of your password (not the password itself).
- What you enter: transactions, notes, budgets, bills and savings goals.
- Error records used to fix faults, which may include technical details of the request that failed.

**Why:** only to run the tracker for you. It is not sold, and it is not used for advertising.

**Other services:** exchange rates are fetched from ExchangeRate-API; none of your data is sent to it.
The company hosting this app processes data on its servers and may keep its own technical logs.

**Security:** passwords are hashed and each account has a separate database. The stored financial
records are not encrypted, so whoever runs the server can read them. No system is completely secure.

**Your choices:** you can download your transactions and delete your account in the Data tab.
Deleting removes your live data. Copies may remain in backups until those are deleted.

**Contact:** {CONTACT}
"""

TERMS = f"""
**Terms of use** (last updated {UPDATED})

- This is a test version of a personal tracker. It is not a bank and it moves no money.
- Do not enter real financial details, card numbers, PINs or bank passwords.
- Figures, exchange rates and the assistant's answers are for information only, not financial advice.
- Use your own account only, and do not try to break or overload the service.
- The service is provided as it is. It may change, stop or lose data, so keep your own copies.
- Accounts that misuse the service may be removed.

**Contact:** {CONTACT}
"""