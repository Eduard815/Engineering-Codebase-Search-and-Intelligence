"""Run every benchmark question through each search mode and score the results."""

import statistics
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from codesearch.db.models import Chunk, File, Symbol
from codesearch.evaluation.benchmark import Benchmark, Question
from codesearch.evaluation.metrics import Metrics, first_match, summarise
from codesearch.search.service import SearchResult

# (query, limit) -> ranked results
Searcher = Callable[[str, int], list[SearchResult]]

DEFAULT_KS = (1, 5, 10)


@dataclass(frozen=True, slots=True)
class QuestionResult:
    question: Question
    # 1-based rank of the first expected source, None if it is not in the results.
    rank: int | None
    # 1-based rank of the first result from a file that holds an expected source.
    file_rank: int | None
    results: list[SearchResult]


@dataclass(frozen=True, slots=True)
class ModeReport:
    mode: str
    # Time one query takes, end to end.
    median_seconds: float
    overall: Metrics
    by_category: dict[str, Metrics]
    results: list[QuestionResult]


def expected_paths(session: Session, repo_id: int, benchmark: Benchmark) -> dict[str, set[str]]:
    """For each question id, the files its expected sources live in."""
    locations: dict[str, set[str]] = {}
    symbols = (
        select(Symbol.qualified_name, File.path)
        .join(File, File.id == Symbol.file_id)
        .where(Symbol.repo_id == repo_id)
    )
    chunks = (
        select(Chunk.title, File.path)
        .join(File, File.id == Chunk.file_id)
        .where(Chunk.repo_id == repo_id)
    )
    for statement in (symbols, chunks):
        for title, path in session.execute(statement):
            locations.setdefault(title, set()).add(path)

    return {
        question.id: {
            path
            for source in question.expected
            for path in ([source.path] if source.path else locations.get(source.title or "", ()))
        }
        for question in benchmark.questions
    }


def evaluate(
    benchmark: Benchmark,
    searchers: Mapping[str, Searcher],
    paths: Mapping[str, set[str]],
    ks: Sequence[int] = DEFAULT_KS,
) -> list[ModeReport]:
    limit = max(ks)
    reports = []
    for mode, search in searchers.items():
        results = []
        seconds = []
        for question in benchmark.questions:
            started = time.perf_counter()
            found = search(question.question, limit)
            seconds.append(time.perf_counter() - started)
            results.append(_score(question, found, paths[question.id]))
        categories = sorted({result.question.category for result in results})
        reports.append(
            ModeReport(
                mode=mode,
                # The median: the first query of a mode pays for loading its model.
                median_seconds=statistics.median(seconds) if seconds else 0.0,
                overall=_summarise(results, ks),
                by_category={
                    category: _summarise(
                        [r for r in results if r.question.category == category], ks
                    )
                    for category in categories
                },
                results=results,
            )
        )
    return reports


def _score(question: Question, results: list[SearchResult], paths: set[str]) -> QuestionResult:
    return QuestionResult(
        question=question,
        rank=first_match(
            [any(s.matches(r.path, r.title) for s in question.expected) for r in results]
        ),
        file_rank=first_match([r.path in paths for r in results]),
        results=results,
    )


def _summarise(results: Sequence[QuestionResult], ks: Sequence[int]) -> Metrics:
    return summarise([r.rank for r in results], [r.file_rank for r in results], ks)
