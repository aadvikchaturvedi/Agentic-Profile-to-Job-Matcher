"""Redis sliding-window limiter and its in-memory fallback (fakeredis, no server)."""

import asyncio
import time

import fakeredis
import pytest

from new import redis_client
from new.config import settings
from new.rate_limiter import (
    DomainRateLimiter,
    RedisDomainRateLimiter,
    RedisTokenBucket,
    TokenBucket,
    build_domain_rate_limiter,
)

LIMIT = 3
WINDOW = 0.4


def _max_in_any_window(stamps: list[float], window: float) -> int:
    """Most stamps inside any window, measured with 10% slack.

    Stamps are taken after acquire() returns, so event-loop jitter can pull two
    admissions that Redis spaced a full window apart slightly closer together.
    """
    window *= 0.9
    stamps = sorted(stamps)
    return max(
        sum(1 for t in stamps if start <= t < start + window) for start in stamps
    )


@pytest.fixture
def fake_server():
    return fakeredis.FakeServer()


def _client(server):
    return fakeredis.FakeAsyncRedis(server=server, decode_responses=True)


async def test_sliding_window_never_exceeds_limit(redis_on, fake_server):
    limiter = RedisTokenBucket(_client(fake_server), max_requests=LIMIT, window=WINDOW)
    stamps = []
    start = time.time()
    for _ in range(3 * LIMIT + 1):
        await limiter.acquire("test:key")
        stamps.append(time.time())

    assert _max_in_any_window(stamps, WINDOW) <= LIMIT
    # First LIMIT requests pass immediately, the 10th needs three full windows.
    assert stamps[LIMIT - 1] - start < WINDOW / 2
    assert stamps[-1] - start >= 3 * WINDOW * 0.95


async def test_limit_is_shared_between_clients(redis_on, fake_server):
    """Two limiter instances (two 'processes') on one Redis share one budget."""
    a = RedisTokenBucket(_client(fake_server), max_requests=LIMIT, window=WINDOW)
    b = RedisTokenBucket(_client(fake_server), max_requests=LIMIT, window=WINDOW)
    stamps = []

    async def worker(limiter):
        for _ in range(4):
            await limiter.acquire("test:shared")
            stamps.append(time.time())

    await asyncio.gather(worker(a), worker(b))
    assert len(stamps) == 8
    assert _max_in_any_window(stamps, WINDOW) <= LIMIT


async def test_domain_limiter_keys_are_per_host(redis_on, fake_server, monkeypatch):
    # Production window: 1 s, so default_rate=2 admits 2 requests per host per second.
    client = _client(fake_server)
    limiter = RedisDomainRateLimiter(client, default_rate=2, window=1.0)
    start = time.time()
    await asyncio.gather(
        limiter.wait("https://a.example/jobs"),
        limiter.wait("https://a.example/jobs?page=2"),
        limiter.wait("https://b.example/jobs"),
        limiter.wait("https://b.example/jobs?page=2"),
    )
    assert time.time() - start < 0.5  # 2 per host fits in one window
    assert await client.zcard("ratelimit:domain:a.example") == 2
    assert await client.zcard("ratelimit:domain:b.example") == 2

    await limiter.wait("https://a.example/jobs?page=3")  # third must wait
    assert time.time() - start >= 0.95


async def test_factory_uses_redis_only_when_enabled_and_connected(redis_on, fake_server):
    assert isinstance(build_domain_rate_limiter(_client(fake_server)), RedisDomainRateLimiter)
    plain = build_domain_rate_limiter(None)
    assert type(plain) is DomainRateLimiter


def test_factory_falls_back_when_redis_disabled(fake_server):
    assert settings.redis_enabled is False
    assert type(build_domain_rate_limiter(_client(fake_server))) is DomainRateLimiter


async def test_init_redis_disabled_logs_and_returns_none(log_messages):
    assert await redis_client.init_redis() is None
    assert redis_client.get_redis() is None
    assert any("Redis disabled" in m for m in log_messages)


async def test_init_redis_unreachable_falls_back(redis_on, monkeypatch, log_messages):
    monkeypatch.setattr(settings, "redis_url", "redis://127.0.0.1:1/0")
    assert await redis_client.init_redis() is None
    assert redis_client.get_redis() is None
    assert any("unreachable" in m and "falling back" in m for m in log_messages)
    assert type(build_domain_rate_limiter(redis_client.get_redis())) is DomainRateLimiter


async def test_init_redis_reachable_sets_client(redis_on, fake_server):
    client = _client(fake_server)
    try:
        assert await redis_client.init_redis(client) is client
        assert redis_client.get_redis() is client
    finally:
        await redis_client.close_redis()
    assert redis_client.get_redis() is None


class _BrokenRedis:
    """A client whose server went away after startup."""

    def pipeline(self, transaction=True):
        raise ConnectionError("connection lost")


async def test_redis_failure_mid_run_falls_back_to_token_bucket(redis_on, log_messages):
    limiter = RedisTokenBucket(
        _BrokenRedis(), max_requests=1, window=60, local=TokenBucket(rate=100, burst=2)
    )
    for _ in range(3):
        await limiter.acquire("k")  # must not raise
    assert sum("in-memory token bucket" in m for m in log_messages) == 1  # warned once
    assert limiter._local.tokens < 2  # the local bucket did the limiting


async def test_in_memory_domain_limiter_unchanged():
    limiter = DomainRateLimiter(default_rate=50)
    start = time.monotonic()
    for _ in range(5):  # burst of 3, then 2 more at 50/s
        await limiter.wait("https://example.com/jobs")
    elapsed = time.monotonic() - start
    assert 0.03 <= elapsed < 0.5
