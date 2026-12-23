"""Index a repository: files -> symbols and chunks in Postgres, vectors in Qdrant.

There are two entry points and one mechanism. `index_repository` clears the
repository's index and treats every file as new. `update_repository` compares
the files with what is stored and touches only what changed. Both then go
through the same code, so an index kept up to date commit by commit ends up
identical to one built from scratch.
"""

import hashlib
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from codesearch.chunking.code import chunk_code
from codesearch.chunking.markdown import chunk_markdown
from codesearch.chunking.model import Chunk, chunk_id, source_lines
from codesearch.db import models
from codesearch.db.bulk import PendingRows
from codesearch.graph.store import rebuild_edges
from codesearch.indexing import sparse
from codesearch.indexing.embedder import Embedder
from codesearch.indexing.vector_store import IndexedChunk, VectorStore
from codesearch.ingest import git
from codesearch.ingest.files import (
    MARKDOWN,
    PYTHON,
    detect_language,
    list_indexable_files,
    python_module_name,
)
from codesearch.parsing.model import ParsedFile
from codesearch.parsing.registry import PARSERS
from codesearch.telemetry import stage

_EMBED_BATCH = 64
_IN_BATCH = 500


@dataclass(slots=True)
class IndexStats:
    # Files parsed in this run. For a full index that is every file.
    files: int = 0
    files_added: int = 0
    files_modified: int = 0
    files_deleted: int = 0
    files_unchanged: int = 0
    # Of the files parsed in this run.
    symbols: int = 0
    imports: int = 0
    references: int = 0
    chunks: int = 0
    files_with_errors: int = 0
    # Chunks whose text is new and had to be embedded ...
    chunks_embedded: int = 0
    # ... and chunks of a changed file whose text is the same as before: their
    # vectors are kept, only their line numbers are updated.
    chunks_reused: int = 0
    chunks_deleted: int = 0
    # Edges of the whole repository after the run.
    edges: int = 0
    seconds: float = 0.0
    from_commit: str | None = None
    to_commit: str | None = None


@dataclass(frozen=True, slots=True)
class ProcessedFile:
    path: str
    language: str
    content_hash: str
    line_count: int
    parsed: ParsedFile | None
    chunks: list[Chunk]


@dataclass(frozen=True, slots=True)
class Changes:
    added: list[str] = field(default_factory=list)
    modified: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    unchanged: int = 0


def process_file(root: Path, path: str, known_paths: set[str]) -> ProcessedFile:
    """Parse and chunk one file. Touches no database, so it is easy to test."""
    raw = (root / path).read_bytes()
    text = raw.decode("utf-8", errors="replace")
    language = detect_language(path)
    assert language is not None, path

    parsed: ParsedFile | None = None
    chunks: list[Chunk] = []
    if language == MARKDOWN:
        chunks = chunk_markdown(path, text)
    elif language in PARSERS:
        module_name = python_module_name(path, known_paths) if language == PYTHON else path
        parsed = PARSERS[language](raw, path, module_name)
        chunks = chunk_code(parsed, text)

    return ProcessedFile(
        path=path,
        language=language,
        content_hash=hashlib.sha256(raw).hexdigest(),
        line_count=parsed.line_count if parsed else len(source_lines(text)),
        parsed=parsed,
        chunks=chunks,
    )


def index_repository(
    session: Session, store: VectorStore, embedder: Embedder, repository: models.Repository
) -> IndexStats:
    """Rebuild the whole index of one repository from scratch."""
    root = Path(repository.root_path)
    paths = list_indexable_files(root)

    store.ensure_collection(embedder.dimension)
    store.delete_repository(repository.id)
    # Symbols, imports, references, chunks and edges go with their file (ON DELETE CASCADE).
    session.execute(delete(models.File).where(models.File.repo_id == repository.id))

    stats = IndexStats()
    stats = _apply(session, store, embedder, repository, root, paths, Changes(added=paths), stats)
    # Nearly every row of these tables has just been replaced. Until Postgres next
    # gathers statistics by itself, a minute or two later, it plans queries for the
    # tables as they were: on Django, symbol lookup took 290 ms in that window
    # instead of 10. An update that touches a few files does not need this.
    with stage("index.analyze"):
        session.execute(
            text("ANALYZE files, symbols, imports, symbol_references, bindings, chunks, edges")
        )
        session.commit()
    return stats


def update_repository(
    session: Session,
    store: VectorStore,
    embedder: Embedder,
    repository: models.Repository,
    *,
    reparse: bool = False,
) -> IndexStats:
    """Bring the index up to date with the files as they are now, redoing only what changed.

    With `reparse` every file is parsed again whether it changed or not: for when
    the parser itself has learned to read something new. A chunk whose text comes
    out the same still keeps its vectors, so nothing is embedded for that.
    """
    root = Path(repository.root_path)
    paths = list_indexable_files(root)
    store.ensure_collection(embedder.dimension)

    stats = IndexStats(from_commit=repository.indexed_commit)
    changes = detect_changes(session, repository, root, paths)
    if reparse:
        unchanged = set(paths) - set(changes.added) - set(changes.modified)
        changes = Changes(
            added=changes.added,
            modified=sorted({*changes.modified, *unchanged}),
            deleted=changes.deleted,
        )
    return _apply(session, store, embedder, repository, root, paths, changes, stats)


def detect_changes(
    session: Session, repository: models.Repository, root: Path, paths: Sequence[str]
) -> Changes:
    """Compare the files on disk with what the index holds.

    A stored file counts as modified when its content hash differs. When the
    checkout is a clean git work tree and the indexed commit is known, only the
    files git reports as changed since then are read and hashed; otherwise all are.

    A Python file also counts as modified when its module name would change,
    which happens without any edit to it: adding or removing an `__init__.py`
    changes how everything in that directory is imported.
    """
    stored = {
        path: (content_hash, module_name)
        for path, content_hash, module_name in session.execute(
            select(models.File.path, models.File.content_hash, models.File.module_name).where(
                models.File.repo_id == repository.id
            )
        )
    }
    known = set(paths)
    touched = _changed_since(root, repository.indexed_commit)

    modified = []
    for path in sorted(known & stored.keys()):
        content_hash, module_name = stored[path]
        changed = False
        if touched is None or path in touched:
            changed = hashlib.sha256((root / path).read_bytes()).hexdigest() != content_hash
        if not changed and detect_language(path) == PYTHON:
            changed = python_module_name(path, known) != module_name
        if changed:
            modified.append(path)

    return Changes(
        added=sorted(known - stored.keys()),
        modified=modified,
        deleted=sorted(stored.keys() - known),
        unchanged=len(known & stored.keys()) - len(modified),
    )


def _changed_since(root: Path, commit: str | None) -> set[str] | None:
    """Paths git says changed since `commit`; None when git cannot be relied on for that."""
    if commit is None or not git.is_git_repository(root):
        return None
    if not git.commit_exists(root, commit) or not git.is_clean(root):
        # History was rewritten, or there are edits no commit knows about.
        return None
    return git.changed_files(root, commit)


def _apply(
    session: Session,
    store: VectorStore,
    embedder: Embedder,
    repository: models.Repository,
    root: Path,
    paths: Sequence[str],
    changes: Changes,
    stats: IndexStats,
) -> IndexStats:
    """Make the index reflect `changes`.

    Postgres is written first and committed last. If embedding or Qdrant fails
    part-way, the transaction rolls back and the index still describes the old
    commit; running the update again redoes the same work and converges.
    """
    started = time.perf_counter()
    repo_id = repository.id
    known_paths = set(paths)

    # What the files about to be replaced had in the vector index.
    previous = _stored_chunks(session, repo_id, [*changes.deleted, *changes.modified])
    for path_batch in _batches([*changes.deleted, *changes.modified], _IN_BATCH):
        session.execute(
            delete(models.File).where(
                models.File.repo_id == repo_id, models.File.path.in_(path_batch)
            )
        )
    stale = {id for path in changes.deleted for id in previous.get(path, {})}

    to_embed: list[tuple[uuid.UUID, Chunk]] = []
    moved: list[tuple[uuid.UUID, int, int]] = []
    reused = 0
    # What the files contain is collected here and written a few thousand rows
    # at a time; nothing below reads those tables before the flush.
    pending = PendingRows(session)
    for path in [*changes.added, *changes.modified]:
        with stage("index.parse"):
            processed = process_file(root, path, known_paths)
        with stage("index.store"):
            file_id = _store_file(session, pending, repo_id, processed, stats)
        before = previous.get(path, {})
        current: set[uuid.UUID] = set()
        rows = []
        for chunk in processed.chunks:
            id = chunk_id(repo_id, chunk)
            current.add(id)
            stored = before.get(id)
            if stored is not None and stored.content_hash == chunk.content_hash:
                # Same text as before, so the same vectors; at most it moved. What
                # sits above the edit did not even do that, and is left alone.
                reused += 1
                if (stored.start_line, stored.end_line) != (chunk.start_line, chunk.end_line):
                    moved.append((id, chunk.start_line, chunk.end_line))
            else:
                to_embed.append((id, chunk))
            rows.append(
                {
                    "id": id,
                    "repo_id": repo_id,
                    "file_id": file_id,
                    "kind": str(chunk.kind),
                    "title": chunk.title,
                    "start_line": chunk.start_line,
                    "end_line": chunk.end_line,
                    "content": chunk.content,
                    "content_hash": chunk.content_hash,
                }
            )
        with stage("index.store"):
            pending.add(models.Chunk, rows)
        stale |= before.keys() - current
        stats.chunks += len(rows)
    with stage("index.store"):
        pending.flush()

    for chunk_batch in _batches(to_embed, _EMBED_BATCH):
        with stage("index.embed", chunks=len(chunk_batch)):
            vectors = embedder.embed_documents([chunk.text for _, chunk in chunk_batch])
        with stage("index.write_vectors"):
            store.upsert(
                [
                    IndexedChunk(
                        id=id,
                        repo_id=repo_id,
                        chunk=chunk,
                        dense=vector,
                        sparse=sparse.document_vector(chunk.text),
                    )
                    for (id, chunk), vector in zip(chunk_batch, vectors, strict=True)
                ]
            )
    with stage("index.write_vectors"):
        store.update_lines(moved)
        store.delete_points(sorted(stale))

    if changes.added or changes.modified or changes.deleted:
        # Every file is in: work out what each import and call refers to. Always
        # for the whole repository, since a change in one file can redirect a name
        # used in any other.
        with stage("index.resolve_graph"):
            stats.edges = rebuild_edges(session, repo_id)
    else:
        # No file differs, so no name refers elsewhere than it did. Worth the
        # special case: resolving Django takes ten seconds, and a push that only
        # touches files the index does not hold should cost nothing.
        stats.edges = (
            session.scalar(
                select(func.count()).select_from(models.Edge).where(models.Edge.repo_id == repo_id)
            )
            or 0
        )

    repository.indexed_commit = git.head_commit(root) if git.is_git_repository(root) else None
    repository.indexed_at = datetime.now(UTC)
    session.commit()

    stats.files_added = len(changes.added)
    stats.files_modified = len(changes.modified)
    stats.files_deleted = len(changes.deleted)
    stats.files_unchanged = changes.unchanged
    stats.chunks_embedded = len(to_embed)
    stats.chunks_reused = reused
    stats.chunks_deleted = len(stale)
    stats.to_commit = repository.indexed_commit
    stats.seconds = time.perf_counter() - started
    return stats


def _batches[T](items: Sequence[T], size: int) -> list[Sequence[T]]:
    return [items[start : start + size] for start in range(0, len(items), size)]


class _StoredChunk(NamedTuple):
    # Hash of the text the vectors were computed from.
    content_hash: str
    start_line: int
    end_line: int


def _stored_chunks(
    session: Session, repo_id: int, paths: Sequence[str]
) -> dict[str, dict[uuid.UUID, _StoredChunk]]:
    """For each given file: the chunks the index holds for it, by id."""
    found: dict[str, dict[uuid.UUID, _StoredChunk]] = {}
    for path_batch in _batches(paths, _IN_BATCH):
        statement = (
            select(
                models.File.path,
                models.Chunk.id,
                models.Chunk.content_hash,
                models.Chunk.start_line,
                models.Chunk.end_line,
            )
            .join(models.File, models.File.id == models.Chunk.file_id)
            .where(models.Chunk.repo_id == repo_id, models.File.path.in_(path_batch))
        )
        for path, id, content_hash, start_line, end_line in session.execute(statement):
            found.setdefault(path, {})[id] = _StoredChunk(content_hash, start_line, end_line)
    return found


def _store_file(
    session: Session,
    pending: PendingRows,
    repo_id: int,
    processed: ProcessedFile,
    stats: IndexStats,
) -> int:
    """Insert the file and queue what was parsed from it. Returns the file's id."""
    parsed = processed.parsed
    file = models.File(
        repo_id=repo_id,
        path=processed.path,
        language=processed.language,
        module_name=parsed.module_name if parsed else None,
        content_hash=processed.content_hash,
        line_count=processed.line_count,
        has_errors=parsed.has_errors if parsed else False,
    )
    session.add(file)
    session.flush()
    stats.files += 1

    if parsed is None:
        return file.id

    owner = {"repo_id": repo_id, "file_id": file.id}
    pending.add(
        models.Symbol,
        [
            owner
            | {
                "kind": str(s.kind),
                "name": s.name,
                "qualified_name": s.qualified_name,
                "signature": s.signature,
                "docstring": s.docstring,
                "start_line": s.start_line,
                "end_line": s.end_line,
                "parent": s.parent,
            }
            for s in parsed.symbols
        ],
    )
    pending.add(
        models.Import,
        [
            owner
            | {
                "module": i.module,
                "name": i.name,
                "alias": i.alias,
                "level": i.level,
                "line": i.line,
                "scope": i.scope,
            }
            for i in parsed.imports
        ],
    )
    pending.add(
        models.Reference,
        [
            owner | {"kind": str(r.kind), "target": r.target, "line": r.line, "source": r.source}
            for r in parsed.references
        ],
    )
    pending.add(
        models.Binding,
        [
            owner | {"scope": b.scope, "name": b.name, "type": b.type, "line": b.line}
            for b in parsed.bindings
        ],
    )
    stats.symbols += len(parsed.symbols)
    stats.imports += len(parsed.imports)
    stats.references += len(parsed.references)
    stats.files_with_errors += parsed.has_errors
    return file.id
