from sqlmodel import Session

from new.api.ws import TERMINAL_STATUSES, manager
from new.db import engine
from new.models import Run


def make_ws_callback(run_id: str):
    async def callback(agent: str, status: str, message: str):
        await manager.broadcast(run_id, agent, status, message)
        if agent == "pipeline" and status in TERMINAL_STATUSES:
            with Session(engine) as session:
                run_obj = session.get(Run, run_id)
                job_count = run_obj.job_count if run_obj else 0
            await manager.broadcast_complete(run_id, status, job_count)

    return callback
