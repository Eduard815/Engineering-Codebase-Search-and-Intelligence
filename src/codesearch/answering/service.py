"""Answer a question about a repository: retrieve, ask the model, check its citations."""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy.orm import Session

from codesearch.answering.citations import check_citations
from codesearch.answering.context import Source, select_sources
from codesearch.answering.llm import ChatModel
from codesearch.answering.prompt import (
    NOT_FOUND,
    SYSTEM_PROMPT,
    build_retry_prompt,
    build_user_prompt,
)
from codesearch.search.engine import SearchEngine
from codesearch.search.query import QueryKind, analyse
from codesearch.search.service import SearchMode, SearchResult
from codesearch.telemetry import stage


@dataclass(frozen=True, slots=True)
class Answer:
    question: str
    # The model's answer, with citations as [n]; unverifiable ones removed.
    text: str
    # The sources the answer cites: where to look in the code.
    citations: list[Source]
    # Everything the model was shown, cited or not.
    sources: list[Source]
    # Citations the model wrote that matched no source, as written.
    rejected_citations: list[str]
    # The model said the sources do not contain the answer.
    abstained: bool
    # False when all of the text comes from the dependency graph: for a question
    # about dependents, when the model added nothing usable to the graph's summary.
    by_model: bool = True

    @property
    def grounded(self) -> bool:
        """The answer makes a claim and backs it with at least one checked source."""
        return not self.abstained and bool(self.citations)


class AnswerService:
    def __init__(
        self, engine: SearchEngine, chat: ChatModel, *, max_sources: int, max_context_chars: int
    ) -> None:
        self._engine = engine
        self._chat = chat
        self._max_sources = max_sources
        self._max_context_chars = max_context_chars

    def ask(self, session: Session, repo_id: int, question: str) -> Answer:
        # Twice as many results as sources: some will not fit the context budget.
        results = self._engine.search(
            session, repo_id, question, SearchMode.HYBRID, self._max_sources * 2
        )
        return self.answer_from(question, results)

    def answer_from(self, question: str, results: Sequence[SearchResult]) -> Answer:
        """Answer from search results already in hand, wherever they were searched."""
        sources = select_sources(results, self._max_sources, self._max_context_chars)
        if not sources:
            return Answer(question, NOT_FOUND, [], [], [], abstained=True)

        # A bare name is searched as typed, but put to the model as a question:
        # asked to "answer" a single word, a small model tends to give up.
        asked = question
        if analyse(question).kind == QueryKind.IDENTIFIER:
            asked = f"What is `{question.strip().strip('`')}` and what does it do?"
        with stage("llm", sources=len(sources)):
            reply = self._chat.complete(SYSTEM_PROMPT, build_user_prompt(asked, sources))
        checked = check_citations(reply, sources)
        if not checked.cited and not checked.abstained:
            # An answer nobody can verify: ask once more for the citations. The
            # second attempt is used only if it actually cites something.
            with stage("llm", sources=len(sources), retry=True):
                retry = self._chat.complete(
                    SYSTEM_PROMPT, build_retry_prompt(asked, sources, reply)
                )
            rechecked = check_citations(retry, sources)
            if rechecked.cited:
                checked = rechecked
        return Answer(
            question=question,
            text=checked.text,
            citations=checked.cited,
            sources=sources,
            rejected_citations=checked.rejected,
            abstained=checked.abstained,
        )
