"""Measure the answers, not just the retrieval: does the model cite the right code?"""

import statistics
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from codesearch.answering.llm import LLMError
from codesearch.answering.service import Answer
from codesearch.evaluation.benchmark import Benchmark, Question

Asker = Callable[[str], Answer]

# This many failed model calls in a row mean the model is down, not slow.
MAX_CONSECUTIVE_FAILURES = 3


@dataclass(frozen=True, slots=True)
class AnswerResult:
    question: Question
    answer: Answer
    seconds: float
    # Set when the model call failed (timeout, server error); the answer is then empty.
    error: str | None = None

    @property
    def cites_expected(self) -> bool:
        """The answer cites at least one of the sources known to answer the question."""
        return any(
            expected.matches(source.path, source.title)
            for source in self.answer.citations
            for expected in self.question.expected
        )

    @property
    def shown_expected(self) -> bool:
        """An expected source was among those given to the model: could it have cited it?"""
        return any(
            expected.matches(source.path, source.title)
            for source in self.answer.sources
            for expected in self.question.expected
        )


@dataclass(frozen=True, slots=True)
class AnswerMetrics:
    questions: int
    # Share of questions whose answer cites an expected source.
    citation_accuracy: float
    # Share of questions where an expected source was shown to the model: the
    # most citation accuracy could be, given what retrieval found.
    retrieval_ceiling: float
    # Share of questions the model declined to answer.
    abstention_rate: float
    # Of all citations the model wrote, the share that matched no source it was
    # given and were therefore removed.
    rejected_citation_rate: float
    # Questions for which the model call itself failed. They count as wrong.
    failed: int
    median_seconds: float


def run(benchmark: Benchmark, ask: Asker) -> list[AnswerResult]:
    """Answer every question. One failed call is recorded and the run goes on;
    several in a row abort it, since the model is evidently unreachable."""
    results: list[AnswerResult] = []
    consecutive_failures = 0
    for question in benchmark.questions:
        started = time.perf_counter()
        error: str | None = None
        try:
            answer = ask(question.question)
            consecutive_failures = 0
        except LLMError as exc:
            consecutive_failures += 1
            if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                raise
            answer = Answer(question.question, "", [], [], [], abstained=False)
            error = str(exc)
        results.append(AnswerResult(question, answer, time.perf_counter() - started, error))
    return results


def summarise(results: Sequence[AnswerResult]) -> AnswerMetrics:
    total = len(results)
    if total == 0:
        return AnswerMetrics(0, 0.0, 0.0, 0.0, 0.0, 0, 0.0)
    accepted = sum(len(r.answer.citations) for r in results)
    rejected = sum(len(r.answer.rejected_citations) for r in results)
    written = accepted + rejected
    return AnswerMetrics(
        questions=total,
        citation_accuracy=sum(r.cites_expected for r in results) / total,
        retrieval_ceiling=sum(r.shown_expected for r in results) / total,
        abstention_rate=sum(r.answer.abstained for r in results) / total,
        rejected_citation_rate=rejected / written if written else 0.0,
        failed=sum(r.error is not None for r in results),
        median_seconds=statistics.median(r.seconds for r in results),
    )


def by_category(results: Sequence[AnswerResult]) -> dict[str, AnswerMetrics]:
    categories = sorted({r.question.category for r in results})
    return {c: summarise([r for r in results if r.question.category == c]) for c in categories}


def _percent(value: float) -> str:
    return f"{value * 100:.1f}%"


def _row(label: str, metrics: AnswerMetrics) -> str:
    cells = [
        label,
        str(metrics.questions),
        _percent(metrics.citation_accuracy),
        _percent(metrics.retrieval_ceiling),
        _percent(metrics.abstention_rate),
        _percent(metrics.rejected_citation_rate),
        str(metrics.failed),
        f"{metrics.median_seconds:.1f} s",
    ]
    return "| " + " | ".join(cells) + " |"


def _reason(result: AnswerResult) -> str:
    if result.error is not None:
        return "the model call failed"
    if result.answer.abstained:
        return "abstained"
    if not result.shown_expected:
        return "the expected source was not retrieved"
    return "the expected source was shown but not cited"


def render_markdown(
    benchmark: Benchmark, results: Sequence[AnswerResult], details: dict[str, str]
) -> str:
    lines = [
        f"# Answer benchmark: {benchmark.repository} @ {benchmark.ref}",
        "",
        f"- Commit: `{benchmark.commit}`",
        *(f"- {key}: {value}" for key, value in details.items()),
        "",
        "**Citation accuracy**: the answer cites at least one source known to answer the",
        "question. **Shown** is how often such a source was among those given to the model,",
        "the most citation accuracy could be. **Abstained**: the model said the sources do",
        "not contain the answer. **Rejected citations**: citations the model wrote that",
        "matched no source it was given; the validator removes them from the answer.",
        "**Failed**: the model call itself failed. Time is the median for one answer.",
        "",
        "| | Questions | Citation accuracy | Shown | Abstained | Rejected citations "
        "| Failed | Time |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
        _row("**All**", summarise(results)),
        *(_row(category, metrics) for category, metrics in by_category(results).items()),
    ]

    wrong = [r for r in results if not r.cites_expected]
    lines += ["", f"## Answers that do not cite an expected source ({len(wrong)})", ""]
    for result in wrong:
        answer = result.answer
        expected = ", ".join(f"`{source}`" for source in result.question.expected)
        cited = ", ".join(f"`{source.title}`" for source in answer.citations) or "nothing"
        text = result.error if result.error is not None else " ".join(answer.text.split())
        lines += [
            f"- **{result.question.id}** ({_reason(result)}): {result.question.question}",
            f"  - expected: {expected}",
            f"  - cited: {cited}",
            f"  - answer: {text[:300]}",
        ]
    return "\n".join(lines) + "\n"


def to_data(
    benchmark: Benchmark, results: Sequence[AnswerResult], details: dict[str, str]
) -> dict[str, Any]:
    def metrics(value: AnswerMetrics) -> dict[str, Any]:
        return {
            "questions": value.questions,
            "citation_accuracy": value.citation_accuracy,
            "retrieval_ceiling": value.retrieval_ceiling,
            "abstention_rate": value.abstention_rate,
            "rejected_citation_rate": value.rejected_citation_rate,
            "failed": value.failed,
            "median_seconds": round(value.median_seconds, 2),
        }

    return {
        "repository": benchmark.repository,
        "ref": benchmark.ref,
        "commit": benchmark.commit,
        "details": details,
        "overall": metrics(summarise(results)),
        "by_category": {c: metrics(m) for c, m in by_category(results).items()},
        "answers": {
            r.question.id: {
                "question": r.question.question,
                "answer": r.answer.text,
                "error": r.error,
                "cites_expected": r.cites_expected,
                "shown_expected": r.shown_expected,
                "abstained": r.answer.abstained,
                "cited": [f"{s.location} {s.title}" for s in r.answer.citations],
                "rejected": r.answer.rejected_citations,
                "seconds": round(r.seconds, 2),
            }
            for r in results
        },
    }
