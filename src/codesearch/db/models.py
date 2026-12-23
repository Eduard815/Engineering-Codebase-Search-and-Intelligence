"""Tables. Everything below a repository hangs off a file row, so re-indexing
one file is "delete its row (cascades), insert the new rows" in one transaction."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from codesearch.db.base import Base


class Repository(Base):
    __tablename__ = "repositories"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    # What the repository was registered from: a git URL or a local directory.
    source: Mapped[str] = mapped_column(Text)
    # Local checkout that gets read during indexing.
    root_path: Mapped[str] = mapped_column(Text)
    # Commit the index reflects; None for a directory that is not a git repository.
    indexed_commit: Mapped[str | None] = mapped_column(String(64))
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class File(Base):
    __tablename__ = "files"
    __table_args__ = (UniqueConstraint("repo_id", "path"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    repo_id: Mapped[int] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"))
    # Relative to the repository root, forward slashes.
    path: Mapped[str] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(32))
    module_name: Mapped[str | None] = mapped_column(Text)
    # SHA-256 of the file bytes; an unchanged hash means nothing to re-index.
    content_hash: Mapped[str] = mapped_column(String(64))
    line_count: Mapped[int]
    has_errors: Mapped[bool] = mapped_column(default=False)


class Symbol(Base):
    __tablename__ = "symbols"
    __table_args__ = (
        Index("ix_symbols_repo_id_name", "repo_id", "name"),
        Index("ix_symbols_repo_id_qualified_name", "repo_id", "qualified_name"),
        # Trigram index: substring and typo-tolerant lookup of symbol names.
        Index(
            "ix_symbols_name_trgm",
            "name",
            postgresql_using="gin",
            postgresql_ops={"name": "gin_trgm_ops"},
        ),
        # The same for the dotted name: `Client.send` is looked up by its ending.
        Index(
            "ix_symbols_qualified_name_trgm",
            "qualified_name",
            postgresql_using="gin",
            postgresql_ops={"qualified_name": "gin_trgm_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    repo_id: Mapped[int] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"))
    file_id: Mapped[int] = mapped_column(ForeignKey("files.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    name: Mapped[str] = mapped_column(Text)
    qualified_name: Mapped[str] = mapped_column(Text)
    signature: Mapped[str | None] = mapped_column(Text)
    docstring: Mapped[str | None] = mapped_column(Text)
    start_line: Mapped[int]
    end_line: Mapped[int]
    # Qualified name of the enclosing symbol.
    parent: Mapped[str | None] = mapped_column(Text)


class Import(Base):
    __tablename__ = "imports"

    id: Mapped[int] = mapped_column(primary_key=True)
    repo_id: Mapped[int] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"))
    file_id: Mapped[int] = mapped_column(ForeignKey("files.id", ondelete="CASCADE"), index=True)
    module: Mapped[str] = mapped_column(Text)
    name: Mapped[str | None] = mapped_column(Text)
    alias: Mapped[str | None] = mapped_column(Text)
    level: Mapped[int]
    line: Mapped[int]
    scope: Mapped[str] = mapped_column(Text)


class Binding(Base):
    """The type a name is declared or seen to hold, as written in the source.

    `client: Client`, `client = Client()`, `with Client() as client` and, for the
    function itself under the name `return`, `-> Response`. An attribute of the
    instance is kept with its class as scope and `self.` before its name.
    """

    __tablename__ = "bindings"

    id: Mapped[int] = mapped_column(primary_key=True)
    repo_id: Mapped[int] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"))
    file_id: Mapped[int] = mapped_column(ForeignKey("files.id", ondelete="CASCADE"), index=True)
    # Qualified name of the function, class or module the name belongs to.
    scope: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    type: Mapped[str] = mapped_column(Text)
    line: Mapped[int]


class Reference(Base):
    """A call, base class or decorator as written in the source, not yet resolved."""

    __tablename__ = "symbol_references"
    __table_args__ = (Index("ix_symbol_references_repo_id_target", "repo_id", "target"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    repo_id: Mapped[int] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"))
    file_id: Mapped[int] = mapped_column(ForeignKey("files.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    target: Mapped[str] = mapped_column(Text)
    line: Mapped[int]
    # Qualified name of the symbol the reference occurs in.
    source: Mapped[str] = mapped_column(Text)


class Chunk(Base):
    """A unit of retrieval: one function, class outline, module remainder or doc section."""

    __tablename__ = "chunks"

    # Deterministic (see chunking.model.chunk_id); the same id is the Qdrant point id.
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    repo_id: Mapped[int] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"))
    file_id: Mapped[int] = mapped_column(ForeignKey("files.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    # Qualified symbol name for code, heading trail for documentation.
    title: Mapped[str] = mapped_column(Text)
    start_line: Mapped[int]
    end_line: Mapped[int]
    # The source lines exactly as in the file.
    content: Mapped[str] = mapped_column(Text)
    # SHA-256 of the text that was embedded (context header + content).
    content_hash: Mapped[str] = mapped_column(String(64))


class Edge(Base):
    """A resolved dependency between two symbols: who depends on whom, and how surely.

    Edges are derived data. They are rebuilt for the whole repository from the
    imports and references tables whenever its index changes, because a change
    in one file can redirect names used in any other.
    """

    __tablename__ = "edges"
    __table_args__ = (
        Index("ix_edges_repo_id_target_symbol_id", "repo_id", "target_symbol_id"),
        Index("ix_edges_repo_id_source_symbol_id", "repo_id", "source_symbol_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    repo_id: Mapped[int] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"))
    # The three columns below are indexed each on its own: when a symbol or a file
    # is deleted, the cascade finds its edges by that column alone, and without
    # an index reads the whole table once per deleted row.
    # The symbol that depends ...
    source_symbol_id: Mapped[int] = mapped_column(
        ForeignKey("symbols.id", ondelete="CASCADE"), index=True
    )
    # ... on this one.
    target_symbol_id: Mapped[int] = mapped_column(
        ForeignKey("symbols.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(16))
    confidence: Mapped[str] = mapped_column(String(16))
    # Where the dependency is written: the call site or the import line.
    file_id: Mapped[int] = mapped_column(ForeignKey("files.id", ondelete="CASCADE"), index=True)
    line: Mapped[int]


class IndexRun(Base):
    """One indexing run of a repository: what it changed, how long it took, how it ended."""

    __tablename__ = "index_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    repo_id: Mapped[int] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), index=True
    )
    # "full" rebuilds everything; "incremental" redoes only what changed.
    kind: Mapped[str] = mapped_column(String(16))
    # "running", "succeeded" or "failed".
    status: Mapped[str] = mapped_column(String(16))
    from_commit: Mapped[str | None] = mapped_column(String(64))
    to_commit: Mapped[str | None] = mapped_column(String(64))
    files_added: Mapped[int] = mapped_column(default=0)
    files_modified: Mapped[int] = mapped_column(default=0)
    files_deleted: Mapped[int] = mapped_column(default=0)
    chunks_embedded: Mapped[int] = mapped_column(default=0)
    chunks_reused: Mapped[int] = mapped_column(default=0)
    chunks_deleted: Mapped[int] = mapped_column(default=0)
    seconds: Mapped[float | None]
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Commit(Base):
    """A commit of the repository's history, with the pull request it came from if known."""

    __tablename__ = "commits"
    __table_args__ = (UniqueConstraint("repo_id", "sha"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    repo_id: Mapped[int] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"))
    sha: Mapped[str] = mapped_column(String(64))
    author: Mapped[str] = mapped_column(Text)
    authored_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    subject: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    files_changed: Mapped[int]
    # From a squash-merge subject such as "Fix timeouts (#1234)".
    pull_number: Mapped[int | None]


class CommitFile(Base):
    """A file a commit changed. The path is as it was then; the file may be gone since."""

    __tablename__ = "commit_files"
    __table_args__ = (Index("ix_commit_files_repo_id_path", "repo_id", "path"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    repo_id: Mapped[int] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"))
    commit_id: Mapped[int] = mapped_column(ForeignKey("commits.id", ondelete="CASCADE"), index=True)
    path: Mapped[str] = mapped_column(Text)
    # None for binary files, where git counts no lines.
    additions: Mapped[int | None]
    deletions: Mapped[int | None]


class Issue(Base):
    """An issue or pull request from the repository's host."""

    __tablename__ = "issues"
    __table_args__ = (UniqueConstraint("repo_id", "number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    repo_id: Mapped[int] = mapped_column(ForeignKey("repositories.id", ondelete="CASCADE"))
    number: Mapped[int]
    # "issue" or "pull".
    kind: Mapped[str] = mapped_column(String(8))
    title: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(16))
    author: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    url: Mapped[str] = mapped_column(Text)
    labels: Mapped[str] = mapped_column(Text, default="")
