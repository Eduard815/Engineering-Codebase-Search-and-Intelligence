from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict

from codesearch.answering.llm import LLMError
from codesearch.api.ask import SourceOut
from codesearch.api.deps import ChatModelDep, SessionDep
from codesearch.config import get_settings
from codesearch.db.models import Repository
from codesearch.graph.explain import explain_impact
from codesearch.graph.impact import DEFAULT_DEPTH, MAX_DEPTH, GraphSymbol
from codesearch.graph.store import find_symbols, load_graph
from codesearch.history.search import changed_together
from codesearch.telemetry import stage

router = APIRouter(tags=["graph"])


class GraphSymbolOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: str
    qualified_name: str
    path: str
    start_line: int
    end_line: int
    is_test: bool


class DependentOut(BaseModel):
    symbol: GraphSymbolOut
    # 1: depends on the target directly; 2: on something that does; and so on.
    distance: int
    # import, call, inherit, decorate or use.
    kind: str
    # What it depends on directly: the target, or an intermediate dependent.
    via: str
    # Where that dependency is written.
    path: str
    line: int
    # exact, import, override or name: the least sure link on the way back to
    # the target.
    confidence: str


class ExplanationOut(BaseModel):
    answer: str
    citations: list[SourceOut]
    rejected_citations: list[str]
    # The first paragraph of `answer` is always the summary taken from the graph.
    # True when sentences written by the model, and checked, follow it, one for
    # each direct dependent described; false when the model added nothing usable.
    by_model: bool


class CoChangeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    path: str
    # Commits that changed both files, out of `commits` that changed the target's file.
    together: int
    commits: int


class ImpactOut(BaseModel):
    target: GraphSymbolOut
    # Other symbols the name could have meant.
    alternatives: list[GraphSymbolOut]
    depth: int
    dependents: list[DependentOut]
    # From the commit history, not from the code: files that tend to change
    # in the same commits as the target's file.
    changed_together: list[CoChangeOut]
    explanation: ExplanationOut | None


def _symbol(symbol: GraphSymbol) -> GraphSymbolOut:
    return GraphSymbolOut.model_validate(symbol)


@router.get("/impact")
def impact(
    session: SessionDep,
    chat: ChatModelDep,
    repo_id: int,
    symbol: Annotated[str, Query(min_length=1, description="A name or qualified name.")],
    depth: Annotated[int, Query(ge=1, le=MAX_DEPTH)] = DEFAULT_DEPTH,
    explain: Annotated[
        bool, Query(description="Also have the language model say how it is used.")
    ] = False,
) -> ImpactOut:
    """What could be affected by changing a symbol: everything that depends on it."""
    if session.get(Repository, repo_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"repository {repo_id} not found")
    matches = find_symbols(session, repo_id, symbol)
    if not matches:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no symbol named {symbol!r}")

    with stage("graph"):
        graph = load_graph(session, repo_id)
        result = graph.impact(matches[0].id, depth)

    explanation = None
    if explain:
        settings = get_settings()
        try:
            answer = explain_impact(
                session,
                repo_id,
                result,
                chat,
                max_sources=settings.answer_max_sources,
                max_context_chars=settings.answer_max_context_chars,
            )
        except LLMError as error:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error)) from error
        explanation = ExplanationOut(
            answer=answer.text,
            citations=[SourceOut.model_validate(source) for source in answer.citations],
            rejected_citations=answer.rejected_citations,
            by_model=answer.by_model,
        )

    return ImpactOut(
        target=_symbol(result.target),
        alternatives=[_symbol(graph.symbol(match.id)) for match in matches[1:]],
        depth=depth,
        dependents=[
            DependentOut(
                symbol=_symbol(dependent.symbol),
                distance=dependent.distance,
                kind=dependent.kind,
                via=dependent.via.qualified_name,
                path=dependent.path,
                line=dependent.line,
                confidence=dependent.confidence,
            )
            for dependent in result.dependents
        ],
        changed_together=[
            CoChangeOut.model_validate(item)
            for item in changed_together(session, repo_id, result.target.path)
        ],
        explanation=explanation,
    )
