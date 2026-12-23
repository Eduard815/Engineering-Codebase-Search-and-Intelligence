"""Bring a repository's index up to date and keep a record of the run."""

from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.orm import Session

from codesearch.db.models import IndexRun, Repository
from codesearch.history.store import ingest_commits
from codesearch.indexing import repositories
from codesearch.indexing.embedder import Embedder
from codesearch.indexing.pipeline import IndexStats, index_repository, update_repository
from codesearch.indexing.vector_store import VectorStore
from codesearch.ingest import git

FULL = "full"
INCREMENTAL = "incremental"
RUNNING = "running"
SUCCEEDED = "succeeded"
FAILED = "failed"


def prepare_checkout(repository: Repository, ref: str | None) -> None:
    """Move the work tree to the commit that should be indexed.

    A repository cloned from a URL is fetched and put at `ref`, or at the head
    of the remote's default branch. A local directory is the user's own work
    tree and is indexed as it stands.
    """
    if not repositories.is_url(repository.source):
        if ref is not None:
            raise ValueError("a ref can only be given for a repository cloned from a URL")
        return
    root = Path(repository.root_path)
    git.fetch(root)
    git.checkout(root, ref or git.remote_head(root))


def sync_repository(
    session: Session,
    store: VectorStore,
    embedder: Embedder,
    repository: Repository,
    *,
    full: bool = False,
    reparse: bool = False,
    ref: str | None = None,
    history_store: VectorStore | None = None,
    history_limit: int = 5000,
) -> IndexStats:
    """Update the index (or rebuild it, with `full`) and record what happened.

    `reparse` reads every file again but keeps the vectors of text that did not
    change; without a `ref` it stays on the commit that is checked out.

    The run is recorded in its own transaction, so a failed run leaves a row
    saying why, while the index itself is left as it was.
    """
    run = IndexRun(
        repo_id=repository.id,
        kind=FULL if full else INCREMENTAL,
        status=RUNNING,
        from_commit=repository.indexed_commit,
    )
    session.add(run)
    session.commit()

    try:
        if ref is not None or not reparse:
            prepare_checkout(repository, ref)
        if full:
            stats = index_repository(session, store, embedder, repository)
        else:
            stats = update_repository(session, store, embedder, repository, reparse=reparse)
        if history_store is not None:
            # The commits that brought the code to where it now is.
            ingest_commits(session, history_store, embedder, repository, limit=history_limit)
            session.commit()
    except Exception as error:
        session.rollback()
        run.status = FAILED
        run.error = f"{type(error).__name__}: {error}"[:2000]
        run.finished_at = datetime.now(UTC)
        session.commit()
        raise

    run.status = SUCCEEDED
    run.to_commit = stats.to_commit
    run.files_added = stats.files_added
    run.files_modified = stats.files_modified
    run.files_deleted = stats.files_deleted
    run.chunks_embedded = stats.chunks_embedded
    run.chunks_reused = stats.chunks_reused
    run.chunks_deleted = stats.chunks_deleted
    run.seconds = stats.seconds
    run.finished_at = datetime.now(UTC)
    session.commit()
    return stats
