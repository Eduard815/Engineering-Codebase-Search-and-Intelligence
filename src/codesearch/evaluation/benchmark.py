"""A benchmark: questions about one repository, each with the sources that answer it.

The file format is TOML:

    repository = "https://github.com/owner/project"
    ref = "1.2.3"                      # what to check out
    commit = "<full sha>"              # what the index must be at

    [[questions]]
    id = "concept-retries"
    category = "concept"
    question = "Where are failed connections retried?"
    expected = ["pkg.transport.Transport.connect"]

An expected source is the title a search result carries: the qualified name of
a symbol, or `path::Heading > Sub-heading` for a documentation section. Listing
several means any one of them answers the question.
"""

import tomllib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from codesearch.db.models import Chunk, Commit, File, Issue, Symbol
from codesearch.history.model import COMMIT_PREFIX, ISSUE_PREFIX, PULL_PREFIX

_PATH_SEPARATOR = "::"
_HISTORY_PREFIXES = (COMMIT_PREFIX, PULL_PREFIX, ISSUE_PREFIX)


class BenchmarkError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ExpectedSource:
    # None for history, which is identified by its reference alone.
    title: str | None
    # Only needed when the title alone is ambiguous, as documentation headings can be.
    path: str | None = None

    @classmethod
    def parse(cls, text: str) -> "ExpectedSource":
        if text.startswith(_HISTORY_PREFIXES):
            # `commit:<sha>`, `pull:<number>` or `issue:<number>`
            return cls(title=None, path=text)
        path, separator, title = text.partition(_PATH_SEPARATOR)
        return cls(title=title, path=path) if separator else cls(title=text)

    @property
    def is_history(self) -> bool:
        return self.title is None

    def matches(self, path: str, title: str) -> bool:
        return (self.title is None or title == self.title) and (
            self.path is None or path == self.path
        )

    def __str__(self) -> str:
        if self.title is None:
            return self.path or ""
        return f"{self.path}{_PATH_SEPARATOR}{self.title}" if self.path else self.title


@dataclass(frozen=True, slots=True)
class Question:
    id: str
    category: str
    question: str
    expected: tuple[ExpectedSource, ...]


@dataclass(frozen=True, slots=True)
class Benchmark:
    repository: str
    ref: str
    commit: str
    questions: tuple[Question, ...]


def load_benchmark(path: Path) -> Benchmark:
    with path.open("rb") as file:
        data = tomllib.load(file)

    try:
        questions = tuple(
            Question(
                id=item["id"],
                category=item["category"],
                question=item["question"],
                expected=tuple(ExpectedSource.parse(text) for text in item["expected"]),
            )
            for item in data["questions"]
        )
        benchmark = Benchmark(
            repository=data["repository"],
            ref=data["ref"],
            commit=data["commit"],
            questions=questions,
        )
    except KeyError as error:
        raise BenchmarkError(f"{path}: missing field {error}") from error

    duplicates = [id for id, count in Counter(q.id for q in questions).items() if count > 1]
    if duplicates:
        raise BenchmarkError(f"{path}: duplicate question ids: {', '.join(sorted(duplicates))}")
    without_sources = [q.id for q in questions if not q.expected]
    if without_sources:
        raise BenchmarkError(f"{path}: no expected source: {', '.join(without_sources)}")
    return benchmark


def unknown_sources(session: Session, repo_id: int, benchmark: Benchmark) -> list[str]:
    """Expected sources that exist nowhere in the index, as `question id: source`.

    A typo in an expected source would otherwise just look like a retrieval miss
    and quietly lower every score.
    """
    known: set[tuple[str, str]] = set()
    symbols = (
        select(File.path, Symbol.qualified_name)
        .join(File, File.id == Symbol.file_id)
        .where(Symbol.repo_id == repo_id)
    )
    chunks = (
        select(File.path, Chunk.title)
        .join(File, File.id == Chunk.file_id)
        .where(Chunk.repo_id == repo_id)
    )
    for statement in (symbols, chunks):
        known.update((path, title) for path, title in session.execute(statement))
    titles = {title for _, title in known}

    history = {
        f"{COMMIT_PREFIX}{sha}"
        for sha in session.scalars(select(Commit.sha).where(Commit.repo_id == repo_id))
    }
    for number, kind in session.execute(
        select(Issue.number, Issue.kind).where(Issue.repo_id == repo_id)
    ):
        history.add(f"{PULL_PREFIX if kind == 'pull' else ISSUE_PREFIX}{number}")

    def exists(source: ExpectedSource) -> bool:
        if source.is_history:
            return source.path in history
        if source.path is None:
            return source.title in titles
        return (source.path, source.title or "") in known

    return [
        f"{question.id}: {source}"
        for question in benchmark.questions
        for source in question.expected
        if not exists(source)
    ]
