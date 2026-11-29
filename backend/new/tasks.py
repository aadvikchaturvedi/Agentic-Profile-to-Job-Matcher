import asyncio
from typing import Optional

from loguru import logger
from sqlmodel import Session

from new.pipeline import Pipeline
from new.run_queue import get_run_gate, RedisPipelineQueue, RunSlot
from new.config import settings
from new.db import engine
from new.models import Run


QUEUE_TIMEOUT_SECONDS = 30


class TaskManager:
    def __init__(self):
        self._tasks: dict[str, asyncio.Task] = {}
        self._pipelines: dict[str, Pipeline] = {}
        self._owners: dict[str, str] = {}
        self._owner_locks: dict[str, asyncio.Lock] = {}
        self._turns: dict[str, asyncio.Event] = {}
        self._queue: Optional[RedisPipelineQueue] = None
        self._gate = get_run_gate()

    def set_queue(self, queue: RedisPipelineQueue):
        self._queue = queue
        queue.set_handler(self._execute_queued_run)

    async def enable_redis_queue(self, redis_client) -> bool:
        """Route runs through the Redis queue if a client is connected.

        Returns False (and leaves the in-memory gate in charge) otherwise.
        """
        if redis_client is None or not settings.redis_enabled:
            logger.info("TaskManager: Redis not in use, runs go through the in-memory gate")
            return False
        queue = RedisPipelineQueue(redis_client)
        self.set_queue(queue)
        await queue.start_worker()
        logger.info("TaskManager: runs go through Redis queue '{}'", settings.redis_queue_key)
        return True

    async def _execute_queued_run(self, run_id: str):
        # Returns at once, so a long or paused run never holds up the worker.
        # Runs queued by another process, or already stopped, aren't here.
        turn = self._turns.get(run_id)
        if turn:
            turn.set()
        else:
            logger.info("TaskManager: skipping queued run {} (stopped or unknown)", run_id)

    def start_run(self, run_id: str, pipeline: Pipeline, owner: str):
        self._owners[run_id] = owner
        self._pipelines[run_id] = pipeline

        if self._queue and settings.redis_enabled:
            task = asyncio.create_task(self._start_queued(self._queue, run_id, pipeline, owner))
        else:
            task = asyncio.create_task(self._start_gated(run_id, pipeline, owner))

        self._tasks[run_id] = task
        task.add_done_callback(lambda t: self._forget(run_id, owner))
        logger.info("TaskManager: scheduled run {}", run_id)

    async def _start_queued(
        self, queue: RedisPipelineQueue, run_id: str, pipeline: Pipeline, owner: str
    ):
        """Redis decides the order; the run itself always goes through
        _start_gated, so every limit applies with or without Redis."""
        turn = self._turns[run_id] = asyncio.Event()
        try:
            if not await asyncio.wait_for(queue.enqueue(run_id), QUEUE_TIMEOUT_SECONDS):
                raise ConnectionError
            # Another process may take the ID, or Redis may lose it.
            await asyncio.wait_for(turn.wait(), QUEUE_TIMEOUT_SECONDS)
        except (asyncio.TimeoutError, ConnectionError):
            logger.warning(
                "TaskManager: Redis queue unavailable, run {} falls back to the in-memory gate",
                run_id,
            )
        finally:
            self._turns.pop(run_id, None)
        await self._start_gated(run_id, pipeline, owner)

    async def _start_gated(self, run_id: str, pipeline: Pipeline, owner: str):
        # Each browser's runs take turns, so one browser holds at most one slot.
        # Only then do they compete for a slot, which a paused run gives up.
        lock = self._owner_locks.setdefault(owner, asyncio.Lock())
        slot = pipeline.slot = RunSlot(self._gate)
        try:
            async with lock:
                await slot.acquire()
                if pipeline.stop_requested:
                    return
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
        if self._queue:
            await self._queue.stop_worker()
            self._queue = None
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        # Let each run close its browser.
        await asyncio.gather(*tasks, return_exceptions=True)
        self._tasks.clear()
        self._pipelines.clear()


task_manager = TaskManager()
