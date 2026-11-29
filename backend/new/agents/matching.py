import json
import re
import math
import hashlib
import asyncio
import threading
from collections import OrderedDict
from functools import lru_cache
from typing import Any, Optional
from pydantic import BaseModel

from loguru import logger

from new.agents.base import BaseAgent, EventCallback
from new.llm_client import LLMClient as LLMClientImpl
from new.config import settings
from new.text_match import has_word, str_list


class ScoringSchema(BaseModel):
    match_score: int
    matched_skills: list[str]
    missing_skills: list[str]
    improvement_notes: str
    reasoning: str


SCORING_RUBRIC = (
    "Score each job against the candidate's resume on a 1-10 scale:\n"
    "- 9-10: directly matches title/seniority, nearly all required skills present\n"
    "- 6-8: strong overlap, 1-3 notable skill gaps, comparable seniority\n"
    "- 3-5: partial overlap, meaningfully different seniority or missing core requirements\n"
    "- 1-2: different domain/role entirely, resume not a reasonable fit\n"
    "Return a JSON object with keys: match_score (integer 1-10), matched_skills (list of strings), "
    "missing_skills (list of strings), improvement_notes (string).\n"
    "matched_skills: skills the job asks for that the candidate has. "
    "missing_skills: skills the job asks for that the candidate does NOT have. "
    "Never list a skill the job does not mention.\n"
    "Respond ONLY with valid JSON. No preamble, no markdown, no code fences."
)

SCORING_TIMEOUT = 60.0

# The model is not thread-safe: parallel calls crashed the whole process
# (memory corruption in the Mac GPU backend, hence device="cpu" too).
_ENCODE_LOCK = threading.Lock()
_EMBEDDER_INSTANCE: Any = None  # SentenceTransformer, imported lazily
_NUMPY: Any = None  # numpy module, imported lazily
_EMBEDDER_ATTEMPTED = False


async def _try_load_embedder_background():
    """Attempt to load the embedder in a background task. Doesn't block."""
    global _EMBEDDER_ATTEMPTED
    if _EMBEDDER_ATTEMPTED:
        return
    _EMBEDDER_ATTEMPTED = True
    try:
        await asyncio.to_thread(_load_embedder)
        logger.info("Embedding model loaded")
    except Exception as e:
        logger.warning("Embedding model unavailable, using keywords: {}", type(e).__name__)


def _load_embedder() -> None:
    global _EMBEDDER_INSTANCE, _NUMPY
    import numpy as np
    from sentence_transformers import SentenceTransformer

    def load(local_only: bool) -> Any:
        return SentenceTransformer("all-MiniLM-L6-v2", device="cpu", local_files_only=local_only)

    try:
        model = load(True)  # from disk, without contacting the model host
    except Exception:
        model = load(False)  # first use: download it
    _NUMPY = np
    _EMBEDDER_INSTANCE = model


def _has_embedder() -> bool:
    return _EMBEDDER_INSTANCE is not None and _NUMPY is not None


@lru_cache(maxsize=4096)
def _keyword_overlap(a_words: frozenset, b_words: frozenset) -> float:
    if not a_words or not b_words:
        return 0.0
    intersection = a_words & b_words
    union = a_words | b_words
    return len(intersection) / max(len(union), 1)


def _tokenize(text: str) -> frozenset:
    return frozenset(re.findall(r"[a-z][a-z0-9_+#.]+", text.lower()))


def _make_cache_key(text_a: str, text_b: str) -> str:
    return hashlib.sha256(f"{text_a}|{text_b}".encode()).hexdigest()


class EmbeddingCache:
    """LRU cache for computed embeddings, keyed by text hash.

    A hit moves the entry to the most-recently-used end, so the entry evicted
    at capacity is always the one that was read or written longest ago.
    """

    def __init__(self, maxsize: int = 2048):
        self._cache: OrderedDict[str, list[float]] = OrderedDict()
        self._maxsize = maxsize
        self.hits = 0
        self.misses = 0

    @staticmethod
    def _key(text: str) -> str:
        return hashlib.sha256(text.encode()).hexdigest()

    def get(self, text: str) -> Optional[list[float]]:
        key = self._key(text)
        vector = self._cache.get(key)
        if vector is None:
            self.misses += 1
            return None
        self._cache.move_to_end(key)
        self.hits += 1
        return vector

    def put(self, text: str, vector: list[float]):
        if self._maxsize <= 0:
            return
        key = self._key(text)
        if key in self._cache:
            self._cache.move_to_end(key)
        elif len(self._cache) >= self._maxsize:
            self._cache.popitem(last=False)
        self._cache[key] = vector

    def clear(self):
        self._cache.clear()
        self.hits = 0
        self.misses = 0

    @property
    def size(self) -> int:
        return len(self._cache)

    @property
    def hit_rate(self) -> float:
        total = self.hits + self.misses
        return self.hits / total if total else 0.0


_embedding_cache = EmbeddingCache(maxsize=2048)


def _embed_similarities(resume_text: str, job_texts: list[str]) -> list[float]:
    with _ENCODE_LOCK:
        texts = list(dict.fromkeys([resume_text, *job_texts]))
        # Kept locally as well, in case the cache evicts while filling up.
        vectors = {t: v for t in texts if (v := _embedding_cache.get(t)) is not None}
        missing = [t for t in texts if t not in vectors]
        if missing:
            for text, vector in zip(missing, _EMBEDDER_INSTANCE.encode(missing, normalize_embeddings=True)):
                vectors[text] = vector.tolist()
                _embedding_cache.put(text, vectors[text])
        resume = _NUMPY.array(vectors[resume_text])
        return [float(_NUMPY.dot(resume, _NUMPY.array(vectors[t]))) for t in job_texts]


def check_skills(data: dict, resume_skills: list[str], job_text: str) -> tuple[list[str], list[str]]:
    """Small models mix these lists up and invent entries, so check every claim:
    a skill must appear in the job, and whether the candidate has it is a fact."""
    have = {s.lower(): s for s in resume_skills}
    text = job_text.lower()
    claimed = str_list(data.get("matched_skills")) + str_list(data.get("missing_skills"))
    named = {s.lower(): s for s in [*claimed, *resume_skills] if has_word(s.lower(), text)}
    return (
        [have[k] for k in named if k in have],
        [s for k, s in named.items() if k not in have],
    )


class MatchingAgent(BaseAgent):
    def __init__(
        self,
        llm_client: Optional[LLMClientImpl] = None,
        on_event: Optional[EventCallback] = None,
    ):
        super().__init__("matching", llm_client, on_event)
        self._top_n = 30

    async def _compute_similarities(self, resume_text: str, job_texts: list[str]) -> list[float]:
        if _has_embedder():
            try:
                return await asyncio.to_thread(_embed_similarities, resume_text, job_texts)
            except Exception as e:
                logger.warning("Embedding failed, using keywords: {}", type(e).__name__)
        resume_tokens = _tokenize(resume_text)
        return [_keyword_overlap(resume_tokens, _tokenize(t)) for t in job_texts]

    async def _llm_score_job(
        self, resume_profile: dict, job: dict, similarity: float
    ) -> Optional[dict]:
        prompt = (
            f"{SCORING_RUBRIC}\n\n"
            f"Candidate Resume:\n"
            f"  Skills: {', '.join(resume_profile.get('skills', []))}\n"
            f"  Years Experience: {resume_profile.get('years_experience', 'N/A')}\n"
            f"  Titles Held: {', '.join(resume_profile.get('titles_held', []))}\n"
            f"  Seniority: {resume_profile.get('seniority_level', 'N/A')}\n\n"
            f"Job:\n"
            f"  Title: {job.get('title', '')}\n"
            f"  Company: {job.get('company', '')}\n"
            f"  Tech Stack: {', '.join(job.get('tech_stack', []))}\n"
            f"  Description: {job.get('text_snippet', '')[:2000]}\n"
            f"  Embedding Similarity: {similarity:.3f}\n"
        )

        for attempt in range(2):  # original + 1 retry
            try:
                raw = await self.llm_client.complete(prompt, expect_json=True)
                data = LLMClientImpl.parse_json(raw)
                matched, missing = check_skills(
                    data, resume_profile.get("skills", []), f"{job.get('title', '')} {job.get('text_snippet', '')}"
                )
                return {
                    "match_score": min(10, max(1, int(data.get("match_score", 5)))),
                    "matched_skills": matched,
                    "missing_skills": missing,
                    "improvement_notes": str(data.get("improvement_notes") or "")[:2000],
                    "reasoning": data.get("reasoning", ""),
                    "llm_scored": True,
                }
            except Exception as e:
                logger.error(
                    "LLM scoring attempt {} failed for job '{}': {}",
                    attempt + 1,
                    job.get("title", "Unknown"),
                    type(e).__name__,
                )
                if attempt == 0:
                    prompt = (
                        "Your previous response was not valid JSON. "
                        "Return ONLY the JSON object, no other text.\n\n"
                        + prompt
                    )
        return None

    async def run(self, context: dict) -> dict:
        run_id = context.get("run_id", "?")
        enriched_jobs = context.get("enriched_jobs", [])
        resume = context.get("resume")
        logger.info("[AGENT:MatchingAgent] run() ENTERED for run_id={}", run_id)

        if not resume:
            logger.info("MatchingAgent: no resume, skipping")
            await self.emit("skipped", "No active resume — skipping matching")
            return {"matches": [], "total": 0, "skipped": True}

        # LLM is optional: if it's down, we still score via similarity fallback.
        llm_ok = False
        try:
            llm_ok = await self.llm_client.health_check()
        except Exception as e:
            logger.warning(
                "MatchingAgent: LLM check failed (will fallback): {}: {}",
                type(e).__name__,
                e,
            )
            llm_ok = False

        if not llm_ok:
            logger.warning("MatchingAgent: LLM unavailable at {} — using similarity-only scoring", settings.llm_base_url)
            await self.emit(
                "progress",
                "LLM server is not reachable — using similarity-only scoring.",
            )

        # Fire off background embedder loading (won't block the pipeline)
        asyncio.ensure_future(_try_load_embedder_background())

        resume_skills = resume.get("parsed_skills", [])
        if isinstance(resume_skills, str):
            resume_skills = json.loads(resume_skills)

        resume_profile = {
            "skills": resume_skills,
            "years_experience": resume.get("years_experience"),
            "titles_held": resume.get("titles_held", []),
            "seniority_level": resume.get("seniority_level"),
        }
        if isinstance(resume_profile["titles_held"], str):
            resume_profile["titles_held"] = json.loads(resume_profile["titles_held"])

        if not enriched_jobs:
            await self.emit("completed", "No jobs to match")
            return {"matches": [], "total": 0}

        await self.emit(
            "started",
            f"Pre-filtering {len(enriched_jobs)} jobs...",
        )

        resume_text = (
            f"{' '.join(resume_profile['skills'])} "
            f"{resume_profile.get('years_experience', 0)} years "
            f"{' '.join(resume_profile['titles_held'])}"
        )
        job_texts = [
            f"{j.get('title', '')} {j.get('company', '')} {' '.join(j.get('tech_stack', []))}"
            for j in enriched_jobs
        ]

        try:
            similarities = await self._compute_similarities(resume_text, job_texts)
            scored = sorted(
                [(similarities[i], i) for i in range(len(similarities))],
                key=lambda x: x[0],
                reverse=True,
            )
            await self.emit(
                "progress",
                f"Pre-filter complete — top score: {scored[0][0]:.3f} (cache: {_embedding_cache.size} embeddings)",
            )
        except Exception as e:
            await self.emit("failed", f"Pre-filter failed: {str(e)[:80]}")
            return {"matches": [], "total": 0, "error": str(e)}

        total_jobs = len(enriched_jobs)
        llm_count = min(self._top_n, total_jobs) if total_jobs > 50 else total_jobs
        if not llm_ok:
            llm_count = 0

        await self.emit(
            "progress",
            f"LLM-scoring top {llm_count}/{total_jobs} jobs against resume...",
        )

        matches = []
        failures = 0
        for rank, (sim, idx) in enumerate(scored):
            job = enriched_jobs[idx]
            job_title = job.get("title", "Unknown")

            # After repeated failures stop asking, or an outage would use up the run.
            if rank < llm_count and failures < 2:
                result = await self._llm_score_job(resume_profile, job, sim)
                failures = failures + 1 if result is None else 0
                if result is None:
                    result = {
                        "match_score": round(1 + 9 * sim, 1),
                        "matched_skills": [],
                        "missing_skills": [],
                        "improvement_notes": "LLM scoring failed — estimated from embedding similarity.",
                        "llm_scored": False,
                        "embedding_similarity": float(sim),
                    }
                else:
                    result["embedding_similarity"] = float(sim)
                result["job_index"] = idx
                matches.append(result)

                if (rank + 1) % max(1, llm_count // 5) == 0 or rank == llm_count - 1:
                    await self.emit(
                        "progress",
                        f"Scored job {rank + 1}/{llm_count}: {job_title[:50]} → {result.get('match_score', '?')}/10",
                    )
            else:
                matches.append({
                    "match_score": round(1 + 9 * sim, 1),
                    "matched_skills": [],
                    "missing_skills": [],
                    "improvement_notes": "Estimated from embedding similarity only.",
                    "llm_scored": False,
                    "embedding_similarity": float(sim),
                    "job_index": idx,
                })

        matches.sort(key=lambda m: m["job_index"])

        llm_count_actual = sum(1 for m in matches if m.get("llm_scored"))
        logger.info("MatchingAgent: completed — {} matches ({} LLM-scored)", len(matches), llm_count_actual)
        await self.emit(
            "completed",
            f"Scored {total_jobs} jobs ({llm_count_actual} LLM-analyzed, "
            f"{total_jobs - llm_count_actual} embedding-estimated)",
        )

        return {"matches": matches, "total": len(matches), "skipped": False}
