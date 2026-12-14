"""A small sliding-window rate limiter, shared by everyone using this server.

Counts are kept in memory, so they reset when the app restarts.
"""

from __future__ import annotations

from collections import deque
import threading
import time

_hits: dict[str, deque] = {}
_done: dict[str, float] = {}
_lock = threading.Lock()


def check(key: str, limit: int, window: float, now: float | None = None) -> None:
    """Count one attempt. Raise ValueError if `key` already had `limit` in the last `window` seconds."""
    now = time.monotonic() if now is None else now
    with _lock:
        hits = _hits.setdefault(key, deque())
        while hits and hits[0] <= now - window:
            hits.popleft()
        if len(hits) >= limit:
            wait = hits[0] + window - now
            raise ValueError(f"Too many requests. Try again in {max(1, round(wait))} seconds.")
        hits.append(now)


def once(key: str, window: float, action, message: str, now: float | None = None):
    """Run `action` unless the same `key` already succeeded in the last `window` seconds."""
    now = time.monotonic() if now is None else now
    with _lock:
        if _done.get(key, float("-inf")) > now:
            raise ValueError(message)
        _done[key] = now + window  # claim it first, so a second click cannot slip in
    try:
        return action()
    except BaseException:
        with _lock:
            _done.pop(key, None)  # it failed, so trying again is fine
        raise


def forget(prefix: str) -> None:
    """Allow submissions starting with `prefix` to be made again."""
    with _lock:
        for key in [k for k in _done if k.startswith(prefix)]:
            del _done[key]


def reset() -> None:
    with _lock:
        _hits.clear()
        _done.clear()