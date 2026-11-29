"""Optional shared Redis connection.

Redis is used only when ``JOBEXTRACT_REDIS_ENABLED=true`` and the server at
``JOBEXTRACT_REDIS_URL`` answers a PING at startup. Otherwise ``get_redis()``
returns ``None`` and callers use their in-memory implementations.
"""

from typing import Optional

from loguru import logger

from new.config import settings

_client = None


def get_redis():
    """The connected client, or ``None`` when Redis is not in use."""
    return _client


async def init_redis(client=None):
    """Connect to Redis if enabled and reachable; return the client or ``None``.

    ``client`` lets tests inject a ready-made (fake) client.
    """
    global _client
    _client = None
    if not settings.redis_enabled:
        logger.info(
            "Redis disabled (JOBEXTRACT_REDIS_ENABLED=false): using in-memory "
            "token bucket and run gate"
        )
        return None
    try:
        if client is None:
            import redis.asyncio as aioredis

            client = aioredis.from_url(
                settings.redis_url,
                decode_responses=True,
                socket_connect_timeout=2,
            )
        await client.ping()
    except Exception as e:
        logger.warning(
            # Never log the URL or the error text: both can contain the password.
            "Redis enabled but unreachable ({}): falling back to "
            "in-memory token bucket and run gate",
            type(e).__name__,
        )
        return None
    _client = client
    logger.info("Redis connected: scraper rate limiter and run queue use Redis")
    return _client


async def close_redis():
    global _client
    client, _client = _client, None
    if client is not None:
        try:
            await client.aclose()
        except Exception:
            pass
