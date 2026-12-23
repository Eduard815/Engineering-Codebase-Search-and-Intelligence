from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from codesearch.answering.context import Source
from codesearch.answering.llm import LLMError
from codesearch.api.deps import QuestionRouterDep, SessionDep
from codesearch.db.models import Repository
from codesearch.history.model import reference_url

router = APIRouter(tags=["answers"])


class AskIn(BaseModel):
    repo_id: int
    question: str = Field(min_length=1, max_length=2000)


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # The number the answer text uses for this source: [1], [2], ...
    number: int
    path: str
    start_line: int
    end_line: int
    kind: str
    title: str
    # For a commit, pull request or issue: where to read it. None for code.
    url: str | None = None
    # The text the model was shown: the code, or the commit or discussion.
    content: str


def source_out(source: Source, repository: Repository) -> SourceOut:
    out = SourceOut.model_validate(source)
    if source.start_line == 0:
        out.url = reference_url(repository.source, source.path)
    return out


class AnswerOut(BaseModel):
    answer: str
    # False when the model abstained or cited nothing that could be checked.
    grounded: bool
    abstained: bool
    # The sources the answer cites.
    citations: list[SourceOut]
    # Everything the model was shown, cited or not.
    sources: list[SourceOut]
    # Citations the model wrote that matched no source; removed from the answer.
    rejected_citations: list[str]
    # False when the whole answer is the dependency graph's summary: a question
    # about dependents to which the model added nothing usable.
    by_model: bool


@router.post("/ask")
def ask(body: AskIn, session: SessionDep, answers: QuestionRouterDep) -> AnswerOut:
    """Answer a question about a repository, citing the code the answer comes from."""
    repository = session.get(Repository, body.repo_id)
    if repository is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"repository {body.repo_id} not found")
    try:
        answer = answers.ask(session, body.repo_id, body.question)
    except LLMError as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error)) from error

    return AnswerOut(
        answer=answer.text,
        grounded=answer.grounded,
        abstained=answer.abstained,
        citations=[source_out(source, repository) for source in answer.citations],
        sources=[source_out(source, repository) for source in answer.sources],
        rejected_citations=answer.rejected_citations,
        by_model=answer.by_model,
    )
