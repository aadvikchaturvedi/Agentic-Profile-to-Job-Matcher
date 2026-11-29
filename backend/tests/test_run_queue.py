"""Run scheduling: Redis FIFO queue when connected, in-memory gate otherwise."""

import asyncio

import fakeredis
import pytest

from sqlmodel import Session

from new import redis_client, tasks
from new.config import settings
from new.db import engine
from new.models import Run
from new.run_queue import InMemoryRunGate, RedisPipelineQueue
from new.tasks import TaskManager
from test_production import Work, new_run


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
            tm.start_run(run_id, FakePipeline(), "owner")
            await asyncio.sleep(0)  # let the enqueue task run
        await _wait_for(lambda: len(FakePipeline.order) == 3)
    finally:
        await tm.cleanup()
    assert FakePipeline.order == ["r1", "r2", "r3"]
    assert FakePipeline.max_active == 1  # one browser's runs take turns
    assert await fake_redis.llen(settings.redis_queue_key) == 0


async def test_run_stopped_while_queued_is_skipped(redis_on, fake_redis):
    tm = TaskManager()
    try:
        await tm.enable_redis_queue(fake_redis)
        tm.start_run("r1", FakePipeline(delay=0.2), "owner")
        stopped = FakePipeline()
        tm.start_run("r2", stopped, "owner")
        tm.start_run("r3", FakePipeline(), "owner")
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
        tm.start_run(run_id, FakePipeline(), "owner")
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
    tm.start_run("r1", FakePipeline(), "owner")
    await _wait_for(lambda: FakePipeline.order == ["r1"])
    assert any("falls back to the in-memory gate" in m for m in log_messages)


# --- The limits must hold with Redis on, exactly as they do without it.

@pytest.fixture
async def redis_manager(redis_on, fake_redis):
    tm = TaskManager()
    tm._gate = InMemoryRunGate(1)
    await tm.enable_redis_queue(fake_redis)
    yield tm
    await tm.cleanup()
    assert tm._gate._sem._value == 1  # no slot leaked
    assert not tm._owners and not tm._owner_locks and not tm._turns


async def test_paused_redis_run_does_not_block_others(redis_manager):
    a, b = Work(), Work()
    ra, rb = new_run("a"), new_run("b")
    redis_manager.start_run(ra, a, "a")
    await asyncio.wait_for(a.started.wait(), 3)
    redis_manager.start_run(rb, b, "b")
    await asyncio.sleep(0.3)
    assert not b.started.is_set()
    redis_manager.pause_run(ra)
    await asyncio.wait_for(b.started.wait(), 3)


async def test_redis_runs_obey_the_time_limit(redis_manager, monkeypatch):
    monkeypatch.setattr(settings, "max_run_seconds", 0.1)
    run = new_run("a")
    redis_manager.start_run(run, Work(), "a")
    await _wait_for(lambda: not redis_manager._owners)
    with Session(engine) as s:
        assert s.get(Run, run).status == "failed"


async def test_queued_redis_runs_count_towards_the_cap(redis_manager):
    for _ in range(3):
        redis_manager.start_run(new_run("a"), Work(), "a")
    await asyncio.sleep(0.5)
    assert redis_manager.active_count("a") == 3


async def test_delete_stops_running_and_queued_redis_runs(redis_manager):
    work = [Work(), Work()]
    for w in work:
        redis_manager.start_run(new_run("a"), w, "a")
    await asyncio.wait_for(work[0].started.wait(), 3)
    await redis_manager.stop_owner("a")
    assert redis_manager.active_count("a") == 0 and not work[1].started.is_set()


async def test_run_lost_by_redis_still_runs(redis_on, monkeypatch):
    class Loses:
        async def lpush(self, *a):
            return 1

        async def brpop(self, *a, **k):
            await asyncio.sleep(0.01)

    monkeypatch.setattr(tasks, "QUEUE_TIMEOUT_SECONDS", 0.1)
    tm = TaskManager()
    await tm.enable_redis_queue(Loses())
    tm.start_run("r1", FakePipeline(), "owner")
    await _wait_for(lambda: FakePipeline.order == ["r1"])
    await tm.cleanup()


async def test_hung_redis_does_not_hang_the_run(redis_on, monkeypatch):
    class Hangs:
        async def lpush(self, *a):
            await asyncio.sleep(60)

    monkeypatch.setattr(tasks, "QUEUE_TIMEOUT_SECONDS", 0.1)
    tm = TaskManager()
    tm.set_queue(RedisPipelineQueue(Hangs()))
    tm.start_run("r1", FakePipeline(), "owner")
    await _wait_for(lambda: FakePipeline.order == ["r1"])


async def test_redis_password_is_never_logged(redis_on, monkeypatch, log_messages):
    monkeypatch.setattr(settings, "redis_url", "redis://user:hunter2@127.0.0.1:1/0")
    await redis_client.init_redis()
    assert log_messages and not any("hunter2" in m for m in log_messages)
