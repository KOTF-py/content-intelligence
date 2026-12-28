"""Async Redis client singleton — reuses settings.redis_url."""

import threading

from redis.asyncio import Redis, from_url

from config import settings

_lock = threading.Lock()
_client: Redis | None = None


def get_redis() -> Redis:
    global _client
    if _client is None:
        with _lock:
            if _client is None:
                _client = from_url(settings.redis_url, decode_responses=True)
    return _client


async def close_redis() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None
