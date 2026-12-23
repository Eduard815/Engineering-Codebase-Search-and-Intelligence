"""Split a Markdown document into one chunk per section."""

import re
from collections import Counter

from codesearch.chunking.model import Chunk, ChunkKind, Line, source_lines, split_lines

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_FENCE = re.compile(r"^\s*(```|~~~)")


def chunk_markdown(path: str, source: str) -> list[Chunk]:
    # (heading trail, lines of the section including its heading line)
    sections: list[tuple[list[str], list[Line]]] = [([], [])]
    trail: list[tuple[int, str]] = []
    in_fence = False
    for number, text in enumerate(source_lines(source), start=1):
        if _FENCE.match(text):
            in_fence = not in_fence
        heading = None if in_fence else _HEADING.match(text)
        if heading is not None:
            level = len(heading.group(1))
            while trail and trail[-1][0] >= level:
                trail.pop()
            trail.append((level, heading.group(2)))
            sections.append(([title for _, title in trail], []))
        sections[-1][1].append(Line(number, number, text))

    chunks: list[Chunk] = []
    occurrences: Counter[str] = Counter()
    for titles, section in sections:
        body = section[1:] if titles else section
        if not any(line.text.strip() for line in body):
            continue  # a heading followed directly by a sub-heading, or leading blank lines
        while not section[-1].text.strip():
            section.pop()
        title = " > ".join(titles) or path
        occurrence = occurrences[title]
        occurrences[title] += 1
        parts = split_lines(section)
        for index, part in enumerate(parts):
            content = "\n".join(line.text for line in part)
            header = f"Document: {path}\nSection: {title}"
            if len(parts) > 1:
                header += f"\nPart {index + 1} of {len(parts)}"
            chunks.append(
                Chunk(
                    kind=ChunkKind.DOC,
                    path=path,
                    title=title,
                    start_line=part[0].start,
                    end_line=part[-1].end,
                    content=content,
                    text=f"{header}\n\n{content}",
                    occurrence=occurrence,
                    part=index,
                )
            )
    return chunks
