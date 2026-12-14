"""Error logging: warnings and errors also go to logs/app.log (kept small by rotation)."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path

LOG_DIR = Path(os.environ.get("BANKER_LOG_DIR") or Path(__file__).resolve().parent / "logs")


def setup() -> None:
    """Safe to call on every rerun: the handlers are only added once."""
    logger = logging.getLogger("finance_app")
    if any(getattr(h, "_banker", False) for h in logger.handlers):
        return
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        handlers.append(RotatingFileHandler(LOG_DIR / "app.log", maxBytes=500_000, backupCount=3, encoding="utf-8"))
    except OSError:
        pass  # a read-only server still logs to the terminal
    for handler in handlers:
        handler.setFormatter(formatter)
        handler._banker = True  # type: ignore[attr-defined]
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False