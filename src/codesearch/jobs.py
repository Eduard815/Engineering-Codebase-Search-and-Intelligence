"""What the API needs from the background machinery, behind two small interfaces."""

from typing import Protocol

from redis import Redis

# Deliveries are remembered for a day; GitHub retries within hours, not days.
_DELIVERY_SECONDS = 86400


class JobQueue(Protocol):
    def enqueue_sync(self, repo_id: int, ref: str | None = None, *, full: bool = False) -> str:
        """Ask a worker to bring the repository's index up to date. Returns the job's id."""
        ...


class Deliveries(Protocol):
    def first_time(self, delivery_id: str) -> bool:
        """True the first time an id is seen, False on every repeat."""
        ...


class CeleryJobQueue:
    def enqueue_sync(self, repo_id: int, ref: str | None = None, *, full: bool = False) -> str:
        # Imported here: the API should not build the Celery app until it queues something.
        from codesearch.worker import sync_repository_task

        result = sync_repository_task.delay(repo_id, ref, full)
        return str(result.id)


class RedisDeliveries:
    """Webhooks can arrive twice (GitHub retries on a slow answer). Each delivery
    carries an id; setting a key only if it is absent tells a repeat from a first."""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    def first_time(self, delivery_id: str) -> bool:
        key = f"codesearch:delivery:{delivery_id}"
        return bool(self._redis.set(key, "1", nx=True, ex=_DELIVERY_SECONDS))
