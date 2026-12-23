from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict

from codesearch.api.deps import EmbedderDep, HistoryStoreDep, RerankerDep, SessionDep
from codesearch.db.models import File, Repository
from codesearch.graph.store import find_symbols
from codesearch.history.model import describe_reference, reference_url
from codesearch.history.search import search_history, symbol_history

router = APIRouter(prefix="/history", tags=["history"])


class HistoryResultOut(BaseModel):
    # commit, pull or issue
    kind: str
    # "commit 26d48e0634e6", "pull request #3445", "issue #1234"
    reference: str
    title: str
    url: str | None
    score: float
    snippet: str


class HistoryEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    sha: str
    author: str
    authored_at: datetime
    subject: str
    pull_number: int | None
    url: str | None


class SymbolHistoryOut(BaseModel):
    qualified_name: str
    path: str
    start_line: int
    end_line: int
    # Commits that changed the code now on those lines, newest first.
    commits: list[HistoryEntryOut]


def _repository(session: SessionDep, repo_id: int) -> Repository:
    repository = session.get(Repository, repo_id)
    if repository is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"repository {repo_id} not found")
    return repository


@router.get("/search")
def search(
    session: SessionDep,
    store: HistoryStoreDep,
    embedder: EmbedderDep,
    reranker: RerankerDep,
    repo_id: int,
    q: Annotated[str, Query(min_length=1)],
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> list[HistoryResultOut]:
    """Search commits, pull requests and issues."""
    repository = _repository(session, repo_id)
    results = search_history(store, embedder, reranker, repo_id, q, limit)
    return [
        HistoryResultOut(
            kind=result.kind,
            reference=describe_reference(result.path),
            title=result.title,
            url=reference_url(repository.source, result.path),
            score=result.score,
            snippet=result.snippet,
        )
        for result in results
    ]


@router.get("/symbol")
def history_of_symbol(
    session: SessionDep,
    repo_id: int,
    symbol: Annotated[str, Query(min_length=1, description="A name or qualified name.")],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> SymbolHistoryOut:
    """The commits that changed a function or class, followed back through its history."""
    repository = _repository(session, repo_id)
    matches = find_symbols(session, repo_id, symbol, limit=1)
    if not matches:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no symbol named {symbol!r}")
    found = matches[0]
    file = session.get(File, found.file_id)
    assert file is not None
    commits = symbol_history(
        session, repository, file.path, found.start_line, found.end_line, limit
    )
    return SymbolHistoryOut(
        qualified_name=found.qualified_name,
        path=file.path,
        start_line=found.start_line,
        end_line=found.end_line,
        commits=[HistoryEntryOut.model_validate(commit) for commit in commits],
    )
