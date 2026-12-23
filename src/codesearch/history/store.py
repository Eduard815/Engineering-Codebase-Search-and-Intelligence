"""Bring a repository's history into Postgres and into the history collection."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from codesearch.chunking.model import Chunk
from codesearch.db.bulk import PendingRows
from codesearch.db.models import Commit, CommitFile, Issue, Repository
from codesearch.history.documents import commit_document, issue_document
from codesearch.history.git_log import read_commits, recent_shas
from codesearch.history.github import GitHubClient, GitHubError, parse_repository
from codesearch.history.model import CommitInfo, FileChange, IssueInfo
from codesearch.indexing import sparse
from codesearch.indexing.embedder import Embedder
from codesearch.indexing.vector_store import IndexedChunk, VectorStore
from codesearch.ingest import git

_EMBED_BATCH = 64
_ID_NAMESPACE = uuid.UUID("0b6f6a0e-52d0-4c06-9a55-6d3c3b0e7f21")


@dataclass(slots=True)
class HistoryStats:
    commits: int = 0
    issues: int = 0
    pull_requests: int = 0
    documents_embedded: int = 0


def document_id(repo_id: int, reference: str) -> uuid.UUID:
    """One point per commit, pull request or issue, whatever its title becomes."""
    return uuid.uuid5(_ID_NAMESPACE, f"{repo_id}/{reference}")


def _embed(
    store: VectorStore, embedder: Embedder, repo_id: int, documents: Sequence[Chunk]
) -> None:
    store.ensure_collection(embedder.dimension)
    for start in range(0, len(documents), _EMBED_BATCH):
        batch = documents[start : start + _EMBED_BATCH]
        vectors = embedder.embed_documents([document.text for document in batch])
        store.upsert(
            [
                IndexedChunk(
                    id=document_id(repo_id, document.path),
                    repo_id=repo_id,
                    chunk=document,
                    dense=vector,
                    sparse=sparse.document_vector(document.text),
                )
                for document, vector in zip(batch, vectors, strict=True)
            ]
        )


def commit_info(session: Session, commit: Commit) -> CommitInfo:
    files = session.execute(
        select(CommitFile.path, CommitFile.additions, CommitFile.deletions)
        .where(CommitFile.commit_id == commit.id)
        .order_by(CommitFile.path)
    )
    return CommitInfo(
        sha=commit.sha,
        author=commit.author,
        authored_at=commit.authored_at,
        subject=commit.subject,
        body=commit.body,
        files=[FileChange(path, additions, deletions) for path, additions, deletions in files],
    )


def issue_info(issue: Issue) -> IssueInfo:
    return IssueInfo(
        number=issue.number,
        is_pull_request=issue.kind == "pull",
        title=issue.title,
        body=issue.body,
        state=issue.state,
        author=issue.author,
        created_at=issue.created_at,
        updated_at=issue.updated_at,
        closed_at=issue.closed_at,
        url=issue.url,
        labels=[label for label in issue.labels.split(",") if label],
    )


def ingest_commits(
    session: Session,
    store: VectorStore,
    embedder: Embedder,
    repository: Repository,
    *,
    limit: int,
) -> HistoryStats:
    """Store and index the commits the index does not have yet. Does not commit the session."""
    stats = HistoryStats()
    root = Path(repository.root_path)
    if not git.is_git_repository(root):
        return stats

    known = set(session.scalars(select(Commit.sha).where(Commit.repo_id == repository.id)))
    # Usually there is nothing new, and the names of the commits are enough to
    # see that. Reading them in full, with the files each changed, takes git
    # five seconds for Django's last 5,000.
    if known.issuperset(recent_shas(root, limit=limit)):
        return stats
    new = [commit for commit in read_commits(root, limit=limit) if commit.sha not in known]
    documents: list[Chunk] = []
    files = PendingRows(session)
    for info in new:
        commit = Commit(
            repo_id=repository.id,
            sha=info.sha,
            author=info.author,
            authored_at=info.authored_at,
            subject=info.subject,
            body=info.body,
            files_changed=len(info.files),
            pull_number=info.pull_number,
        )
        session.add(commit)
        session.flush()
        files.add(
            CommitFile,
            [
                {
                    "repo_id": repository.id,
                    "commit_id": commit.id,
                    "path": change.path,
                    "additions": change.additions,
                    "deletions": change.deletions,
                }
                for change in info.files
            ],
        )
        documents.append(commit_document(info))
    files.flush()

    # A pull request already stored may now have its merge commit: say so in its document.
    merged = {info.pull_number: info for info in new if info.pull_number is not None}
    if merged:
        for issue in session.scalars(
            select(Issue).where(
                Issue.repo_id == repository.id, Issue.number.in_(merged), Issue.kind == "pull"
            )
        ):
            documents.append(issue_document(issue_info(issue), merged[issue.number]))

    _embed(store, embedder, repository.id, documents)
    stats.commits = len(new)
    stats.documents_embedded = len(documents)
    return stats


def ingest_issues(
    session: Session,
    store: VectorStore,
    embedder: Embedder,
    repository: Repository,
    client: GitHubClient,
    *,
    until: datetime | None = None,
) -> HistoryStats:
    """Store and index issues and pull requests that are new or changed since the last time.

    `until` leaves out anything opened after that moment: history later than
    the indexed commit is about code the index does not hold.
    Does not commit the session.
    """
    stats = HistoryStats()
    hosted = parse_repository(repository.source)
    if hosted is None:
        raise GitHubError(f"{repository.source} is not a GitHub repository")

    last_update = session.scalar(
        select(func.max(Issue.updated_at)).where(Issue.repo_id == repository.id)
    )
    stored = {
        issue.number: issue
        for issue in session.scalars(select(Issue).where(Issue.repo_id == repository.id))
    }
    documents: list[Chunk] = []
    for info in client.issues(*hosted, since=last_update):
        if until is not None and info.created_at > until:
            continue
        issue = stored.get(info.number)
        if issue is not None and issue.updated_at == info.updated_at:
            continue  # `since` is inclusive: the newest one we have comes back again
        if issue is None:
            issue = Issue(repo_id=repository.id, number=info.number)
            session.add(issue)
            stats.pull_requests += info.is_pull_request
            stats.issues += not info.is_pull_request
        issue.kind = "pull" if info.is_pull_request else "issue"
        issue.title = info.title
        issue.body = info.body
        issue.state = info.state
        issue.author = info.author
        issue.created_at = info.created_at
        issue.updated_at = info.updated_at
        issue.closed_at = info.closed_at
        issue.url = info.url
        issue.labels = ",".join(info.labels)

        merged_as = None
        if info.is_pull_request:
            commit = session.scalar(
                select(Commit).where(
                    Commit.repo_id == repository.id, Commit.pull_number == info.number
                )
            )
            merged_as = commit_info(session, commit) if commit is not None else None
        documents.append(issue_document(info, merged_as))

    session.flush()
    _embed(store, embedder, repository.id, documents)
    stats.documents_embedded = len(documents)
    return stats
