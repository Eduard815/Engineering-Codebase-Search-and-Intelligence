from functools import lru_cache

from qdrant_client import QdrantClient
from redis import Redis

from codesearch.config import get_settings


@lru_cache
def get_qdrant() -> QdrantClient:
    """Client for real work: creating collections and upserting can take a while."""
    settings = get_settings()
    return QdrantClient(url=settings.qdrant_url, timeout=round(settings.qdrant_timeout))


@lru_cache
def get_qdrant_probe() -> QdrantClient:
    """Client for health checks: gives up quickly, so readiness never hangs."""
    settings = get_settings()
    return QdrantClient(url=settings.qdrant_url, timeout=max(1, round(settings.service_timeout)))


@lru_cache
def get_redis() -> Redis:
    settings = get_settings()
    return Redis.from_url(
        settings.redis_url,
        socket_connect_timeout=settings.service_timeout,
        socket_timeout=settings.service_timeout,
    )
