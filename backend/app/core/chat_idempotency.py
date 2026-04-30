"""Process-local idempotency cache for chat (duplicate key within TTL returns prior response)."""
from __future__ import annotations

import time
from threading import Lock
from typing import Any

_TTL_SECONDS = 30.0
_lock = Lock()
_store: dict[str, tuple[float, dict[str, Any]]] = {}


def get_cached_response(key: str) -> dict[str, Any] | None:
    if not key:
        return None
    now = time.monotonic()
    with _lock:
        rec = _store.get(key)
        if not rec:
            return None
        expires_at, payload = rec
        if now > expires_at:
            del _store[key]
            return None
        return payload


def set_cached_response(key: str, payload: dict[str, Any]) -> None:
    if not key:
        return
    with _lock:
        _store[key] = (time.monotonic() + _TTL_SECONDS, payload)
