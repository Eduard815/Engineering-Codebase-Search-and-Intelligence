"""Background worker: indexing runs here, so a request never waits for one.

Start it with:

    celery -A codesearch.worker worker --pool=solo --loglevel=info

`--pool=solo` runs one job at a time in the worker process itself. That is what
indexing wants (the embedding model is loaded once and owns the GPU), and it is
the only pool Celery supports on Windows.
"""

from dataclasses import asdict
from functools import lru_cache
from typing import Any

from celery import Celery

from codesearch.clients import get_qdrant, get_redis
from codesearch.config import get_settings
from codesearch.db.models import Repository
from codesearch.db.session import get_session_factory
from codesearch.indexing.embedder import Embedder, create_embedder
from codesearch.indexing.sync import sync_repository
from codesearch.indexing.vector_store import VectorStore
from codesearch.telemetry import configure_tracing, stage

# A run that holds the lock longer than this is assumed dead, and the lock expires.
LOCK_SECONDS = 3600

celery_app = Celery("codesearch", broker=get_settings().redis_url, backend=get_settings().redis_url)
configure_tracing(get_settings(), service="codesearch-worker")
celery_app.conf.update(
    # A job is acknowledged when it finishes, so one lost with a crashed worker runs again.
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_track_started=True,
    broker_connection_retry_on_startup=True,
    result_expires=86400,
)


@lru_cache
def _embedder() -> Embedder:
    # Loaded on the first job and kept for the life of the worker.
    return create_embedder(get_settings())


@celery_app.task(name="codesearch.sync_repository")
def sync_repository_task(
    repo_id: int, ref: str | None = None, full: bool = False
) -> dict[str, Any]:
    """Bring one repository's index up to date. Returns the run's statistics."""
    # One run per repository at a time: two would overwrite each other's work.
    # A second job waits here, then finds whatever the first left to do.
    lock = get_redis().lock(
        f"codesearch:repository:{repo_id}", timeout=LOCK_SECONDS, blocking_timeout=LOCK_SECONDS
    )
    with stage("sync_repository", repo_id=repo_id), lock, get_session_factory()() as session:
        repository = session.get(Repository, repo_id)
        if repository is None:
            return {"status": "repository no longer exists"}
        store = VectorStore(get_qdrant(), get_settings().qdrant_collection)
        settings = get_settings()
        stats = sync_repository(
            session,
            store,
            _embedder(),
            repository,
            full=full,
            ref=ref,
            history_store=VectorStore(get_qdrant(), settings.qdrant_history_collection),
            history_limit=settings.history_max_commits,
        )
        return asdict(stats)
