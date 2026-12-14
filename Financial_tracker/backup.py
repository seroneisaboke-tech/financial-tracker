"""Back up and restore the web app's accounts and data.

    py backup.py backup
    py backup.py list
    py backup.py restore web_20261212_133500_000000

Stop the app before restoring.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import sqlite3
import sys

import auth
import db


def backup_root() -> Path:
    return auth.DATA_DIR.parent / "backups"


def _check(path: Path) -> None:
    """Raise ValueError if a database file is damaged."""
    conn = sqlite3.connect(path)
    try:
        result = conn.execute("PRAGMA integrity_check").fetchone()[0]
    except sqlite3.DatabaseError:
        result = "not a database"
    finally:
        conn.close()
    if result != "ok":
        raise ValueError(f"{path.name} is damaged: {result}")


def backup() -> Path:
    """Copy every account database into a new folder and check the copies."""
    files = sorted(auth.DATA_DIR.glob("*.db"))
    if not files:
        raise ValueError("There is nothing to back up yet.")
    target = backup_root() / f"web_{datetime.now():%Y%m%d_%H%M%S_%f}"
    target.mkdir(parents=True)
    for source in files:
        db._copy_db(source, target / source.name)
        _check(target / source.name)
    return target


def restore(name: str) -> Path | None:
    """Put a backup back. Returns the safety backup of what was there before."""
    source = backup_root() / Path(name).name
    files = sorted(source.glob("*.db"))
    if not (source / "users.db").exists():
        raise ValueError(f"No backup called {name}.")
    for path in files:
        _check(path)  # check everything before changing anything
    safety = backup() if any(auth.DATA_DIR.glob("*.db")) else None
    auth.DATA_DIR.mkdir(parents=True, exist_ok=True)
    for path in files:
        db._copy_db(path, auth.DATA_DIR / path.name)
    return safety


def main(argv: list[str]) -> int:
    try:
        if argv == ["backup"]:
            print("Saved to", backup())
        elif argv == ["list"]:
            for folder in sorted(backup_root().glob("web_*")):
                print(folder.name)
        elif len(argv) == 2 and argv[0] == "restore":
            safety = restore(argv[1])
            print("Restored.", f"Previous data saved to {safety.name}." if safety else "")
        else:
            print(__doc__)
            return 1
    except (ValueError, OSError, sqlite3.Error) as exc:
        print("Failed:", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))