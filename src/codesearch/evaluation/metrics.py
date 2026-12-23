"""Retrieval metrics. Pure functions over ranks, so they are easy to check by hand."""

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Metrics:
    questions: int
    # Recall@K: share of questions with an expected source among the first K results.
    recall: dict[int, float]
    # Mean reciprocal rank of the first expected source; a miss contributes 0.
    mrr: float
    # Same as Recall@K, but a result counts as soon as it is in the right file.
    file_recall: dict[int, float]


def first_match(matches: Sequence[bool]) -> int | None:
    """1-based rank of the first matching result, or None when nothing matched."""
    for rank, matched in enumerate(matches, start=1):
        if matched:
            return rank
    return None


def summarise(
    ranks: Sequence[int | None], file_ranks: Sequence[int | None], ks: Sequence[int]
) -> Metrics:
    """Aggregate per-question ranks (None = not found) into the reported numbers."""
    total = len(ranks)
    if total == 0:
        return Metrics(0, dict.fromkeys(ks, 0.0), 0.0, dict.fromkeys(ks, 0.0))

    def recall_at(values: Sequence[int | None], k: int) -> float:
        return sum(1 for rank in values if rank is not None and rank <= k) / total

    return Metrics(
        questions=total,
        recall={k: recall_at(ranks, k) for k in ks},
        mrr=sum(1 / rank for rank in ranks if rank is not None) / total,
        file_recall={k: recall_at(file_ranks, k) for k in ks},
    )
