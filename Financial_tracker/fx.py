"""Exchange rates and a (simulated) transfer estimate. No Streamlit in here, so it is testable.

Live rates come from the free open-access endpoint of ExchangeRate-API
(https://www.exchangerate-api.com), which updates about once a day. If it cannot be
reached, a small table of approximate sample rates is used instead, and the app says so.
Rates are for information only.
"""

from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from typing import Any
import urllib.request

import db

RATE_URL = "https://open.er-api.com/v6/latest/{base}"
CACHE_SECONDS = 3600  # good rates are reused for an hour
RETRY_SECONDS = 120  # after a failure, do not retry (and wait on a timeout) for 2 minutes
MAX_RESPONSE_BYTES = 300_000
STALE_SECONDS = 24 * 3600  # if a refresh fails, keep using real rates up to a day old
FEE_RATE = 0.01  # illustrative 1% fee used by the simulation; real providers differ

CURRENCY_NAMES = {
    "USD": "US Dollar", "EUR": "Euro", "GBP": "British Pound", "KES": "Kenyan Shilling",
    "UGX": "Ugandan Shilling", "TZS": "Tanzanian Shilling", "RWF": "Rwandan Franc",
    "NGN": "Nigerian Naira", "GHS": "Ghanaian Cedi", "ZAR": "South African Rand",
    "EGP": "Egyptian Pound", "MAD": "Moroccan Dirham", "ETB": "Ethiopian Birr",
    "INR": "Indian Rupee", "PKR": "Pakistani Rupee", "BDT": "Bangladeshi Taka",
    "CNY": "Chinese Yuan", "JPY": "Japanese Yen", "KRW": "South Korean Won",
    "SGD": "Singapore Dollar", "AED": "UAE Dirham", "SAR": "Saudi Riyal",
    "TRY": "Turkish Lira", "CAD": "Canadian Dollar", "AUD": "Australian Dollar",
    "NZD": "New Zealand Dollar", "CHF": "Swiss Franc", "BRL": "Brazilian Real",
    "MXN": "Mexican Peso", "PHP": "Philippine Peso",
}

# Approximate values per 1 USD, only used when live rates cannot be fetched.
FALLBACK_RATES = {
    "USD": 1.0, "EUR": 0.92, "GBP": 0.79, "KES": 129.0, "UGX": 3700.0, "TZS": 2600.0,
    "RWF": 1400.0, "NGN": 1500.0, "GHS": 15.0, "ZAR": 18.0, "EGP": 49.0, "MAD": 10.0,
    "ETB": 125.0, "INR": 84.0, "PKR": 280.0, "BDT": 120.0, "CNY": 7.2, "JPY": 150.0,
    "KRW": 1350.0, "SGD": 1.34, "AED": 3.67, "SAR": 3.75, "TRY": 34.0, "CAD": 1.4,
    "AUD": 1.55, "NZD": 1.7, "CHF": 0.88, "BRL": 5.5, "MXN": 20.0, "PHP": 58.0,
}

_CODE = re.compile(r"[A-Z]{3}")
_lock = threading.Lock()  # protects the cache; never held while waiting on the network
_fetching = threading.Lock()  # only one request to the rate service at a time
_cache: dict[str, Any] = {"value": None, "at": 0.0, "ok": False, "good": None, "good_at": 0.0}


def _http_get(url: str, timeout: float = 5.0) -> bytes:
    if not url.startswith("https://"):
        raise ValueError("Only https addresses are allowed.")
    request = urllib.request.Request(url, headers={"User-Agent": "finance-tracker-demo"})
    # urlopen's timeout covers each wait, so a slow trickle also needs a limit on the total.
    deadline = time.monotonic() + timeout * 2
    body = bytearray()
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 (https checked above)
        while len(body) <= MAX_RESPONSE_BYTES:
            if time.monotonic() > deadline:
                raise TimeoutError("The rate service is too slow.")
            chunk = response.read1(65536)
            if not chunk:
                break
            body += chunk
    return bytes(body)


def parse_rates(raw: bytes) -> dict:
    """Validate a response from the rate service and return {"rates", "as_of", "live"}."""
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError("Rate response is too large.")
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("result") != "success" or not isinstance(data.get("rates"), dict):
        raise ValueError("Unexpected rate response.")
    rates: dict[str, float] = {}
    for code, value in data["rates"].items():
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if isinstance(code, str) and _CODE.fullmatch(code) and math.isfinite(number) and number > 0:
            rates[code] = number
    if "USD" not in rates or len(rates) < 10:
        raise ValueError("Rate response is missing data.")
    return {"rates": rates, "as_of": str(data.get("time_last_update_utc") or "unknown"), "live": True}


def fallback_rates() -> dict:
    return {"rates": dict(FALLBACK_RATES), "as_of": "approximate sample rates (live rates unavailable)", "live": False}


def get_rates(fetcher=_http_get, now=time.time) -> dict:
    """Live rates (cached). If a refresh fails, recent real rates, otherwise the sample table."""
    with _lock:
        age = now() - _cache["at"]
        if _cache["value"] is not None and age < (CACHE_SECONDS if _cache["ok"] else RETRY_SECONDS):
            return _cache["value"]
    if not _fetching.acquire(blocking=False):
        # Someone else is already asking: do not make this visitor wait too.
        with _lock:
            return _cache["value"] or fallback_rates()
    try:
        try:
            value, ok = parse_rates(fetcher(RATE_URL.format(base="USD"))), True
        except Exception as exc:  # network down, bad JSON, odd response
            logging.getLogger("finance_app").warning("Exchange rates could not be refreshed: %s", exc)
            value, ok = fallback_rates(), False
        with _lock:
            if ok:
                _cache.update(good=value, good_at=now())
            elif _cache["good"] is not None and now() - _cache["good_at"] < STALE_SECONDS:
                value = {**_cache["good"], "stale": True}
            _cache.update(value=value, at=now(), ok=ok)
        return value
    finally:
        _fetching.release()


def reset_cache() -> None:
    with _lock:
        _cache.update(value=None, at=0.0, ok=False, good=None, good_at=0.0)


def _rate(rates: dict[str, float], code: str) -> float:
    code = (code or "").strip().upper()
    if code not in rates:
        raise ValueError(f"Unknown currency: {code or '(none)'}.")
    return rates[code]


MAX_CONVERT = 1e15  # a total of many entries can exceed the single-entry limit in db.py


def convert(amount: float, src: str, dst: str, rates: dict[str, float]) -> float:
    try:
        value = float(amount)
    except (TypeError, ValueError):
        raise ValueError("Amount must be a number.") from None
    if not math.isfinite(value) or value <= 0:
        raise ValueError("Amount must be a real number greater than zero.")
    if value > MAX_CONVERT:
        raise ValueError("Amount is too large to convert.")
    return round(value / _rate(rates, src) * _rate(rates, dst), 2)


def rate_between(src: str, dst: str, rates: dict[str, float]) -> float:
    return _rate(rates, dst) / _rate(rates, src)


def estimate_transfer(amount: float, src: str, dst: str, rates: dict[str, float]) -> dict:
    """What a transfer would look like. Illustration only: no money moves."""
    value = db._clean_amount(amount, "Amount")
    fee = round(value * FEE_RATE, 2)
    return {
        "send": round(value, 2),
        "fee": fee,
        "received": convert(value - fee, src, dst, rates) if value > fee else 0.0,
        "rate": rate_between(src, dst, rates),
    }


def normalize_phone(raw: str) -> str:
    """Digits with an optional leading +, 8 to 15 digits. Raises ValueError otherwise."""
    cleaned = re.sub(r"[ \-()]", "", (raw or "").strip())
    if not re.fullmatch(r"\+?\d{8,15}", cleaned):
        raise ValueError("Enter the phone number with its country code, for example +254712345678.")
    return cleaned


def mask_phone(phone: str) -> str:
    """+254712345678 becomes +254•••••678: never show or keep the full number."""
    return phone[:4] + "•" * max(0, len(phone) - 7) + phone[-3:]