"""Turn a parsed source file into chunks that follow its structure.

Functions and methods become one chunk each. A class becomes an outline: its
header, docstring and attributes, with every method reduced to its signature.
The module becomes an outline of the same kind. Nothing is cut at an arbitrary
token count; only a definition too long to embed in one piece is split.
"""

from collections import Counter

from codesearch.chunking.model import Chunk, ChunkKind, Line, source_lines, split_lines
from codesearch.parsing.model import ParsedFile, ParsedSymbol, SymbolKind

_DEFINITION_KINDS = {SymbolKind.CLASS, SymbolKind.FUNCTION, SymbolKind.METHOD}
_CHUNK_KINDS = {
    SymbolKind.MODULE: ChunkKind.MODULE,
    SymbolKind.CLASS: ChunkKind.CLASS,
    SymbolKind.FUNCTION: ChunkKind.FUNCTION,
    SymbolKind.METHOD: ChunkKind.METHOD,
}


def chunk_code(parsed: ParsedFile, source: str) -> list[Chunk]:
    return _Chunker(parsed, source_lines(source)).run()


class _Chunker:
    def __init__(self, parsed: ParsedFile, lines: list[str]) -> None:
        self._parsed = parsed
        self._lines = lines
        self._definitions = [s for s in parsed.symbols if s.kind in _DEFINITION_KINDS]
        self._occurrences: Counter[tuple[ChunkKind, str]] = Counter()
        self._chunks: list[Chunk] = []

    def run(self) -> list[Chunk]:
        module = next(s for s in self._parsed.symbols if s.kind == SymbolKind.MODULE)
        self._container(module, enclosing=None)
        self._chunks.sort(key=lambda c: (c.start_line, c.end_line, c.title, c.part))
        return self._chunks

    def _children(self, container: ParsedSymbol) -> list[ParsedSymbol]:
        """Definitions written directly in the container's body."""
        return [
            s
            for s in self._definitions
            if s.parent == container.qualified_name
            and container.start_line <= s.start_line
            and s.end_line <= container.end_line
            and s is not container
        ]

    def _container(self, container: ParsedSymbol, enclosing: ParsedSymbol | None) -> None:
        """Emit the outline of a module or class, then the chunks of what it contains."""
        children = self._children(container)
        self._emit(container, self._outline(container, children), enclosing)
        for child in children:
            if child.kind == SymbolKind.CLASS:
                self._container(child, enclosing=container)
            else:
                # Anything defined inside a function stays part of that function's chunk.
                self._emit(child, self._verbatim(child.start_line, child.end_line), container)

    def _verbatim(self, start: int, end: int) -> list[Line]:
        last = min(end, len(self._lines))
        return [Line(n, n, self._lines[n - 1]) for n in range(start, last + 1)]

    def _outline(self, container: ParsedSymbol, children: list[ParsedSymbol]) -> list[Line]:
        starts = {child.start_line: child for child in children}
        outline: list[Line] = []
        number = container.start_line
        last = min(container.end_line, len(self._lines))
        while number <= last:
            text = self._lines[number - 1]
            child = starts.get(number)
            if child is not None:
                indent = text[: len(text) - len(text.lstrip())]
                elided = f"{indent}{child.signature}: ..."
                outline.append(Line(child.start_line, child.end_line, elided))
                number = child.end_line + 1
                continue
            # Eliding bodies leaves runs of blank lines behind; keep one.
            if text.strip() or (outline and outline[-1].text.strip()):
                outline.append(Line(number, number, text))
            number += 1
        while outline and not outline[-1].text.strip():
            outline.pop()
        return outline

    def _emit(
        self, symbol: ParsedSymbol, lines: list[Line], enclosing: ParsedSymbol | None
    ) -> None:
        if not any(line.text.strip() for line in lines):
            return  # e.g. an empty __init__.py
        kind = _CHUNK_KINDS[symbol.kind]
        occurrence = self._occurrences[(kind, symbol.qualified_name)]
        self._occurrences[(kind, symbol.qualified_name)] += 1

        parts = split_lines(lines)
        for index, part in enumerate(parts):
            content = "\n".join(line.text for line in part)
            header = self._header(symbol, kind, enclosing, index, len(parts))
            # An outline stands for the whole symbol, so a citation covers all of it.
            whole = len(parts) == 1 and kind in (ChunkKind.MODULE, ChunkKind.CLASS)
            self._chunks.append(
                Chunk(
                    kind=kind,
                    path=self._parsed.path,
                    title=symbol.qualified_name,
                    start_line=symbol.start_line if whole else part[0].start,
                    end_line=symbol.end_line if whole else part[-1].end,
                    content=content,
                    text=f"{header}\n{content}",
                    occurrence=occurrence,
                    part=index,
                )
            )

    def _header(
        self,
        symbol: ParsedSymbol,
        kind: ChunkKind,
        enclosing: ParsedSymbol | None,
        part: int,
        parts: int,
    ) -> str:
        """Where the code lives, for the embedding: a bare function body says little alone."""
        header = [f"# {self._parsed.path}", f"# {kind} {symbol.qualified_name}"]
        if enclosing is not None:
            described = enclosing.signature or f"module {enclosing.qualified_name}"
            summary = (enclosing.docstring or "").split("\n", 1)[0].strip()
            header.append(f"# in {described}" + (f": {summary}" if summary else ""))
        if parts > 1:
            header.append(f"# part {part + 1} of {parts}")
        return "\n".join(header)
