import asyncio
import time
import json
import uuid
from collections import defaultdict
from typing import Optional
from urllib.parse import urlparse

from loguru import logger

from new.config import settings


class TokenBucket:
    def __init__(self, rate: float = 1.0, burst: int = 3):
        self.rate = rate
        self.burst = burst
        self.tokens = burst
        self.last_refill = time.monotonic()
        self._lock = asyncio.Lock()

    async def acquire(self) -> float:
        async with self._lock:
            now = time.monotonic()
            elapsed = now - self.last_refill
            self.tokens = min(self.burst, self.tokens + elapsed * self.rate)
            self.last_refill = now
            if self.tokens >= 1.0:
                self.tokens -= 1.0
                return 0.0
            wait = (1.0 - self.tokens) / self.rate
            self.tokens = 0.0
            self.last_refill = now + wait
        await asyncio.sleep(wait)
        return wait


class DomainRateLimiter:
    def __init__(self, default_rate: float = 1.0):
        self._buckets: dict[str, TokenBucket] = {}
        self._default_rate = default_rate

    def _get_domain(self, url: str) -> str:
        return urlparse(url).hostname or "unknown"

    async def wait(self, url: str):
        domain = self._get_domain(url)
        if domain not in self._buckets:
            self._buckets[domain] = TokenBucket(rate=self._default_rate)
        await self._buckets[domain].acquire()


class RedisTokenBucket:
    """Redis-backed distributed sliding-window rate limiter.

    Keeps one sorted set of request timestamps per key and admits at most
    ``max_requests`` per ``window`` seconds across every process sharing the
    Redis instance. Falls back to the in-memory token bucket if Redis is not
    configured or a Redis call fails.
    """

    def __init__(
        self,
        redis_client=None,
        max_requests: Optional[int] = None,
        window: float = 60.0,
        local: Optional[TokenBucket] = None,
    ):
        self._redis = redis_client
        self._max_requests = (
            max_requests if max_requests is not None else settings.llm_rate_per_minute
        )
        self._window = window
        self._local = local or TokenBucket(
            rate=settings.llm_rate_per_minute / 60.0,
            burst=settings.llm_burst_size,
        )
        self._warned = False

    async def _try_admit(self, key: str) -> float:
        """Admit one request now (returns 0.0) or return seconds to wait."""
        now = time.time()
        member = f"{now:.6f}:{uuid.uuid4().hex}"
        # Add first, then count, inside one MULTI/EXEC: concurrent callers can
        # never both see a free slot and overshoot the limit.
        pipe = self._redis.pipeline(transaction=True)
        pipe.zremrangebyscore(key, 0, now - self._window)
        pipe.zadd(key, {member: now})
        pipe.zcard(key)
        pipe.expire(key, int(self._window * 2) + 1)
        results = await pipe.execute()
        if int(results[2]) <= self._max_requests:
            return 0.0
        await self._redis.zrem(key, member)
        oldest = await self._redis.zrange(key, 0, 0, withscores=True)
        if not oldest:
            return 0.0
        return max(float(oldest[0][1]) + self._window - time.time(), 0.001)

    async def acquire(self, key: str = "default") -> float:
        if not self._redis or not settings.redis_enabled:
            return await self._local.acquire()

        waited = 0.0
        try:
            while True:
                wait = await self._try_admit(key)
                if wait <= 0:
                    return waited
                await asyncio.sleep(wait)
                waited += wait
        except asyncio.CancelledError:
            raise
        except Exception as e:
            if not self._warned:
                self._warned = True
                logger.warning(
                    "Redis rate limiter unavailable ({}: {}); "
                    "using in-memory token bucket",
                    type(e).__name__,
                    e,
                )
            return waited + await self._local.acquire()


class RedisDomainRateLimiter(DomainRateLimiter):
    """Per-domain scraper limiter shared through Redis.

    Admits ``default_rate`` requests per one-second sliding window for each
    hostname. Same ``wait(url)`` interface as ``DomainRateLimiter``; each
    domain keeps a local token bucket to fall back on if Redis fails mid-run.
    """

    KEY_PREFIX = "ratelimit:domain:"

    def __init__(self, redis_client, default_rate: float = 1.0, window: float = 1.0):
        super().__init__(default_rate)
        self._redis = redis_client
        self._window = window
        self._limiters: dict[str, RedisTokenBucket] = {}

    async def wait(self, url: str):
        domain = self._get_domain(url)
        if domain not in self._limiters:
            self._limiters[domain] = RedisTokenBucket(
                self._redis,
                max_requests=max(1, int(self._default_rate * self._window)),
                window=self._window,
                local=TokenBucket(rate=self._default_rate),
            )
        await self._limiters[domain].acquire(f"{self.KEY_PREFIX}{domain}")


def build_domain_rate_limiter(redis_client=None) -> DomainRateLimiter:
    """Redis sliding-window limiter when a client is connected, else the
    in-memory per-domain token bucket."""
    if redis_client is not None and settings.redis_enabled:
        return RedisDomainRateLimiter(redis_client, settings.rate_limit_per_domain)
    logger.debug("Scraper rate limiter: in-memory token bucket (Redis not in use)")
    return DomainRateLimiter(settings.rate_limit_per_domain)


class LLMRateLimiter:
    """Manages LLM token usage and rate limiting.

    Tracks cumulative token usage across runs and provides a distributed
    rate limit via Redis. Falls back to in-memory when Redis is off.
    """

    def __init__(self, redis_client=None):
        self._redis = redis_client
        self._bucket = RedisTokenBucket(redis_client)
        self._local_tokens: dict[str, int] = defaultdict(int)
        self._lock = asyncio.Lock()

    async def check_rate_limit(self, key: str = "llm:global") -> float:
        return await self._bucket.acquire(key)

    async def record_token_usage(self, tokens: int, key: str = "llm:global"):
        if self._redis and settings.redis_enabled:
            try:
                await self._redis.hincrby("llm:token_usage", key, tokens)
                total = await self._redis.hget("llm:token_usage", key)
                return int(total) if total else 0
            except Exception:
                pass
        async with self._lock:
            self._local_tokens[key] += tokens
            return self._local_tokens[key]

    async def get_token_usage(self, key: str = "llm:global") -> int:
        if self._redis and settings.redis_enabled:
            try:
                val = await self._redis.hget("llm:token_usage", key)
                return int(val) if val else 0
            except Exception:
                pass
        async with self._lock:
            return self._local_tokens.get(key, 0)

    async def reset(self, key: str = "llm:global"):
        if self._redis and settings.redis_enabled:
            try:
                await self._redis.hdel("llm:token_usage", key)
            except Exception:
                pass
        async with self._lock:
            self._local_tokens[key] = 0


_llm_rate_limiter: Optional[LLMRateLimiter] = None


def get_llm_rate_limiter(redis_client=None) -> LLMRateLimiter:
    global _llm_rate_limiter
    if _llm_rate_limiter is None:
        _llm_rate_limiter = LLMRateLimiter(redis_client)
    return _llm_rate_limiter
