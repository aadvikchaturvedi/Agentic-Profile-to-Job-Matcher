import asyncio
from typing import Optional

from loguru import logger

from new.pipeline import Pipeline
from new.run_queue import get_queue, get_run_gate, RedisPipelineQueue
from new.config import settings


class TaskManager:
    def __init__(self):
        self._tasks: dict[str, asyncio.Task] = {}
        self._pipelines: dict[str, Pipeline] = {}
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
        # Pipelines hold in-process state (WebSocket callbacks), so the worker
        # can only execute runs that were enqueued by this process.
        pipeline = self._pipelines.get(run_id)
        if pipeline is None or pipeline.stop_requested:
            logger.info("TaskManager: skipping queued run {} (stopped or unknown)", run_id)
            self._pipelines.pop(run_id, None)
            return
        logger.info("TaskManager: executing queued run {}", run_id)
        task = asyncio.create_task(pipeline.execute(run_id))
        self._tasks[run_id] = task
        try:
            await task
        except asyncio.CancelledError:
            if not task.cancelled():
                # The worker itself is being cancelled, not this run.
                task.cancel()
                raise
        finally:
            self._tasks.pop(run_id, None)
            self._pipelines.pop(run_id, None)

    def _forget_task(self, run_id: str, task: asyncio.Task):
        if self._tasks.get(run_id) is task:
            self._tasks.pop(run_id, None)

    def start_run(self, run_id: str, pipeline: Pipeline):
        self._pipelines[run_id] = pipeline

        if self._queue and settings.redis_enabled:
            task = asyncio.create_task(self._start_queued(run_id, pipeline))
        else:
            task = asyncio.create_task(self._start_gated(run_id, pipeline))

        self._tasks[run_id] = task
        task.add_done_callback(lambda t: self._forget_task(run_id, t))
        logger.info("TaskManager: scheduled run {} (task {})", run_id, id(task))

    async def _start_queued(self, run_id: str, pipeline: Pipeline):
        if await self._queue.enqueue(run_id):
            # The queue worker picks it up; the pipeline stays registered
            # until _execute_queued_run finishes.
            logger.info("TaskManager: run {} enqueued on Redis", run_id)
            return
        logger.warning(
            "TaskManager: Redis queue unavailable, run {} falls back to the in-memory gate",
            run_id,
        )
        await self._start_gated(run_id, pipeline)

    async def _start_gated(self, run_id: str, pipeline: Pipeline):
        logger.info("TaskManager: acquiring gate for run {}", run_id)
        await self._gate.acquire()
        logger.info("TaskManager: gate acquired for run {}", run_id)
        try:
            await pipeline.execute(run_id)
        finally:
            self._gate.release()
            self._tasks.pop(run_id, None)
            self._pipelines.pop(run_id, None)
            logger.info("TaskManager: gate released and cleaned up for run {}", run_id)

    def pause_run(self, run_id: str) -> bool:
        pipeline = self._pipelines.get(run_id)
        if pipeline:
            pipeline.request_pause()
            return True
        return False

    def resume_run(self, run_id: str) -> bool:
        pipeline = self._pipelines.get(run_id)
        if pipeline:
            pipeline.request_resume()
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
            from new.db import engine
            from sqlmodel import Session
            from new.models import Run
            with Session(engine) as session:
                run_obj = session.get(Run, run_id)
                if run_obj and run_obj.status not in ("completed", "failed"):
                    run_obj.status = "stopped"
                    session.add(run_obj)
                    session.commit()
            return True
        return False

    def is_running(self, run_id: str) -> bool:
        task = self._tasks.get(run_id)
        return task is not None and not task.done()

    async def cleanup(self):
        for run_id, task in list(self._tasks.items()):
            if not task.done():
                task.cancel()
        self._tasks.clear()
        self._pipelines.clear()
        if self._queue:
            await self._queue.stop_worker()
            self._queue = None


task_manager = TaskManager()
