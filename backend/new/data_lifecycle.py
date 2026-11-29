"""Deleting user data: on request, and once it is too old."""
import asyncio
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from loguru import logger
from sqlmodel import Session, col, delete, select, update

from new import limits
from new.config import settings
from new.db import engine
from new.models import Job, JobMatch, Resume, Run, RunEvent

ACTIVE_STATUSES = ("pending", "running", "paused")

# Bumped on deletion, so work that was already in flight can't save afterwards.
_generation: dict[str, int] = defaultdict(int)


def generation(owner: str) -> int:
    return _generation.get(owner, 0)


def bump_generation(owner: str) -> None:
    _generation[owner] += 1


def _delete(session: Session, run_ids: list[str], resume_ids: list[str]) -> None:
    for start in range(0, len(run_ids), 500):
        ids = run_ids[start:start + 500]
        jobs = select(Job.id).where(col(Job.run_id).in_(ids))
        session.exec(delete(JobMatch).where(col(JobMatch.job_id).in_(jobs)))
        session.exec(delete(Job).where(col(Job.run_id).in_(ids)))
        session.exec(delete(RunEvent).where(col(RunEvent.run_id).in_(ids)))
        session.exec(delete(Run).where(col(Run.id).in_(ids)))
    for start in range(0, len(resume_ids), 500):
        ids = resume_ids[start:start + 500]
        session.exec(delete(JobMatch).where(col(JobMatch.resume_id).in_(ids)))
        session.exec(delete(Resume).where(col(Resume.id).in_(ids)))


def delete_owner_rows(owner: str) -> None:
    with Session(engine) as session:
        runs = session.exec(select(Run.id).where(Run.owner_id == owner)).all()
        resumes = session.exec(select(Resume.id).where(Resume.owner_id == owner)).all()
        _delete(session, list(runs), list(resumes))
        session.commit()


def purge_expired() -> None:
    """Rows from before per-browser IDs (owner '') are left alone: they exist
    only in local development databases and nothing can read them."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.retention_days)
    with Session(engine) as session:
        runs = session.exec(
            select(Run.id).where(
                Run.owner_id != "", Run.created_at < cutoff,
                col(Run.status).not_in(ACTIVE_STATUSES),
            )
        ).all()
        resumes = session.exec(
            select(Resume.id).where(Resume.owner_id != "", Resume.uploaded_at < cutoff)
        ).all()
        _delete(session, list(runs), list(resumes))
        session.commit()
    if runs or resumes:
        logger.info("Purged {} runs and {} resumes past retention", len(runs), len(resumes))


def fail_interrupted_runs() -> None:
    """Runs live in this process, so any still active at startup were cut off."""
    with Session(engine) as session:
        session.exec(
            update(Run)
            .where(col(Run.owner_id) != "", col(Run.status).in_(ACTIVE_STATUSES))
            .values(status="failed", error="Interrupted by a server restart")
        )
        session.commit()


async def purge_forever() -> None:
    while True:
        try:
            purge_expired()
            limits.forget_old()
        except Exception as e:
            logger.error("Purge failed: {}", type(e).__name__)
        await asyncio.sleep(6 * 3600)
