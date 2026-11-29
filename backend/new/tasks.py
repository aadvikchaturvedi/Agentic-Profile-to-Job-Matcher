import asyncio
from typing import Optional

from loguru import logger
from sqlmodel import Session

from new.pipeline import Pipeline
from new.run_queue import get_run_gate, RedisPipelineQueue, RunSlot
from new.config import settings
from new.db import engine
from new.models import Run


class TaskManager:
    def __init__(self):
        self._tasks: dict[str, asyncio.Task] = {}
        self._pipelines: dict[str, Pipeline] = {}
        self._owners: dict[str, str] = {}
        self._owner_locks: dict[str, asyncio.Lock] = {}
        self._queue: Optional[RedisPipelineQueue] = None
        self._gate = get_run_gate()

    def set_queue(self, queue: RedisPipelineQueue):
        self._queue = queue
        queue.set_handler(self._execute_queued_run)

    async def _execute_queued_run(self, run_id: str):
        pipeline = self._pipelines.get(run_id)
        if pipeline:
            logger.info("TaskManager: executing queued run {}", run_id)
            await pipeline.execute(run_id)

    def start_run(self, run_id: str, pipeline: Pipeline, owner: str):
        self._owners[run_id] = owner
        self._pipelines[run_id] = pipeline

        if self._queue and settings.redis_enabled:
            task = asyncio.create_task(self._start_queued(self._queue, run_id, pipeline))
        else:
            task = asyncio.create_task(self._start_gated(run_id, pipeline, owner))

        self._tasks[run_id] = task
        task.add_done_callback(lambda t: self._forget(run_id, owner))
        logger.info("TaskManager: scheduled run {}", run_id)

    async def _start_queued(
        self, queue: RedisPipelineQueue, run_id: str, pipeline: Pipeline
    ):
        try:
            queued = await queue.enqueue(run_id)
            if not queued:
                logger.info("TaskManager: running {} directly (queue unavailable)", run_id)
                await pipeline.execute(run_id)
        finally:
            self._tasks.pop(run_id, None)
            self._pipelines.pop(run_id, None)

    async def _start_gated(self, run_id: str, pipeline: Pipeline, owner: str):
        # Each browser's runs take turns, so one browser holds at most one slot.
        # Only then do they compete for a slot, which a paused run gives up.
        lock = self._owner_locks.setdefault(owner, asyncio.Lock())
        slot = pipeline.slot = RunSlot(self._gate)
        try:
            async with lock:
                await slot.acquire()
                await asyncio.wait_for(pipeline.execute(run_id), settings.max_run_seconds)
        except asyncio.TimeoutError:
            logger.warning("TaskManager: run {} hit the time limit", run_id)
            await pipeline.fail_timed_out(run_id)
        finally:
            slot.release()

    def _forget(self, run_id: str, owner: str) -> None:
        self._tasks.pop(run_id, None)
        self._pipelines.pop(run_id, None)
        self._owners.pop(run_id, None)
        if owner not in self._owners.values():
            self._owner_locks.pop(owner, None)

    def active_count(self, owner: Optional[str] = None) -> int:
        return sum(1 for o in self._owners.values() if owner is None or o == owner)

    async def stop_owner(self, owner: str) -> None:
        ids = [r for r, o in self._owners.items() if o == owner]
        tasks = [self._tasks[r] for r in ids if r in self._tasks]
        for run_id in ids:
            self.stop_run(run_id)
        await asyncio.gather(*tasks, return_exceptions=True)

    @staticmethod
    def _set_status(run_id: str, status: str) -> None:
        with Session(engine) as session:
            run = session.get(Run, run_id)
            if run and run.status in ("pending", "running", "paused"):
                run.status = status
                session.add(run)
                session.commit()

    def pause_run(self, run_id: str) -> bool:
        pipeline = self._pipelines.get(run_id)
        if pipeline:
            pipeline.request_pause()
            self._set_status(run_id, "paused")
            return True
        return False

    def resume_run(self, run_id: str) -> bool:
        pipeline = self._pipelines.get(run_id)
        if pipeline:
            pipeline.request_resume()
            self._set_status(run_id, "running")
            return True
        return False

    def stop_run(self, run_id: str) -> bool:
        pipeline = self._pipelines.get(run_id)
        task = self._tasks.get(run_id)
        if pipeline:
            pipeline.request_stop()
        if task and not task.done():
            task.cancel()
        if pipeline or task:
            # Update DB status
            self._set_status(run_id, "stopped")
            return True
        return False

    def is_running(self, run_id: str) -> bool:
        task = self._tasks.get(run_id)
        return task is not None and not task.done()

    async def cleanup(self):
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        # Let each run close its browser.
        await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()
        self._pipelines.clear()
        if self._queue:
            await self._queue.stop_worker()


task_manager = TaskManager()
