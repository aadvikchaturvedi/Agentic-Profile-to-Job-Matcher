import functools
import http.server
import os
import threading

import pytest

from new import safe_proxy
from new.agents.parser import ParserAgent
from new.agents.scraper import ScraperAgent
from new.page_jobs import clean_page_jobs

PAGE = """<!doctype html><nav><a href="/jobs/login">Jobs login</a><a href="?page=10">10</a><a href="?page=2">2</a></nav>
<ul>%s</ul>""" % "".join(
    f'<li><h2><a href="/j/{i}">{t}</a></h2><span class="location">Remote</span><p>Python and SQL wanted here</p></li>'
    for i, t in enumerate(["Data Analyst", "Backend Developer"]))
LATE = "<body><script>setTimeout(() => document.body.innerHTML = %r, 2500)</script>" % PAGE.split("</nav>")[1]
HOSTILE = PAGE + "<script>Array.prototype.map = () => { throw 1 }; JSON.parse = () => { throw 1 }</script>"


@pytest.fixture
async def scrape(monkeypatch):
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write({"/late": LATE, "/hostile": HOSTILE}.get(self.path, PAGE).encode())

        def log_message(self, *a):
            pass

    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    async def fake(host, port):
        return ["127.0.0.1"] if host == "jobs.example" else []

    monkeypatch.setattr(safe_proxy, "resolve_public", fake)
    agent = ScraperAgent()

    async def go(path, pages=1):
        return await agent.run({"url": f"http://jobs.example:{s.server_address[1]}{path}", "max_pages": pages})

    yield go
    await agent.cleanup()
    s.shutdown()


@pytest.mark.parametrize("path", ["/", "/late"])
async def test_jobs_are_read_without_an_llm(scrape, path):
    out = await ParserAgent().run(await scrape(path))
    assert {j["title"] for j in out["jobs"]} == {"Data Analyst", "Backend Developer"}
    assert out["jobs"][0]["location_raw"] == "Remote" and "/j/" in out["jobs"][0]["link"]


async def test_a_page_that_breaks_the_reader_does_not_break_the_run(scrape):
    out = await scrape("/hostile")
    assert len(out["pages"]) == 1


async def test_only_result_pages_are_followed_in_order(scrape):
    out = await scrape("/", pages=3)
    assert [p["url"].split("/")[-1] for p in out["pages"]] == ["", "?page=2", "?page=10"]


async def test_repeated_jobs_are_listed_once(scrape):
    out = await ParserAgent().run(await scrape("/", pages=3))
    assert len(out["jobs"]) == 2


@pytest.mark.parametrize("bad", [None, [], {}, {"jobs": "x"}, {"jobs": [None, 1, {}, {"title": 5}, {"title": " "}]}])
def test_bad_results_are_dropped(bad):
    assert clean_page_jobs(bad) == []


def test_results_are_bounded():
    out = clean_page_jobs({"jobs": [{"title": "a" * 999, "url": "javascript:alert(1)", "x": 1}] * 500})
    assert len(out) == 100 and len(out[0]["title"]) == 200 and out[0]["link"] == "" and "x" not in out[0]


async def test_blocked_sites_are_explained():
    seen = []

    async def collect(agent, status, message):
        seen.append(message)

    await ParserAgent(on_event=collect).run({"pages": [{"html": "<p>x</p>", "title": "Just a moment...", "url": "u"}]})
    assert "blocks automated visits" in seen[-1]
