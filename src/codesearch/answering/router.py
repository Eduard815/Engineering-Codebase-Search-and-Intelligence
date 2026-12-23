"""Send each question to the part of the system that can answer it."""

import re
from collections.abc import Callable

from sqlalchemy.orm import Session

from codesearch.answering.llm import ChatModel
from codesearch.answering.service import Answer, AnswerService
from codesearch.graph.explain import answer_about_dependents
from codesearch.search.service import SearchResult

# (repository id, question, limit) -> commits, pull requests and issues
HistorySearch = Callable[[int, str, int], list[SearchResult]]

# Questions about how the code came to be as it is, rather than about what it does.
_ABOUT_HISTORY = re.compile(
    r"\b(why (was|were)|when (was|were|did)|who (changed|added|removed|wrote|introduced|fixed)"
    r"|which (commit|pr|pull request|release|version)|what changed|changelog|history of"
    r"|commits?|pull requests?|prs?|issues?|bug reports?|regression"
    r"|(introduced|added|removed|deprecated|dropped|fixed) in)\b",
    re.IGNORECASE,
)


def is_about_history(question: str) -> bool:
    return _ABOUT_HISTORY.search(question) is not None


class QuestionRouter:
    """Three kinds of question, three places to look.

    What depends on a symbol is answered from the dependency graph, which knows
    callers no text search would connect. Why or when something changed is
    answered from commits, pull requests and issues. Everything else is
    answered from the code and its documentation.
    """

    def __init__(
        self,
        answers: AnswerService,
        chat: ChatModel,
        *,
        max_sources: int,
        max_context_chars: int,
        history: HistorySearch | None = None,
    ) -> None:
        self._answers = answers
        self._chat = chat
        self._max_sources = max_sources
        self._max_context_chars = max_context_chars
        self._history = history

    def ask(self, session: Session, repo_id: int, question: str) -> Answer:
        from_graph = answer_about_dependents(
            session,
            repo_id,
            question,
            self._chat,
            max_sources=self._max_sources,
            max_context_chars=self._max_context_chars,
        )
        if from_graph is not None:
            return from_graph

        if self._history is not None and is_about_history(question):
            found = self._history(repo_id, question, self._max_sources * 2)
            if found:  # no history indexed for this repository: fall through to the code
                return self._answers.answer_from(question, found)

        return self._answers.ask(session, repo_id, question)
