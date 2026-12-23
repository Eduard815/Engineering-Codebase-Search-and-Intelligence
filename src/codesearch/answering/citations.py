"""Check every citation in a model's answer against the sources it was given.

A citation is accepted only if it points at one of those sources. Anything
else is removed from the text and reported: showing a file and line the system
cannot back is worse than showing none.
"""

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from codesearch.answering.context import Source
from codesearch.answering.prompt import NOT_FOUND

# [1], [2, 3], [ 4 ]; but not an index in quoted code such as `parts[1]` or `f()[0]`.
_NUMBERED = re.compile(r"(?<![\w)])\[\s*(\d+(?:\s*,\s*\d+)*)\s*\]")
# path/to/file.py:12 or path/to/file.py:12-30, as models sometimes write on their own.
_LOCATION = re.compile(r"(?<![\w./-])((?:[\w.-]+/)*[\w.-]+\.[A-Za-z0-9]+):(\d+)(?:-(\d+))?")

REMOVED = "(unverified reference removed)"


@dataclass(frozen=True, slots=True)
class CheckedAnswer:
    # The answer with every unverifiable citation taken out.
    text: str
    # Sources the answer cites, in order of first mention.
    cited: list[Source]
    # Citations the model wrote that match no source it was given, as written.
    rejected: list[str]
    # The model said the sources do not contain the answer.
    abstained: bool


def check_citations(
    answer: str, sources: Sequence[Source], known_locations: Collection[tuple[str, int]] = ()
) -> CheckedAnswer:
    """`known_locations` are (path, line) pairs the system itself established and told the
    model, such as the call sites found by static analysis. Written in the answer they are
    left alone: they are not citations of a source, and they are not inventions either.
    """
    by_number = {source.number: source for source in sources}
    cited: dict[int, Source] = {}
    rejected: list[str] = []

    def numbered(match: re.Match[str]) -> str:
        kept = []
        for number in (int(part) for part in match.group(1).split(",")):
            if number in by_number:
                cited.setdefault(number, by_number[number])
                kept.append(number)
            else:
                rejected.append(f"[{number}]")
        return "".join(f"[{number}]" for number in kept)

    def location(match: re.Match[str]) -> str:
        path, start = match.group(1), int(match.group(2))
        end = int(match.group(3)) if match.group(3) else start
        for source in sources:
            if source.path == path and source.start_line <= start and end <= source.end_line:
                cited.setdefault(source.number, source)
                return match.group()
        if start == end and (path, start) in known_locations:
            return match.group()
        rejected.append(match.group())
        return REMOVED

    text = _LOCATION.sub(location, _NUMBERED.sub(numbered, answer))
    # Removing a citation can leave a gap before punctuation or a doubled space.
    text = re.sub(r"[ \t]+([.,;:])", r"\1", re.sub(r"[ \t]{2,}", " ", text)).strip()

    # An answer that cites sources and then adds that part of the question is
    # not covered is a partial answer, not an abstention.
    abstained = not cited and NOT_FOUND.rstrip(".").lower() in answer.lower()
    return CheckedAnswer(
        text=text, cited=list(cited.values()), rejected=rejected, abstained=abstained
    )
