import json
import csv
import io
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session, col, select, desc

from new.api.ws import manager
from new.auth import Owner
from new.config import settings
from new.data_lifecycle import generation
from new.db import engine
from new.event_bridge import make_ws_callback
from new.limits import rate_limit
from new.models import Run, Job, RunEvent, JobMatch, RunCreate
from new.pipeline import Pipeline
from new.safe_proxy import is_safe_url
from new.tasks import task_manager


def _format_domain(url: str) -> str:
    parsed = urlparse(url)
    if parsed.hostname:
        return parsed.hostname
    return url


router = APIRouter(prefix="/api/new/runs", tags=["new-runs"])


def _owned_run(session: Session, run_id: str, owner: str) -> Run:
    """404 rather than 403, so other people's run IDs can't be probed."""
    run = session.get(Run, run_id)
    if not run or run.owner_id != owner:
        raise HTTPException(status_code=404, detail="Run not found")
    return run


def _csv_safe(value: str) -> str:
    """Scraped text starting with these would run as a spreadsheet formula."""
    return f"'{value}" if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value


@router.post("", response_model=dict, dependencies=[Depends(rate_limit("runs"))])
async def create_run(body: RunCreate, owner: Owner):
    started = generation(owner)
    if not await is_safe_url(body.url):
        raise HTTPException(
            status_code=400, detail="Enter a public http:// or https:// address."
        )

    # No await between these checks and start_run, so they can't be raced.
    if generation(owner) != started:
        raise HTTPException(status_code=409, detail="Your data was deleted. Please try again.")
    if task_manager.active_count(owner) >= settings.max_active_runs_per_owner:
        raise HTTPException(
            status_code=429, detail="You already have several runs in progress. Wait for one to finish.",
            headers={"Retry-After": "60"},
        )
    if task_manager.active_count() >= settings.max_active_runs:
        raise HTTPException(
            status_code=503, detail="The service is busy. Please try again in a few minutes.",
            headers={"Retry-After": "120"},
        )

    with Session(engine) as session:
        filters_str = body.filters if isinstance(body.filters, str) else json.dumps(body.filters)
        run = Run(
            owner_id=owner,
            url=body.url,
            max_pages=body.max_pages,
            filters=filters_str,
            status="pending",
        )
        session.add(run)
        session.commit()
        session.refresh(run)
        run_id = run.id

    pipeline = Pipeline()
    pipeline.on_event(make_ws_callback(run_id))
    task_manager.start_run(run_id, pipeline, owner)

    return {"run_id": run_id, "status": "pending", "url": body.url}


@router.get("", response_model=list[dict])
async def list_runs(owner: Owner):
    with Session(engine) as session:
        runs = session.exec(
            select(Run).where(Run.owner_id == owner).order_by(desc(Run.created_at)).limit(50)
        ).all()

    result = []
    for r in runs:
        domain = _format_domain(r.url)
        latest_event = None
        with Session(engine) as s:
            events = s.exec(
                select(RunEvent)
                .where(RunEvent.run_id == r.id)
                .order_by(desc(RunEvent.timestamp))
                .limit(1)
            ).first()
            if events:
                latest_event = events.message

        result.append({
            "id": r.id,
            "url": r.url,
            "domain": domain,
            "status": r.status,
            "duration_ms": r.duration_ms,
            "job_count": r.job_count,
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "latest_event": latest_event,
        })
    return result


@router.get("/{run_id}", response_model=dict)
async def get_run(run_id: str, owner: Owner, include_match: bool = Query(False)):
    with Session(engine) as session:
        run = _owned_run(session, run_id, owner)

        jobs = session.exec(
            select(Job).where(Job.run_id == run_id)
        ).all()

        events = session.exec(
            select(RunEvent)
            .where(RunEvent.run_id == run_id)
            .order_by(col(RunEvent.timestamp))
        ).all()

        job_matches = {}
        if include_match:
            matches = session.exec(
                select(JobMatch).where(
                    col(JobMatch.job_id).in_([j.id for j in jobs])
                )
            ).all()
            for m in matches:
                job_matches[m.job_id] = {
                    "match_score": m.match_score,
                    "matched_skills": json.loads(m.matched_skills) if m.matched_skills else [],
                    "missing_skills": json.loads(m.missing_skills) if m.missing_skills else [],
                    "improvement_notes": m.improvement_notes,
                    "llm_scored": m.llm_scored,
                }

    domain = _format_domain(run.url)

    return {
        "id": run.id,
        "url": run.url,
        "domain": domain,
        "max_pages": run.max_pages,
        "filters": run.filters,
        "status": run.status,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        "duration_ms": run.duration_ms,
        "job_count": run.job_count,
        "error": run.error,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "jobs": [
            {
                "id": j.id,
                "title": j.title,
                "company": j.company,
                "location_type": j.location_type,
                "location_raw": j.location_raw,
                "salary_min": j.salary_min,
                "salary_max": j.salary_max,
                "currency": j.currency,
                "tech_stack": json.loads(j.tech_stack) if j.tech_stack else [],
                "confidence": j.confidence,
                "source_url": j.source_url,
                "match": job_matches.get(j.id),
            }
            for j in jobs
        ],
        "events": [
            {
                "id": e.id,
                "agent": e.agent,
                "status": e.status,
                "message": e.message,
                "timestamp": e.timestamp.isoformat(),
            }
            for e in events
        ],
    }


@router.post("/{run_id}/pause")
async def pause_run(run_id: str, owner: Owner):
    with Session(engine) as session:
        _owned_run(session, run_id, owner)
    if task_manager.pause_run(run_id):
        return {"status": "paused"}
    raise HTTPException(status_code=404, detail="Run not found or not running")


@router.post("/{run_id}/resume")
async def resume_run(run_id: str, owner: Owner):
    with Session(engine) as session:
        _owned_run(session, run_id, owner)
    if task_manager.resume_run(run_id):
        return {"status": "resumed"}
    raise HTTPException(status_code=404, detail="Run not found or not paused")


@router.post("/{run_id}/stop")
async def stop_run(run_id: str, owner: Owner):
    with Session(engine) as session:
        job_count = _owned_run(session, run_id, owner).job_count
    if task_manager.stop_run(run_id):
        # Cancelling skips the pipeline's own completion message.
        await manager.broadcast_complete(run_id, "stopped", job_count)
        return {"status": "stopped"}
    raise HTTPException(status_code=404, detail="Run not found or not running")


@router.get("/{run_id}/export")
async def export_run(run_id: str, owner: Owner, format: str = Query("json", pattern="^(csv|json)$")):
    with Session(engine) as session:
        run = _owned_run(session, run_id, owner)
        jobs = session.exec(
            select(Job).where(Job.run_id == run_id)
        ).all()

    if format == "json":
        data = [
            {
                "title": j.title,
                "company": j.company,
                "location_type": j.location_type,
                "location_raw": j.location_raw,
                "salary_min": j.salary_min,
                "salary_max": j.salary_max,
                "currency": j.currency,
                "tech_stack": json.loads(j.tech_stack) if j.tech_stack else [],
                "confidence": j.confidence,
                "source_url": j.source_url,
            }
            for j in jobs
        ]
        return data

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "title", "company", "location_type", "location_raw",
        "salary_min", "salary_max", "currency", "tech_stack",
        "confidence", "source_url",
    ])
    for j in jobs:
        writer.writerow([
            _csv_safe(j.title), _csv_safe(j.company), j.location_type,
            _csv_safe(j.location_raw or ""),
            j.salary_min or "", j.salary_max or "", j.currency or "",
            json.dumps(json.loads(j.tech_stack)) if j.tech_stack else "[]",
            j.confidence, _csv_safe(j.source_url),
        ])
    from fastapi.responses import PlainTextResponse
    return PlainTextResponse(
        output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=jobs_{run_id}.csv"},
    )
