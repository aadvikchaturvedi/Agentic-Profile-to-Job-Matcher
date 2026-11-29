"""EmbeddingCache must be a real LRU: reads refresh recency."""

import numpy as np

from new.agents import matching
from new.agents.matching import EmbeddingCache, MatchingAgent


def test_get_refreshes_recency():
    cache = EmbeddingCache(maxsize=2)
    cache.put("a", [1.0])
    cache.put("b", [2.0])
    assert cache.get("a") == [1.0]  # "a" is now most recently used
    cache.put("c", [3.0])  # evicts "b", the least recently used
    assert cache.get("b") is None
    assert cache.get("a") == [1.0]
    assert cache.get("c") == [3.0]


def test_eviction_is_oldest_first_without_reads():
    cache = EmbeddingCache(maxsize=3)
    for name in "abc":
        cache.put(name, [0.0])
    cache.put("d", [0.0])
    assert cache.get("a") is None
    assert all(cache.get(name) is not None for name in "bcd")


def test_put_existing_key_updates_value_and_recency():
    cache = EmbeddingCache(maxsize=2)
    cache.put("a", [1.0])
    cache.put("b", [2.0])
    cache.put("a", [9.0])  # rewrite: no growth, "a" becomes most recent
    assert cache.size == 2
    cache.put("c", [3.0])
    assert cache.get("b") is None
    assert cache.get("a") == [9.0]


def test_capacity_bound():
    cache = EmbeddingCache(maxsize=8)
    for i in range(100):
        cache.put(f"text-{i}", [float(i)])
        assert cache.size <= 8
    assert cache.size == 8
    assert cache.get("text-91") is None
    assert [cache.get(f"text-{i}") for i in range(92, 100)] == [[float(i)] for i in range(92, 100)]


def test_hit_and_miss_counters():
    cache = EmbeddingCache(maxsize=4)
    assert (cache.hits, cache.misses, cache.hit_rate) == (0, 0, 0.0)
    assert cache.get("x") is None
    cache.put("x", [1.0])
    cache.get("x")
    cache.get("x")
    cache.get("y")
    assert (cache.hits, cache.misses) == (2, 2)
    assert cache.hit_rate == 0.5
    cache.clear()
    assert (cache.hits, cache.misses, cache.size) == (0, 0, 0)


class _MockEncoder:
    """Stands in for SentenceTransformer (model download is not available offline)."""

    def __init__(self):
        self.calls = 0

    def encode(self, texts, normalize_embeddings=True):
        self.calls += 1
        vecs = np.array([[len(t), 1.0, 0.0] for t in texts], dtype=float)
        return vecs / np.linalg.norm(vecs, axis=1, keepdims=True)


async def test_compute_similarity_skips_encoder_on_cached_pair(monkeypatch):
    encoder = _MockEncoder()
    monkeypatch.setattr(matching, "_EMBEDDER_INSTANCE", encoder)
    monkeypatch.setattr(matching, "_NUMPY", np)
    monkeypatch.setattr(matching, "_embedding_cache", EmbeddingCache(maxsize=16))

    agent = MatchingAgent()
    first = await agent._compute_similarities("resume text", ["job text"])
    second = await agent._compute_similarities("resume text", ["job text"])
    assert encoder.calls == 1
    assert abs(first[0] - second[0]) < 1e-9
    assert (matching._embedding_cache.hits, matching._embedding_cache.misses) == (2, 2)
