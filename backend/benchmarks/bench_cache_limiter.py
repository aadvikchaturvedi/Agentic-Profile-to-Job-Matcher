"""Offline micro-benchmarks for the embedding cache and the rate limiters.

    python backend/benchmarks/bench_cache_limiter.py   # writes backend/benchmarks/results.json

No network. The cache benchmark counts encoder calls on a seeded synthetic
workload (it does not run the sentence-transformer, so it reports calls saved,
not wall-clock speed-up). The Redis limiter runs against fakeredis.
"""

import asyncio
import json
import math
import os
import random
import sys
import time
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from loguru import logger  # noqa: E402

logger.remove()

from new.agents.matching import EmbeddingCache  # noqa: E402
from new.config import settings  # noqa: E402
from new.rate_limiter import RedisTokenBucket, TokenBucket  # noqa: E402


class FifoCache:
    """The previous eviction policy (insertion order, reads don't refresh)."""

    def __init__(self, maxsize):
        self._d, self._max = OrderedDict(), maxsize
        self.hits = self.misses = 0

    def get(self, k):
        if k in self._d:
            self.hits += 1
            return self._d[k]
        self.misses += 1
        return None

    def put(self, k, v):
        if k not in self._d and len(self._d) >= self._max:
            self._d.popitem(last=False)
        self._d[k] = v


def workload(n_requests, n_unique, hot_share, hot_prob, seed):
    """Job texts seen across runs: a hot set (re-posted listings) plus a long tail."""
    rng = random.Random(seed)
    hot = int(n_unique * hot_share)
    out = []
    for _ in range(n_requests):
        if rng.random() < hot_prob:
            out.append(f"job-{rng.randrange(hot)}")
        else:
            out.append(f"job-{rng.randrange(hot, n_unique)}")
    return out


def run_cache(cache, texts):
    encodes = 0
    for t in texts:
        if cache.get(t) is None:
            encodes += 1
            cache.put(t, [0.0])
    return encodes


def bench_cache():
    rows = []
    for capacity in (256, 1024, 2048):
        texts = workload(50_000, 10_000, hot_share=0.1, hot_prob=0.8, seed=7)
        lru_encodes = run_cache(EmbeddingCache(maxsize=capacity), texts)
        fifo_encodes = run_cache(FifoCache(capacity), texts)
        rows.append({
            "capacity": capacity,
            "requests": len(texts),
            "unique_texts": len(set(texts)),
            "lru_hit_rate": round(1 - lru_encodes / len(texts), 4),
            "fifo_hit_rate": round(1 - fifo_encodes / len(texts), 4),
            "lru_encoder_calls_saved": round(1 - lru_encodes / len(texts), 4),
        })
    return {
        "workload": "50,000 lookups over 10,000 texts; 80% of lookups hit the hottest 10% (seed 7)",
        "results": rows,
    }


async def bench_token_bucket(rate=5.0, burst=3, n=33):
    tb = TokenBucket(rate=rate, burst=burst)
    t0 = time.monotonic()
    stamps = sorted(await asyncio.gather(*[_stamp(tb.acquire, t0) for _ in range(n)]))
    span = stamps[-1] - stamps[burst - 1]
    achieved = (n - burst) / span
    return {
        "configured_rate_per_s": rate,
        "burst": burst,
        "requests": n,
        "achieved_rate_per_s": round(achieved, 3),
        "rate_error_pct": round((achieved - rate) / rate * 100, 2),
    }


async def _stamp(fn, t0, *args):
    await fn(*args)
    return time.monotonic() - t0


async def bench_redis_window(limit=5, window=0.5, n=21, clients=2):
    import fakeredis

    settings.redis_enabled = True
    server = fakeredis.FakeServer()
    limiters = [
        RedisTokenBucket(
            fakeredis.FakeAsyncRedis(server=server, decode_responses=True),
            max_requests=limit,
            window=window,
        )
        for _ in range(clients)
    ]
    t0 = time.monotonic()
    stamps = sorted(await asyncio.gather(*[
        _stamp(limiters[i % clients].acquire, t0, "bench:key") for i in range(n)
    ]))
    # Admitted requests per window across both clients.
    worst = max(sum(1 for t in stamps if s <= t < s + window * 0.9) for s in stamps)
    # Requests beyond the first window are admitted a full window at a time.
    expected_s = math.ceil((n - limit) / limit) * window
    return {
        "limit_per_window": limit,
        "window_s": window,
        "clients_sharing_redis": clients,
        "requests": n,
        "max_admitted_in_any_window": worst,
        "total_time_s": round(stamps[-1], 3),
        "ideal_total_time_s": round(expected_s, 3),
        "note": "fakeredis; window check uses 10% slack for event-loop jitter",
    }


async def main():
    out = {
        "embedding_cache": bench_cache(),
        "token_bucket": await bench_token_bucket(),
        "redis_sliding_window": await bench_redis_window(),
        "python": sys.version.split()[0],
        "cpu_count": os.cpu_count(),
    }
    path = Path(__file__).with_name("results.json")
    path.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
