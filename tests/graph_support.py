"""Build dependency graphs for tests straight from source text, without a database."""

from dataclasses import dataclass
from pathlib import Path
from textwrap import dedent

import networkx as nx

from codesearch.graph.impact import DependencyGraph, GraphSymbol
from codesearch.graph.model import (
    BindingRow,
    FileRow,
    ImportRow,
    ReferenceRow,
    ResolvedEdge,
    SymbolRow,
)
from codesearch.graph.resolver import resolve
from codesearch.ingest.files import PYTHON, detect_language, python_module_name
from codesearch.parsing.python import parse_python


@dataclass
class Resolved:
    files: list[FileRow]
    symbols: list[SymbolRow]
    edges: list[ResolvedEdge]

    def id_of(self, qualified_name: str) -> int:
        matches = [s.id for s in self.symbols if s.qualified_name == qualified_name]
        assert matches, f"no symbol {qualified_name}"
        return matches[0]

    def described(self) -> set[tuple[str, str, str, str]]:
        """Edges as (source, kind, target, confidence), by qualified name."""
        names = {s.id: s.qualified_name for s in self.symbols}
        return {
            (names[e.source_id], str(e.kind), names[e.target_id], str(e.confidence))
            for e in self.edges
        }

    def graph(self) -> DependencyGraph:
        paths = {f.id: f.path for f in self.files}
        symbols = {
            s.id: GraphSymbol(
                s.id, s.kind, s.qualified_name, paths[s.file_id], s.start_line, s.end_line, s.parent
            )
            for s in self.symbols
        }
        graph: nx.MultiDiGraph[int] = nx.MultiDiGraph()
        graph.add_nodes_from(symbols)
        for e in self.edges:
            graph.add_edge(
                e.source_id,
                e.target_id,
                kind=e.kind,
                confidence=e.confidence,
                path=paths[e.file_id],
                line=e.line,
            )
        return DependencyGraph(symbols, graph)


def resolve_sources(sources: dict[str, str]) -> Resolved:
    """`sources` maps a repository-relative path to the file's text."""
    known = set(sources)
    files: list[FileRow] = []
    symbols: list[SymbolRow] = []
    imports: list[ImportRow] = []
    references: list[ReferenceRow] = []
    bindings: list[BindingRow] = []
    for file_id, (path, text) in enumerate(sources.items(), start=1):
        if detect_language(path) != PYTHON:
            files.append(FileRow(file_id, path, None))
            continue
        module = python_module_name(path, known)
        parsed = parse_python(dedent(text).lstrip("\n").encode(), path, module)
        files.append(FileRow(file_id, path, module))
        symbols += [
            SymbolRow(
                len(symbols) + index,
                file_id,
                str(s.kind),
                s.name,
                s.qualified_name,
                s.start_line,
                s.end_line,
                s.parent,
            )
            for index, s in enumerate(parsed.symbols, start=1)
        ]
        imports += [
            ImportRow(file_id, i.module, i.name, i.alias, i.level, i.line, i.scope)
            for i in parsed.imports
        ]
        references += [
            ReferenceRow(file_id, str(r.kind), r.target, r.line, r.source)
            for r in parsed.references
        ]
        bindings += [BindingRow(file_id, b.scope, b.name, b.type, b.line) for b in parsed.bindings]
    return Resolved(files, symbols, resolve(files, symbols, imports, references, bindings))


def resolve_directory(root: Path) -> Resolved:
    paths = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    indexable = [p for p in paths if detect_language(p) is not None]
    return resolve_sources({p: (root / p).read_text(encoding="utf-8") for p in indexable})
