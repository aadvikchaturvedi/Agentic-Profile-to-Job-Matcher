import asyncio
import threading
import time

import numpy as np

from new.agents import matching


class Model:
    """Fails the test if two threads are ever inside the model together."""

    def __init__(self):
        self.calls, self.inside, self.overlap = [], 0, False
        self.guard = threading.Lock()

    def encode(self, texts, normalize_embeddings):
        with self.guard:
            self.inside += 1
            self.overlap |= self.inside > 1
        time.sleep(0.02)
        self.calls.append(list(texts))
        with self.guard:
            self.inside -= 1
        return np.array([[1.0, 0.0] if "py" in t else [0.0, 1.0] for t in texts])


async def test_model_is_batched_and_never_entered_twice(monkeypatch):
    model = Model()
    monkeypatch.setattr(matching, "_EMBEDDER_INSTANCE", model)
    monkeypatch.setattr(matching, "_NUMPY", np)
    monkeypatch.setattr(matching, "_embedding_cache", matching.EmbeddingCache(maxsize=2))
    agent = matching.MatchingAgent()
    jobs = [f"{'py' if i % 2 else 'x'} {i}" for i in range(50)]
    results = await asyncio.gather(*(agent._compute_similarities(f"py {n}a", jobs) for n in range(6)))
    assert not model.overlap and len(model.calls) == 6
    assert all(r == [float(i % 2) for i in range(50)] for r in results)


async def test_model_failure_falls_back_to_keywords(monkeypatch):
    class Broken:
        def encode(self, *a, **k):
            raise RuntimeError

    monkeypatch.setattr(matching, "_EMBEDDER_INSTANCE", Broken())
    monkeypatch.setattr(matching, "_NUMPY", np)
    out = await matching.MatchingAgent()._compute_similarities("python sql", ["python sql", "chef"])
    assert out == [1.0, 0.0]


def test_ai_skill_claims_are_checked():
    data = {"matched_skills": ["python", "Rust"], "missing_skills": ["Docker", "AWS", "Kafka", 5, "Senior Wizard"]}
    matched, missing = matching.check_skills(data, ["Python", "Docker", "AWS"], "Engineer: Python, Docker and Kafka")
    assert matched == ["Python", "Docker"]  # Docker is the candidate's; AWS isn't in the job
    assert missing == ["Kafka"]


async def test_ai_scorer_receives_the_description():
    from new.agents.enrichment import EnrichmentAgent
    out = await EnrichmentAgent().run({"jobs": [{"title": "Dev", "company": "A", "text_snippet": "Needs Kafka"}]})
    assert out["enriched_jobs"][0]["text_snippet"] == "Needs Kafka"
