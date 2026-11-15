import pytest
from loguru import logger

from new.config import settings


@pytest.fixture
def redis_on(monkeypatch):
    """Turn the Redis code paths on for one test."""
    monkeypatch.setattr(settings, "redis_enabled", True)


@pytest.fixture
def log_messages():
    """Collect loguru messages emitted during a test."""
    messages: list[str] = []
    sink_id = logger.add(lambda m: messages.append(m.record["message"]), level="DEBUG")
    yield messages
    logger.remove(sink_id)
