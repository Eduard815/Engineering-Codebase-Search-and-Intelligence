"""Find and repair differences between Postgres and the vector index.

Postgres says what the index holds; the vectors in Qdrant are written beside
it and are not part of its transaction. The two drift apart when a run is cut
off between them (vectors stored, rows rolled back: vectors nobody owns) or
when a collection is lost or restored from an older copy (rows whose vectors
are gone). Point ids are derived from what a point is, never drawn at random,
so the two sides can be compared id by id.
"""

import uuid
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from codesearch.chunking.model import chunk_id
from codesearch.db.models import Chunk, Commit, File, Issue, Repository
from codesearch.history.documents import commit_document, issue_document
from codesearch.history.model import COMMIT_PREFIX, ISSUE_PREFIX, PULL_PREFIX
from codesearch.history.store import commit_info, document_id, issue_info
from codesearch.indexing import sparse
from codesearch.indexing.embedder import Embedder
from codesearch.indexing.pipeline import process_file
from codesearch.indexing.vector_store import IndexedChunk, VectorStore
from codesearch.ingest.files import list_indexable_files


@dataclass(frozen=True, slots=True)
class Difference:
    # Vectors that no row accounts for.
    orphans: list[uuid.UUID] = field(default_factory=list)
    # Rows whose vector is not there, by where they come from: a file path for
    # code, a reference such as `commit:<sha>` for history.
    missing: dict[str, list[uuid.UUID]] = field(default_factory=dict)

    @property
    def missing_count(self) -> int:
        return sum(len(ids) for ids in self.missing.values())

    @property
    def clean(self) -> bool:
        return not self.orphans and not self.missing


@dataclass(slots=True)
class Repair:
    deleted: int = 0
    embedded: int = 0
    # Where a missing vector could not be computed again, and why.
    unrepaired: dict[str, str] = field(default_factory=dict)


def _difference(expected: dict[uuid.UUID, str], stored: set[uuid.UUID]) -> Difference:
    missing: dict[str, list[uuid.UUID]] = {}
    for id, origin in expected.items():
        if id not in stored:
            missing.setdefault(origin, []).append(id)
    return Difference(orphans=sorted(stored - expected.keys()), missing=missing)


def compare_code(session: Session, store: VectorStore, repo_id: int) -> Difference:
    rows = session.execute(
        select(Chunk.id, File.path)
        .join(File, File.id == Chunk.file_id)
        .where(Chunk.repo_id == repo_id)
    )
    return _difference({id: path for id, path in rows}, set(store.point_ids(repo_id)))


def repair_code(
    session: Session,
    store: VectorStore,
    embedder: Embedder,
    repository: Repository,
    difference: Difference,
) -> Repair:
    """Delete the orphans and compute the missing vectors again from the files on disk.

    A vector is only computed for text that is still what the row describes. If
    the file has changed since it was indexed, an update is what brings the
    index back in line, and the file is reported instead.
    """
    repair = Repair(deleted=len(difference.orphans))
    store.delete_points(difference.orphans)
    if not difference.missing:
        return repair

    root = Path(repository.root_path)
    known_paths = set(list_indexable_files(root)) if root.is_dir() else set()
    hashes = dict(
        session.execute(
            select(Chunk.id, Chunk.content_hash).where(
                Chunk.id.in_([id for ids in difference.missing.values() for id in ids])
            )
        ).all()
    )
    for path, ids in difference.missing.items():
        if path not in known_paths:
            repair.unrepaired[path] = "the file is no longer in the checkout"
            continue
        wanted = set(ids)
        found = [
            (id, chunk)
            for chunk in process_file(root, path, known_paths).chunks
            if (id := chunk_id(repository.id, chunk)) in wanted
            and chunk.content_hash == hashes.get(id)
        ]
        if len(found) < len(wanted):
            repair.unrepaired[path] = "the file has changed since it was indexed"
        if not found:
            continue
        store.ensure_collection(embedder.dimension)
        vectors = embedder.embed_documents([chunk.text for _, chunk in found])
        store.upsert(
            [
                IndexedChunk(
                    id=id,
                    repo_id=repository.id,
                    chunk=chunk,
                    dense=vector,
                    sparse=sparse.document_vector(chunk.text),
                )
                for (id, chunk), vector in zip(found, vectors, strict=True)
            ]
        )
        repair.embedded += len(found)
    return repair


def _history_references(session: Session, repo_id: int) -> dict[uuid.UUID, str]:
    references = [
        f"{COMMIT_PREFIX}{sha}"
        for sha in session.scalars(select(Commit.sha).where(Commit.repo_id == repo_id))
    ]
    references += [
        f"{PULL_PREFIX if kind == 'pull' else ISSUE_PREFIX}{number}"
        for kind, number in session.execute(
            select(Issue.kind, Issue.number).where(Issue.repo_id == repo_id)
        )
    ]
    return {document_id(repo_id, reference): reference for reference in references}


def compare_history(session: Session, store: VectorStore, repo_id: int) -> Difference:
    return _difference(_history_references(session, repo_id), set(store.point_ids(repo_id)))


def repair_history(
    session: Session,
    store: VectorStore,
    embedder: Embedder,
    repository: Repository,
    difference: Difference,
) -> Repair:
    """Delete the orphans and write the missing documents again from the stored rows."""
    repair = Repair(deleted=len(difference.orphans))
    store.delete_points(difference.orphans)

    documents = []
    for reference in difference.missing:
        kind, _, key = reference.partition(":")
        if f"{kind}:" == COMMIT_PREFIX:
            commit = session.scalar(
                select(Commit).where(Commit.repo_id == repository.id, Commit.sha == key)
            )
            assert commit is not None, reference
            documents.append(commit_document(commit_info(session, commit)))
        else:
            issue = session.scalar(
                select(Issue).where(Issue.repo_id == repository.id, Issue.number == int(key))
            )
            assert issue is not None, reference
            merged = session.scalar(
                select(Commit).where(
                    Commit.repo_id == repository.id, Commit.pull_number == issue.number
                )
            )
            documents.append(
                issue_document(
                    issue_info(issue),
                    commit_info(session, merged)
                    if merged is not None and issue.kind == "pull"
                    else None,
                )
            )
    if documents:
        store.ensure_collection(embedder.dimension)
        vectors = embedder.embed_documents([document.text for document in documents])
        store.upsert(
            [
                IndexedChunk(
                    id=document_id(repository.id, document.path),
                    repo_id=repository.id,
                    chunk=document,
                    dense=vector,
                    sparse=sparse.document_vector(document.text),
                )
                for document, vector in zip(documents, vectors, strict=True)
            ]
        )
        repair.embedded = len(documents)
    return repair


def unowned(session: Session, store: VectorStore) -> dict[int, int]:
    """Vectors left behind by repositories that no longer exist: repository id -> how many."""
    known = set(session.scalars(select(Repository.id)))
    counts = Counter(store.point_ids().values())
    return {repo_id: count for repo_id, count in sorted(counts.items()) if repo_id not in known}
