import asyncio
import json
import time
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlmodel import Session, select

import new.api.resumes as resumes_api
import new.api.runs as runs_api
from new import data_lifecycle, limits
from new.agents.matching import MatchingAgent
from new.agents.parser import ParserAgent
from new.auth import owner_from_client_id
from new.config import settings
from new.db import engine
from new.llm_client import LLMClient
from new.models import Job, JobMatch, Resume, Run, RunEvent
from new.pipeline import Pipeline
from new.run_queue import InMemoryRunGate
from new.tasks import TaskManager
from new.text_match import has_word
from test_scoping import make_run, upload


def owner(headers):
    return owner_from_client_id(headers["X-Client-Id"])


def new_run(owner_id="o"):
    with Session(engine) as s:
        run = Run(owner_id=owner_id, url="https://example.com")
        s.add(run)
        s.commit()
        return run.id


# --- scheduling

@pytest.fixture
def manager():
    m = TaskManager()
    m._gate = InMemoryRunGate(1)
    return m


class Work(Pipeline):
    """Runs the real pause path, then waits to be told to finish."""

    def __init__(self):
        super().__init__()
        self.started = asyncio.Event()
        self.finish = asyncio.Event()
        self.events = 0

    async def execute(self, run_id):
        cb = await self._make_event_callback(run_id)
        self.started.set()
        while not self.finish.is_set():
            await cb("scraper", "progress", "x")
            self.events += 1
            await asyncio.sleep(0.005)


async def soon(event):
    await asyncio.wait_for(event.wait(), 2)


async def test_paused_run_does_not_block_others(manager):
    a, b = Work(), Work()
    ra, rb = new_run("a"), new_run("b")
    manager.start_run(ra, a, "a")
    await soon(a.started)
    manager.start_run(rb, b, "b")
    await asyncio.sleep(0.05)
    assert not b.started.is_set()  # only one slot
    manager.pause_run(ra)
    await soon(b.started)
    manager.resume_run(ra)
    await asyncio.sleep(0.05)
    assert not a.slot._held and b.slot._held  # a waits its turn again
    assert manager._gate.locked
    before = a.events
    await asyncio.sleep(0.05)
    assert a.events == before
    b.finish.set()
    a.finish.set()
    await asyncio.wait_for(asyncio.gather(*manager._tasks.values()), 2)
    assert manager._gate._sem._value == 1  # slots balance


@pytest.mark.parametrize("when", ["running", "paused", "queued"])
async def test_stopping_never_leaks_a_slot(manager, when):
    a, b = Work(), Work()
    ra, rb = new_run("a"), new_run("b")
    manager.start_run(ra, a, "a")
    await soon(a.started)
    manager.start_run(rb, b, "b")
    if when == "paused":
        manager.pause_run(ra)
        await soon(b.started)
    await asyncio.sleep(0.02)
    for r in ([rb, ra] if when == "queued" else [ra, rb]):
        tasks = list(manager._tasks.values())
        manager.stop_run(r)
        await asyncio.sleep(0.02)
    await asyncio.gather(*tasks, return_exceptions=True)
    assert manager._gate._sem._value == 1
    assert not manager._tasks and not manager._owners and not manager._owner_locks


async def test_one_browser_cannot_take_every_slot(manager):
    manager._gate = InMemoryRunGate(2)
    a1, a2, b = Work(), Work(), Work()
    for w, o in ((a1, "a"), (a2, "a"), (b, "b")):
        manager.start_run(new_run(o), w, o)
    await soon(a1.started)
    await soon(b.started)
    await asyncio.sleep(0.02)
    assert not a2.started.is_set()
    a1.finish.set()
    await soon(a2.started)
    await manager.cleanup()


async def test_run_time_limit_covers_pauses(manager, monkeypatch):
    monkeypatch.setattr(settings, "max_run_seconds", 0.1)
    w, r = Work(), new_run()
    manager.start_run(r, w, "o")
    await soon(w.started)
    manager.pause_run(r)
    await asyncio.wait_for(asyncio.gather(*manager._tasks.values()), 2)
    with Session(engine) as s:
        run = s.get(Run, r)
        assert run.status == "failed" and "too long" in run.error
    assert manager._gate._sem._value == 1


# --- limits

URL = {"url": "https://example.com/jobs"}


@pytest.fixture
def no_work(monkeypatch):
    async def safe(_):
        return True

    monkeypatch.setattr(runs_api, "is_safe_url", safe)
    monkeypatch.setattr(runs_api.task_manager, "start_run", lambda *a: None)


def post_run(client, headers):
    return client.post("/api/new/runs", headers=headers, json=URL)


def test_run_rate_limit_is_per_id(client, alice, bob, no_work):
    for _ in range(settings.runs_per_hour):
        assert post_run(client, alice).status_code == 200
    res = post_run(client, alice)
    assert res.status_code == 429 and int(res.headers["retry-after"]) > 0
    assert post_run(client, bob).status_code == 200


def test_upload_rate_limit(client, alice):
    for _ in range(settings.uploads_per_hour):
        assert upload(client, alice).status_code == 200
    assert upload(client, alice).status_code == 429


def test_fresh_ids_from_one_address_are_limited(client, no_work):
    codes = [post_run(client, {"X-Client-Id": str(uuid.uuid4())}).status_code
             for _ in range(settings.runs_per_hour * settings.ip_multiplier + 1)]
    assert codes[-1] == 429 and set(codes[:-1]) == {200}


def test_window_expires(client, alice, no_work, monkeypatch):
    for _ in range(settings.runs_per_hour):
        post_run(client, alice)
    real = time.monotonic
    monkeypatch.setattr(limits.time, "monotonic", lambda: real() + limits.WINDOW_SECONDS + 1)
    assert post_run(client, alice).status_code == 200


@pytest.mark.parametrize("on_fly,header,expected", [
    (False, "9.9.9.9", "1.2.3.4"),  # forged header ignored off Fly
    (True, "9.9.9.9", "9.9.9.9"),
    (True, "2001:db8::1", "2001:db8::/64"),
])
def test_client_ip(monkeypatch, on_fly, header, expected):
    from starlette.requests import Request
    monkeypatch.setenv("FLY_APP_NAME", "x") if on_fly else monkeypatch.delenv("FLY_APP_NAME", False)
    scope = {"type": "http", "client": ("1.2.3.4", 1), "headers": [(b"fly-client-ip", header.encode())]}
    assert limits.client_ip(Request(scope)) == expected


@pytest.mark.parametrize("setting,code", [("max_active_runs_per_owner", 429), ("max_active_runs", 503)])
def test_active_run_caps(client, alice, no_work, monkeypatch, setting, code):
    monkeypatch.setattr(settings, setting, 1)
    monkeypatch.setattr(runs_api.task_manager, "_owners", {"r": owner(alice)})
    assert post_run(client, alice).status_code == code


# --- deletion and retention

def rows(headers):
    with Session(engine) as s:
        runs = s.exec(select(Run.id).where(Run.owner_id == owner(headers))).all()
        return len(runs) + len(s.exec(select(Resume).where(Resume.owner_id == owner(headers))).all())


def test_delete_me_removes_everything_of_mine_only(client, alice, bob):
    ids = {}
    for who, h in (("a", alice), ("b", bob)):
        rid, run = upload(client, h).json()["id"], make_run(h)
        with Session(engine) as s:
            job = s.exec(select(Job.id).where(Job.run_id == run)).one()
            s.add(JobMatch(job_id=job, resume_id=rid))
            s.add(RunEvent(run_id=run))
            s.commit()
        ids[who] = (run, job)
    assert client.delete("/me", headers=alice).json() == {"status": "deleted"}

    def left(run, job):
        with Session(engine) as s:
            return [len(s.exec(q).all()) for q in (
                select(Run).where(Run.id == run), select(Job).where(Job.id == job),
                select(RunEvent).where(RunEvent.run_id == run),
                select(JobMatch).where(JobMatch.job_id == job))]

    assert left(*ids["a"]) == [0, 0, 0, 0] and rows(alice) == 0
    assert left(*ids["b"]) == [1, 1, 1, 1] and rows(bob) == 2


def test_delete_me_stops_active_runs(client, alice, monkeypatch):
    started = []

    async def execute(self, run_id):
        started.append(run_id)
        await asyncio.sleep(60)

    async def safe(_):
        return True

    monkeypatch.setattr(Pipeline, "execute", execute)
    monkeypatch.setattr(runs_api, "is_safe_url", safe)
    post_run(client, alice)
    client.portal.call(asyncio.sleep, 0.05)
    assert started
    assert client.delete("/me", headers=alice).status_code == 200
    assert runs_api.task_manager.active_count(owner(alice)) == 0 and rows(alice) == 0


def test_upload_in_flight_is_not_saved_after_delete(client, alice, monkeypatch):
    async def parse(_):
        data_lifecycle.bump_generation(owner(alice))  # DELETE /me lands mid-upload
        return {}

    monkeypatch.setattr(resumes_api, "_parse_resume_text", parse)
    assert upload(client, alice).status_code == 409 and rows(alice) == 0


def test_run_in_flight_is_not_started_after_delete(client, alice, no_work, monkeypatch):
    async def safe(_):
        data_lifecycle.bump_generation(owner(alice))
        return True

    monkeypatch.setattr(runs_api, "is_safe_url", safe)
    assert post_run(client, alice).status_code == 409 and rows(alice) == 0


def test_deleted_text_is_overwritten_in_the_file(client, alice):
    marker = uuid.uuid4().hex
    upload(client, alice, body=f"resume {marker}".encode())
    path = engine.url.database
    assert marker.encode() in open(path, "rb").read()
    client.delete("/me", headers=alice)
    assert marker.encode() not in open(path, "rb").read()


def test_retention(client, alice):
    old = datetime.now(timezone.utc) - timedelta(days=settings.retention_days, minutes=1)
    with Session(engine) as s:
        made = [Run(owner_id=owner(alice), url="u", status="completed", created_at=old),
                Run(owner_id=owner(alice), url="u", status="completed"),
                Run(owner_id=owner(alice), url="u", status="running", created_at=old),
                Run(owner_id="", url="legacy", status="completed", created_at=old)]
        s.add_all(made)
        s.commit()
        ids = [r.id for r in made]
    data_lifecycle.purge_expired()
    with Session(engine) as s:
        assert [s.get(Run, i) is not None for i in ids] == [False, True, True, True]


def test_interrupted_runs_are_failed_at_startup(alice):
    run = make_run(alice, status="running")
    data_lifecycle.fail_interrupted_runs()
    with Session(engine) as s:
        assert s.get(Run, run).status == "failed"


# --- public pages

def test_health_is_public_and_bare(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_health_reports_a_dead_database(client, monkeypatch):
    import new.api.health as h

    def broken(_):
        raise RuntimeError

    monkeypatch.setattr(h, "Session", broken)
    assert client.get("/health").status_code == 503


def test_privacy_page(client):
    res = client.get("/privacy")
    assert res.headers["content-type"].startswith("text/html")
    for text in ("Groq", "30 days", "5 days", "Delete my data", "hash", "Fly.io"):
        assert text in res.text
    assert "<script" not in res.text


def test_production_origins(monkeypatch):
    monkeypatch.setattr(settings, "frontend_url", "")
    monkeypatch.setattr(settings, "extension_origin", "chrome-extension://abc")
    assert settings.allowed_origins == ["chrome-extension://abc"]


# --- LLM

@pytest.mark.parametrize("base", ["http://x/openai", "http://x/openai/v1", "http://x/openai/v1/"])
def test_base_url_version_is_not_doubled(base):
    assert LLMClient(base, "m").base_url == "http://x/openai"


async def test_llm_call_has_a_total_timeout(monkeypatch):
    async def slow(*a, **k):
        await asyncio.sleep(30)

    monkeypatch.setattr(httpx.AsyncClient, "post", slow)
    monkeypatch.setattr(settings, "llm_timeout_seconds", 0.05)
    start = time.monotonic()
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(LLMClient("http://x", "m").complete("hi"), 2)
    assert time.monotonic() - start < 1  # its own limit fired, not this test's


class FakeLLM(LLMClient):
    def __init__(self, reply):
        super().__init__("http://x", "m")
        self.reply, self.prompts = reply, []

    async def complete(self, prompt, expect_json=False):
        self.prompts.append(prompt)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply

    async def health_check(self):
        return True


async def test_llm_fallback_sees_page_text_and_returns_every_job():
    llm = FakeLLM(json.dumps({"jobs": [
        {"title": "Chef", "company": "A"}, {"title": "Pilot", "company": None},
        {"title": None}, "junk"]}))
    html = "<head><title>HEADTEXT</title><style>" + "x" * 9000 + "</style></head><body><p>Chef at A</p></body>"
    out = await ParserAgent(llm).run({"pages": [{"html": html, "url": "u", "page_num": 1}]})
    assert "Chef at A" in llm.prompts[0] and "xxxx" not in llm.prompts[0]
    assert "HEADTEXT" not in llm.prompts[0]
    assert [j["title"] for j in out["jobs"]] == ["Chef", "Pilot"]


async def test_matching_stops_asking_a_dead_llm():
    llm = FakeLLM(RuntimeError("down"))
    out = await MatchingAgent(llm).run({
        "resume": {"parsed_skills": ["python"]}, "enriched_jobs": [{"title": f"j{i}"} for i in range(20)]})
    assert len(out["matches"]) == 20 and len(llm.prompts) == 4


@pytest.mark.parametrize("word,text,found", [
    ("go", "django", False), ("go", "go, rust", True), ("java", "javascript", False),
    ("c++", "c++ and c#", True), ("asp.net", "asp.net core", True), ("rest", "interest", False),
])
def test_whole_word_skills(word, text, found):
    assert has_word(word, text) is found
