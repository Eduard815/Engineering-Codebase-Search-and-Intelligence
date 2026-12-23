"""Search the history, and look up what history says about one file or symbol."""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from codesearch.db.models import Commit, CommitFile, File, Repository
from codesearch.history.git_log import commits_touching_lines
from codesearch.history.model import COMMIT_PREFIX, reference_url
from codesearch.indexing.embedder import Embedder
from codesearch.indexing.vector_store import VectorStore
from codesearch.ingest import git
from codesearch.search.hybrid import CANDIDATES, RankedList, reciprocal_rank_fusion, rerank
from codesearch.search.reranker import Reranker
from codesearch.search.service import SearchResult, search_keyword, search_semantic
from codesearch.telemetry import stage

# A commit that touches more files than this is a sweeping change (a rename, a
# reformat), and says nothing about which files belong together.
MAX_FILES_FOR_COUPLING = 20


def search_history(
    store: VectorStore,
    embedder: Embedder,
    reranker: Reranker | None,
    repo_id: int,
    query: str,
    limit: int,
) -> list[SearchResult]:
    """Commits, pull requests and issues that match the query: keyword and
    semantic search fused, then reranked."""
    if not store.exists():  # no history was ever ingested
        return []
    fused = reciprocal_rank_fusion(
        [
            RankedList("semantic", 1, search_semantic(store, embedder, repo_id, query, CANDIDATES)),
            RankedList("keyword", 1, search_keyword(store, repo_id, query, CANDIDATES)),
        ]
    )[: max(CANDIDATES, limit)]
    if reranker is not None and fused:
        with stage("rerank", candidates=len(fused)):
            fused = rerank(query, fused, reranker)
    return fused[:limit]


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    sha: str
    author: str
    authored_at: datetime
    subject: str
    pull_number: int | None
    url: str | None


def symbol_history(
    session: Session,
    repository: Repository,
    path: str,
    start_line: int,
    end_line: int,
    limit: int = 20,
) -> list[HistoryEntry]:
    """The commits that changed the code now on these lines, newest first.

    Asked of git directly (`git log -L`), which follows the lines back through
    every earlier version of the file.
    """
    root = Path(repository.root_path)
    if not git.is_git_repository(root):
        return []
    shas = commits_touching_lines(root, path, start_line, end_line, limit)
    stored = {
        commit.sha: commit
        for commit in session.scalars(
            select(Commit).where(Commit.repo_id == repository.id, Commit.sha.in_(shas))
        )
    }
    return [
        HistoryEntry(
            sha=sha,
            author=stored[sha].author,
            authored_at=stored[sha].authored_at,
            subject=stored[sha].subject,
            pull_number=stored[sha].pull_number,
            url=reference_url(repository.source, f"{COMMIT_PREFIX}{sha}"),
        )
        for sha in shas
        if sha in stored
    ]


@dataclass(frozen=True, slots=True)
class CoChange:
    path: str
    # Commits that changed both files ...
    together: int
    # ... out of this many that changed the file asked about.
    commits: int


def changed_together(
    session: Session, repo_id: int, path: str, *, at_least: int = 2, limit: int = 8
) -> list[CoChange]:
    """Files that tend to change in the same commits as `path`.

    A dependency the code does not show: a test that follows its module, a
    document that has to be kept in step. Only files that still exist count.
    """
    own, other = aliased(CommitFile), aliased(CommitFile)
    focused = Commit.files_changed <= MAX_FILES_FOR_COUPLING
    commits = session.scalar(
        select(func.count())
        .select_from(own)
        .join(Commit, Commit.id == own.commit_id)
        .where(own.repo_id == repo_id, own.path == path, focused)
    )
    together = func.count().label("together")
    statement = (
        select(other.path, together)
        .select_from(own)
        .join(Commit, Commit.id == own.commit_id)
        .join(other, (other.commit_id == own.commit_id) & (other.path != own.path))
        .join(File, (File.repo_id == repo_id) & (File.path == other.path))
        .where(own.repo_id == repo_id, own.path == path, focused)
        .group_by(other.path)
        .having(together >= at_least)
        .order_by(together.desc(), other.path)
        .limit(limit)
    )
    return [
        CoChange(path=other_path, together=count, commits=commits or 0)
        for other_path, count in session.execute(statement)
    ]
