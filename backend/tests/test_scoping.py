import pytest
from sqlalchemy import inspect, text
from sqlmodel import Session, create_engine, select

import new.db
from new.auth import owner_from_client_id
from new.db import engine
from new.models import Job, JobMatch, Resume, Run
from new.pipeline import Pipeline


def make_run(headers, status="completed", **job):
    owner = owner_from_client_id(headers["X-Client-Id"])
    with Session(engine) as s:
        run = Run(owner_id=owner, url="https://example.com/jobs", status=status)
        s.add(run)
        s.commit()
        s.add(Job(run_id=run.id, **{"title": "Engineer", **job}))
        s.commit()
        return run.id


def upload(client, headers, name="cv.txt", body=b"python engineer"):
    return client.post("/api/new/resumes", headers=headers, files={"file": (name, body)})


ROUTES = [
    ("GET", "/api/new/runs"), ("POST", "/api/new/runs"), ("GET", "/api/new/runs/x"),
    ("POST", "/api/new/runs/x/pause"), ("POST", "/api/new/runs/x/resume"),
    ("POST", "/api/new/runs/x/stop"), ("GET", "/api/new/runs/x/export"),
    ("GET", "/api/new/resumes/active"), ("POST", "/api/new/resumes"),
    ("DELETE", "/api/new/resumes/x"), ("DELETE", "/me"),
]


def test_route_list_is_complete(client):
    found = {
        (method.upper(), path.replace("{run_id}", "x").replace("{resume_id}", "x"))
        for path, ops in client.app.openapi()["paths"].items() for method in ops
        if "/health" not in path and path != "/privacy"
    }
    assert found == set(ROUTES)


@pytest.mark.parametrize("method,path", ROUTES)
@pytest.mark.parametrize("value,status", [
    (None, 401), ("", 401), ("nope", 400),
    ("6BA7B810-9DAD-41D1-80B4-00C04FD430C8", 400),  # not canonical lowercase
    ("6ba7b810-9dad-11d1-80b4-00c04fd430c8", 400),  # v1: guessable
])
def test_bad_ids_rejected(client, method, path, value, status):
    headers = {} if value is None else {"X-Client-Id": value}
    kwargs = {}
    if method == "POST" and path.endswith("/runs"):
        kwargs["json"] = {"url": "https://example.com"}
    if method == "POST" and path.endswith("/resumes"):
        kwargs["files"] = {"file": ("cv.txt", b"hi")}
    assert client.request(method, path, headers=headers, **kwargs).status_code == status


def test_runs_are_private(client, alice, bob):
    run_id = make_run(alice)
    assert [r["id"] for r in client.get("/api/new/runs", headers=alice).json()] == [run_id]
    assert client.get("/api/new/runs", headers=bob).json() == []
    for method, suffix in [("GET", ""), ("GET", "/export"), ("GET", "/export?format=csv"),
                           ("POST", "/pause"), ("POST", "/resume"), ("POST", "/stop")]:
        res = client.request(method, f"/api/new/runs/{run_id}{suffix}", headers=bob)
        assert res.status_code == 404
    assert client.get(f"/api/new/runs/{run_id}", headers=alice).status_code == 200


def test_resumes_are_private(client, alice, bob):
    rid = upload(client, alice).json()["id"]
    assert client.get("/api/new/resumes/active", headers=bob).json() is None
    assert client.delete(f"/api/new/resumes/{rid}", headers=bob).status_code == 404
    assert upload(client, bob, body=b"java").status_code == 200
    # Bob's upload must not deactivate Alice's resume.
    assert client.get("/api/new/resumes/active", headers=alice).json()["id"] == rid


def test_delete_removes_derived_matches(client, alice):
    rid = upload(client, alice).json()["id"]
    with Session(engine) as s:
        s.add(JobMatch(job_id="j", resume_id=rid))
        s.commit()
    assert client.delete(f"/api/new/resumes/{rid}", headers=alice).status_code == 200
    with Session(engine) as s:
        assert not s.exec(select(JobMatch).where(JobMatch.resume_id == rid)).all()


async def test_pipeline_never_uses_someone_elses_resume(client, alice, bob, monkeypatch):
    upload(client, alice)
    run_id = make_run(bob, status="pending")

    async def agent(self, agent, context, name):
        assert name != "matching", "Bob has no resume, so nothing may be matched"
        return {"pages": [{"html": "x"}], "jobs": [{"title": "a"}], "enriched_jobs": [{"title": "a"}]}

    monkeypatch.setattr(Pipeline, "_retry_agent", agent)
    await Pipeline().execute(run_id)
    with Session(engine) as s:
        assert s.get(Run, run_id).status == "completed"


def test_raw_id_is_not_stored(client, alice):
    rid = upload(client, alice).json()["id"]
    with Session(engine) as s:
        assert alice["X-Client-Id"] not in s.get(Resume, rid).owner_id


def test_old_database_is_migrated_and_old_rows_match_no_one(tmp_path, monkeypatch):
    old = create_engine(f"sqlite:///{tmp_path}/old.db")
    with old.begin() as c:
        c.execute(text("CREATE TABLE runs (id VARCHAR PRIMARY KEY)"))
        c.execute(text("CREATE TABLE resumes (id VARCHAR PRIMARY KEY)"))
        c.execute(text("INSERT INTO runs VALUES ('legacy')"))
    monkeypatch.setattr(new.db, "engine", old)
    new.db.init_db()
    new.db.init_db()  # idempotent
    with old.begin() as c:
        assert c.execute(text("SELECT owner_id FROM runs")).scalar() == ""
    assert "owner_id" in {c["name"] for c in inspect(old).get_columns("resumes")}


def test_csv_export_neutralises_formulas(client, alice):
    run_id = make_run(alice, title='=HYPERLINK("http://evil")')
    body = client.get(f"/api/new/runs/{run_id}/export?format=csv", headers=alice).text
    assert "'=HYPERLINK" in body
