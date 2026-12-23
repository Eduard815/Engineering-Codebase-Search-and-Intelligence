from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict

from codesearch.api.deps import SearchEngineDep, SessionDep
from codesearch.db.models import Repository
from codesearch.search.service import SearchMode

router = APIRouter(tags=["search"])


class SearchResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    path: str
    start_line: int
    end_line: int
    kind: str
    title: str
    score: float
    snippet: str


@router.get("/search")
def search(
    session: SessionDep,
    engine: SearchEngineDep,
    repo_id: int,
    q: Annotated[str, Query(min_length=1, description="A symbol name or a question.")],
    mode: SearchMode = SearchMode.HYBRID,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
    rerank: Annotated[
        bool, Query(description="Hybrid mode only: reorder the fused results with the reranker.")
    ] = True,
) -> list[SearchResultOut]:
    """Search one repository. Every result points at a file and a line range."""
    if session.get(Repository, repo_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"repository {repo_id} not found")

    results = engine.search(session, repo_id, q, mode, limit, rerank=rerank)
    return [SearchResultOut.model_validate(result) for result in results]
