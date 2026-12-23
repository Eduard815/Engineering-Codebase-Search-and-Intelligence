from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from codesearch.api.deps import JobQueueDep, SessionDep
from codesearch.chunking.model import source_lines
from codesearch.db.models import File, IndexRun, Repository, Symbol
from codesearch.parsing.model import SymbolKind

router = APIRouter(prefix="/repos", tags=["repositories"])


class RepositoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    source: str
    indexed_commit: str | None
    indexed_at: datetime | None


class SymbolOut(BaseModel):
    kind: SymbolKind
    name: str
    qualified_name: str
    path: str
    start_line: int
    end_line: int
    signature: str | None
    docstring: str | None


@router.get("")
def list_repositories(session: SessionDep) -> list[RepositoryOut]:
    repositories = session.scalars(select(Repository).order_by(Repository.name))
    return [RepositoryOut.model_validate(repository) for repository in repositories]


@router.get("/{repo_id}/symbols")
def list_symbols(
    repo_id: int,
    session: SessionDep,
    kind: SymbolKind | None = None,
    path: Annotated[str | None, Query(description="Only symbols of this file.")] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[SymbolOut]:
    """Symbols of a repository in file and line order."""
    if session.get(Repository, repo_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"repository {repo_id} not found")

    statement = (
        select(Symbol, File.path)
        .join(File, File.id == Symbol.file_id)
        .where(Symbol.repo_id == repo_id)
        .order_by(File.path, Symbol.start_line, Symbol.end_line.desc(), Symbol.id)
        .limit(limit)
        .offset(offset)
    )
    if kind is not None:
        statement = statement.where(Symbol.kind == kind)
    if path is not None:
        statement = statement.where(File.path == path)

    return [
        SymbolOut(
            kind=SymbolKind(symbol.kind),
            name=symbol.name,
            qualified_name=symbol.qualified_name,
            path=file_path,
            start_line=symbol.start_line,
            end_line=symbol.end_line,
            signature=symbol.signature,
            docstring=symbol.docstring,
        )
        for symbol, file_path in session.execute(statement)
    ]


class FileOut(BaseModel):
    path: str
    language: str
    # The file as it is on disk now, one entry per line.
    lines: list[str]


@router.get("/{repo_id}/file")
def read_file(
    repo_id: int,
    session: SessionDep,
    path: Annotated[str, Query(description="Path of an indexed file.")],
) -> FileOut:
    """The content of an indexed file, so a citation can be shown in its surroundings."""
    repository = session.get(Repository, repo_id)
    if repository is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"repository {repo_id} not found")
    # Only files the index knows are served: the path is looked up, never
    # joined to the checkout blindly, so nothing outside it can be read.
    file = session.scalar(select(File).where(File.repo_id == repo_id, File.path == path))
    if file is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{path} is not an indexed file")
    on_disk = Path(repository.root_path) / file.path
    if not on_disk.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{path} is no longer on disk")
    text = on_disk.read_text(encoding="utf-8", errors="replace")
    return FileOut(path=file.path, language=file.language, lines=source_lines(text))


class SyncIn(BaseModel):
    # Tag, branch or commit to index; the remote's default branch when omitted.
    ref: str | None = None
    # Rebuild everything instead of redoing only what changed.
    full: bool = False


class JobOut(BaseModel):
    job: str


class IndexRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    status: str
    from_commit: str | None
    to_commit: str | None
    files_added: int
    files_modified: int
    files_deleted: int
    chunks_embedded: int
    chunks_reused: int
    chunks_deleted: int
    seconds: float | None
    error: str | None
    started_at: datetime
    finished_at: datetime | None


@router.post("/{repo_id}/sync", status_code=status.HTTP_202_ACCEPTED)
def sync_repository(
    repo_id: int, session: SessionDep, queue: JobQueueDep, body: SyncIn | None = None
) -> JobOut:
    """Queue an update of the repository's index; a worker runs it."""
    if session.get(Repository, repo_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"repository {repo_id} not found")
    options = body or SyncIn()
    return JobOut(job=queue.enqueue_sync(repo_id, options.ref, full=options.full))


@router.get("/{repo_id}/runs")
def list_runs(
    repo_id: int,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[IndexRunOut]:
    """The repository's indexing runs, newest first."""
    if session.get(Repository, repo_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"repository {repo_id} not found")
    runs = session.scalars(
        select(IndexRun)
        .where(IndexRun.repo_id == repo_id)
        .order_by(IndexRun.id.desc())
        .limit(limit)
    )
    return [IndexRunOut.model_validate(run) for run in runs]
