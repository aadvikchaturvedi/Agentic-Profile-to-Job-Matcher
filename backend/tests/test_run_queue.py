"""Run scheduling: Redis FIFO queue when connected, in-memory gate otherwise."""

import asyncio

import fakeredis
import pytest

from new.config import settings
from new.run_queue import RedisPipelineQueue
from new.tasks import TaskManager


class FakePipeline:
    """Minimal stand-in for Pipeline: records execution order and overlap."""

    active = 0
    max_active = 0
    order: list[str] = []

    def __init__(self, delay: float = 0.02):
        self.delay = delay
        self.stop_requested = False

    def request_stop(self):
        self.stop_requested = True

    async def execute(self, run_id: str):
        cls = FakePipeline
        cls.active += 1
        cls.max_active = max(cls.max_active, cls.active)
        try:
            await asyncio.sleep(self.delay)
            cls.order.append(run_id)
        finally:
            cls.active -= 1


@pytest.fixture(autouse=True)
def _reset_fake_pipeline():
    FakePipeline.active = 0
    FakePipeline.max_active = 0
    FakePipeline.order = []


@pytest.fixture
def fake_redis():
    return fakeredis.FakeAsyncRedis(decode_responses=True)


async def _wait_for(predicate, timeout: float = 5.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        assert asyncio.get_running_loop().time() < deadline, "timed out"
        await asyncio.sleep(0.01)


async def test_queue_is_fifo(redis_on, fake_redis):
    queue = RedisPipelineQueue(fake_redis)
    for run_id in ("r1", "r2", "r3"):
        assert await queue.enqueue(run_id) is True
    assert await queue.queue_length() == 3
    assert [await queue.dequeue(timeout=1) for _ in range(3)] == ["r1", "r2", "r3"]
    assert await queue.queue_length() == 0


async def test_queue_is_inert_when_redis_disabled(fake_redis):
    queue = RedisPipelineQueue(fake_redis)
    assert await queue.enqueue("r1") is False
    assert await queue.dequeue(timeout=1) is None
    assert await queue.queue_length() == 0


async def test_runs_go_through_redis_queue_in_order(redis_on, fake_redis):
    tm = TaskManager()
    try:
        assert await tm.enable_redis_queue(fake_redis) is True
        for run_id in ("r1", "r2", "r3"):
            tm.start_run(run_id, FakePipeline())
            await asyncio.sleep(0)  # let the enqueue task run
        await _wait_for(lambda: len(FakePipeline.order) == 3)
    finally:
        await tm.cleanup()
    assert FakePipeline.order == ["r1", "r2", "r3"]
    assert FakePipeline.max_active == 1  # the worker runs one pipeline at a time
    assert await fake_redis.llen(settings.redis_queue_key) == 0


async def test_run_stopped_while_queued_is_skipped(redis_on, fake_redis):
    tm = TaskManager()
    try:
        await tm.enable_redis_queue(fake_redis)
        tm.start_run("r1", FakePipeline(delay=0.2))
        stopped = FakePipeline()
        tm.start_run("r2", stopped)
        tm.start_run("r3", FakePipeline())
        await asyncio.sleep(0.05)
        stopped.request_stop()
        await _wait_for(lambda: "r3" in FakePipeline.order)
    finally:
        await tm.cleanup()
    assert FakePipeline.order == ["r1", "r3"]


async def test_no_redis_uses_in_memory_gate(log_messages):
    tm = TaskManager()
    assert await tm.enable_redis_queue(None) is False
    assert any("in-memory gate" in m for m in log_messages)
    for run_id in ("r1", "r2", "r3"):
        tm.start_run(run_id, FakePipeline())
    await _wait_for(lambda: len(FakePipeline.order) == 3)
    assert FakePipeline.max_active == 1
    assert sorted(FakePipeline.order) == ["r1", "r2", "r3"]
    await _wait_for(lambda: not tm.is_running("r3"))


class _DeadRedis:
    async def lpush(self, *args):
        raise ConnectionError("connection lost")

    async def brpop(self, *args, **kwargs):
        raise ConnectionError("connection lost")


async def test_enqueue_failure_falls_back_to_gate(redis_on, log_messages):
    tm = TaskManager()
    tm.set_queue(RedisPipelineQueue(_DeadRedis()))
    tm.start_run("r1", FakePipeline())
    await _wait_for(lambda: FakePipeline.order == ["r1"])
    assert any("falls back to the in-memory gate" in m for m in log_messages)
