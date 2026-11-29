"""Full pipeline over a local fixture page: scrape, parse, enrich, match, persist."""
import asyncio
import functools
import http.server
import os
import threading

from sqlmodel import Session, select

from new import safe_proxy
from new.db import engine
from new.models import Job, JobMatch, Resume, Run, RunEvent
from new.pipeline import Pipeline


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


async def test_pipeline(monkeypatch):
    handler = functools.partial(Quiet, directory=os.path.dirname(__file__))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    # The scraper refuses loopback, so present the fixture server as a public host.
    async def fake(host, port):
        return ["127.0.0.1"] if host == "jobs.example" else []

    monkeypatch.setattr(safe_proxy, "resolve_public", fake)
    with Session(engine) as session:
        run = Run(
            owner_id="e2e", max_pages=1,
            url=f"http://jobs.example:{server.server_address[1]}/sample_jobs.html",
        )
        session.add(run)
        session.add(Resume(owner_id="e2e", is_active=True, parsed_skills='["python"]'))
        session.commit()
        run_id = run.id

    events = []

    async def collect(agent, status, message):
        events.append((agent, status))

    pipeline = Pipeline()
    pipeline.on_event(collect)
    try:
        await pipeline.execute(run_id)
    finally:
        server.shutdown()

    with Session(engine) as session:
        assert session.get(Run, run_id).status == "completed"
        jobs = session.exec(select(Job).where(Job.run_id == run_id)).all()
        assert jobs
        ids = {j.id for j in jobs}
        assert {m.job_id for m in session.exec(select(JobMatch))} >= ids
        assert session.exec(select(RunEvent).where(RunEvent.run_id == run_id)).all()
    for agent in ("scraper", "parser", "enrichment", "matching", "pipeline"):
        assert (agent, "completed") in events


async def test_resume_wakes_a_paused_run():
    pipeline = Pipeline()
    callback = await pipeline._make_event_callback("none")
    pipeline.request_pause()
    task = asyncio.create_task(callback("scraper", "progress", "x"))
    await asyncio.sleep(0.01)
    assert not task.done()
    pipeline.request_resume()
    await asyncio.wait_for(task, 1)
