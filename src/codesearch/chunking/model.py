import hashlib
import uuid
from dataclasses import dataclass
from enum import StrEnum

# Chunks larger than this are split at line boundaries. Roughly 1,000 tokens:
# long enough for almost every function, short enough to embed quickly.
MAX_CHUNK_CHARS = 4000
# Lines repeated at the start of the next part, so a split does not cut context.
SPLIT_OVERLAP_LINES = 3

_ID_NAMESPACE = uuid.UUID("6f1d3c0a-6f0b-4f0e-9a51-0d7f2a0c9b11")


class ChunkKind(StrEnum):
    FUNCTION = "function"
    METHOD = "method"
    CLASS = "class"
    MODULE = "module"
    DOC = "doc"
    # History, kept in a collection of its own: see codesearch.history.
    COMMIT = "commit"
    PULL = "pull"
    ISSUE = "issue"


@dataclass(frozen=True, slots=True)
class Chunk:
    kind: ChunkKind
    path: str
    # Qualified symbol name for code, heading trail ("Guide > Install") for docs.
    title: str
    # 1-based, inclusive: the lines a citation of this chunk points at.
    start_line: int
    end_line: int
    # What a reader is shown. Source lines; in class and module outlines the
    # bodies of nested definitions are elided, since those have chunks of their own.
    content: str
    # What gets embedded and keyword-indexed: a context header plus the content.
    text: str
    # Distinguishes definitions that share a qualified name (overloads, redefinitions).
    occurrence: int = 0
    # Position when one symbol or section had to be split.
    part: int = 0

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


def chunk_id(repo_id: int, chunk: Chunk) -> uuid.UUID:
    """Stable identity of a chunk: it survives edits and moves within the file.

    Line numbers and content are deliberately left out, so re-indexing a changed
    function overwrites its old vector instead of leaving an orphan behind.
    """
    key = f"{repo_id}\n{chunk.path}\n{chunk.kind}\n{chunk.title}\n{chunk.occurrence}\n{chunk.part}"
    return uuid.uuid5(_ID_NAMESPACE, key)


@dataclass(frozen=True, slots=True)
class Line:
    """One line of chunk content and the source lines it stands for."""

    start: int
    end: int
    text: str


def split_lines(lines: list[Line], max_chars: int = MAX_CHUNK_CHARS) -> list[list[Line]]:
    """Cut into consecutive parts of at most `max_chars`, overlapping by a few lines."""
    parts: list[list[Line]] = []
    current: list[Line] = []
    size = 0
    for line in lines:
        length = len(line.text) + 1
        if current and size + length > max_chars:
            parts.append(current)
            overlap = current[-SPLIT_OVERLAP_LINES:]
            # An overlap that alone fills the budget would stop the split from advancing.
            if sum(len(item.text) + 1 for item in overlap) + length > max_chars:
                overlap = []
            current = list(overlap)
            size = sum(len(item.text) + 1 for item in current)
        current.append(line)
        size += length
    if current:
        parts.append(current)
    return parts


def source_lines(source: str) -> list[str]:
    """Lines numbered the way the parser numbers them: split on "\\n" only.

    `str.splitlines` also breaks on form feeds and other separators that
    Tree-sitter does not count as line ends, which would shift every line
    number after the first such character.
    """
    lines = source.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [line.removesuffix("\r") for line in lines]
