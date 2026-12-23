"""Render benchmark results as Markdown (to read) and as plain data (to compare runs)."""

from collections.abc import Sequence
from typing import Any

from codesearch.evaluation.benchmark import Benchmark
from codesearch.evaluation.metrics import Metrics
from codesearch.evaluation.runner import ModeReport

_SHOWN_RESULTS = 3


def _percent(value: float) -> str:
    return f"{value * 100:.1f}%"


def _overall_row(report: ModeReport, ks: Sequence[int]) -> str:
    metrics = report.overall
    cells = [report.mode, *(_percent(metrics.recall[k]) for k in ks), f"{metrics.mrr:.3f}"]
    cells.append(_percent(metrics.file_recall[max(ks)]))
    cells.append(f"{report.median_seconds * 1000:.0f} ms")
    return "| " + " | ".join(cells) + " |"


def _category_table(reports: Sequence[ModeReport], k: int) -> list[str]:
    lines = [
        f"## Recall@{k} by category",
        "",
        "| Category | Questions | " + " | ".join(report.mode for report in reports) + " |",
        "|---|---:|" + "---:|" * len(reports),
    ]
    for category in sorted({c for report in reports for c in report.by_category}):
        count = reports[0].by_category[category].questions
        cells = [_percent(report.by_category[category].recall[k]) for report in reports]
        lines.append(f"| {category} | {count} | " + " | ".join(cells) + " |")
    return lines


def render_markdown(
    benchmark: Benchmark, reports: Sequence[ModeReport], ks: Sequence[int], details: dict[str, str]
) -> str:
    """`details` are free-form facts about the run (model, date), shown as a list."""
    top = max(ks)
    lines = [
        f"# Retrieval benchmark: {benchmark.repository} @ {benchmark.ref}",
        "",
        f"- Commit: `{benchmark.commit}`",
        f"- Questions: {len(benchmark.questions)}",
        *(f"- {key}: {value}" for key, value in details.items()),
        "",
        "A question counts as answered at K when one of its expected sources (a specific",
        "function, class or documentation section) is among the first K results.",
        f"**File Recall@{top}** is the lenient version: a result from the right file is enough.",
        "MRR is the mean of 1/rank of the first expected source, 0 when it is missing.",
        "Time is the median for one query, end to end.",
        "",
        "## Overall",
        "",
        "| Mode | "
        + " | ".join(f"Recall@{k}" for k in ks)
        + f" | MRR | File Recall@{top} | Time |",
        "|---|" + "---:|" * (len(ks) + 3),
        *(_overall_row(report, ks) for report in reports),
        "",
        *_category_table(reports, min(ks)),
        "",
        *_category_table(reports, top),
    ]

    for report in reports:
        misses = [result for result in report.results if result.rank is None]
        lines += ["", f"## Misses: {report.mode} ({len(misses)} of {len(report.results)})", ""]
        if not misses:
            lines.append(f"Every question has an expected source in the top {top}.")
        for miss in misses:
            expected = ", ".join(f"`{source}`" for source in miss.question.expected)
            lines.append(f"- **{miss.question.id}**: {miss.question.question}")
            lines.append(f"  - expected: {expected}")
            shown = ", ".join(f"`{r.title}`" for r in miss.results[:_SHOWN_RESULTS])
            lines.append(f"  - got: {shown or 'no results'}")
    return "\n".join(lines) + "\n"


def to_data(
    benchmark: Benchmark, reports: Sequence[ModeReport], details: dict[str, str]
) -> dict[str, Any]:
    def metrics(value: Metrics) -> dict[str, Any]:
        return {
            "questions": value.questions,
            "recall": {str(k): v for k, v in value.recall.items()},
            "mrr": value.mrr,
            "file_recall": {str(k): v for k, v in value.file_recall.items()},
        }

    return {
        "repository": benchmark.repository,
        "ref": benchmark.ref,
        "commit": benchmark.commit,
        "details": details,
        "modes": {
            report.mode: {
                "median_seconds": round(report.median_seconds, 4),
                "overall": metrics(report.overall),
                "by_category": {c: metrics(m) for c, m in report.by_category.items()},
                "questions": {
                    result.question.id: {
                        "rank": result.rank,
                        "file_rank": result.file_rank,
                        "top": [
                            f"{r.path}:{r.start_line}-{r.end_line} {r.title}"
                            for r in result.results[:_SHOWN_RESULTS]
                        ],
                    }
                    for result in report.results
                },
            }
            for report in reports
        },
    }
