"""In-memory sliding-window limits. Correct for one process, which SQLite needs anyway."""
import ipaddress
import os
import time
from collections import deque
from typing import Callable

from fastapi import HTTPException, Request

from new.auth import Owner
from new.config import settings

WINDOW_SECONDS = 3600
_hits: dict[str, deque[float]] = {}


def reset() -> None:
    _hits.clear()


def forget_old() -> None:
    cutoff = time.monotonic() - WINDOW_SECONDS
    for key in [k for k, q in _hits.items() if not q or q[-1] <= cutoff]:
        del _hits[key]


def client_ip(request: Request) -> str:
    # Fly's proxy overwrites this header; anywhere else it could be forged.
    raw = request.headers.get("fly-client-ip") if os.getenv("FLY_APP_NAME") else None
    raw = raw or (request.client.host if request.client else "unknown")
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        return raw
    # One IPv6 customer usually controls a whole /64.
    return str(ipaddress.ip_network(f"{ip}/64", strict=False)) if ip.version == 6 else raw


def _check(keys: list[tuple[str, int]]) -> None:
    now = time.monotonic()
    if len(_hits) > 10_000:
        forget_old()
    queues = []
    for key, limit in keys:
        q = _hits.setdefault(key, deque())
        while q and q[0] <= now - WINDOW_SECONDS:
            q.popleft()
        if len(q) >= limit:
            wait = int(q[0] + WINDOW_SECONDS - now) + 1
            raise HTTPException(
                status_code=429,
                detail=f"Too many requests. Try again in {wait // 60 + 1} minutes.",
                headers={"Retry-After": str(wait)},
            )
        queues.append(q)
    for q in queues:
        q.append(now)


def rate_limit(kind: str) -> Callable[[Request, str], None]:
    def dependency(request: Request, owner: Owner) -> None:
        limit = getattr(settings, f"{kind}_per_hour")
        _check([
            (f"{kind}:id:{owner}", limit),
            (f"{kind}:ip:{client_ip(request)}", limit * settings.ip_multiplier),
        ])

    return dependency
