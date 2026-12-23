"""Turn search results into the numbered sources a language model answers from."""

from collections.abc import Sequence
from dataclasses import dataclass

from codesearch.history.model import describe_reference
from codesearch.search.service import SearchResult


@dataclass(frozen=True, slots=True)
class Source:
    # What the model writes in brackets to cite it: [1], [2], ...
    number: int
    path: str
    start_line: int
    end_line: int
    kind: str
    title: str
    content: str

    @property
    def location(self) -> str:
        if self.start_line == 0:
            # A commit, pull request or issue: it has a reference, not lines.
            return describe_reference(self.path)
        return f"{self.path}:{self.start_line}-{self.end_line}"


def select_sources(results: Sequence[SearchResult], limit: int, max_chars: int) -> list[Source]:
    """The best results, in rank order, that fit the model's context.

    A result that does not fit is skipped rather than cut: half a function is
    worse context than a smaller, complete one further down the ranking. The
    first result is always kept, so there is never nothing to answer from.
    """
    sources: list[Source] = []
    seen: set[tuple[str, str]] = set()
    used = 0
    for result in results:
        if len(sources) == limit:
            break
        key = (result.path, result.title)
        if key in seen:  # another part of a symbol already included
            continue
        if sources and used + len(result.snippet) > max_chars:
            continue
        seen.add(key)
        used += len(result.snippet)
        sources.append(
            Source(
                number=len(sources) + 1,
                path=result.path,
                start_line=result.start_line,
                end_line=result.end_line,
                kind=result.kind,
                title=result.title,
                content=result.snippet,
            )
        )
    return sources
