"""What depends on a symbol: walk the dependency graph backwards from it."""

from collections import defaultdict
from dataclasses import dataclass

import networkx as nx
from sqlalchemy import select
from sqlalchemy.orm import Session

from codesearch.db.models import Edge, File, Symbol
from codesearch.graph.model import Confidence, EdgeKind, is_test_path, weakest

DEFAULT_DEPTH = 2
MAX_DEPTH = 5


@dataclass(frozen=True, slots=True)
class GraphSymbol:
    id: int
    kind: str
    qualified_name: str
    path: str
    start_line: int
    end_line: int
    parent: str | None

    @property
    def is_test(self) -> bool:
        """Test code: it would notice a change, but nothing in production breaks with it."""
        return is_test_path(self.path)


@dataclass(frozen=True, slots=True)
class Dependent:
    symbol: GraphSymbol
    # 1: depends on the target itself; 2: on something that does; and so on.
    distance: int
    # How it depends on `via`, and where that is written.
    kind: EdgeKind
    via: GraphSymbol
    path: str
    line: int
    # The least sure link on the way back to the target.
    confidence: Confidence


@dataclass(frozen=True, slots=True)
class Impact:
    target: GraphSymbol
    # The target and everything defined inside it; a change to a class is a
    # change to any of its methods.
    scope: list[GraphSymbol]
    depth: int
    # Nearest first; at equal distance the surest first.
    dependents: list[Dependent]


class DependencyGraph:
    def __init__(self, symbols: dict[int, GraphSymbol], graph: "nx.MultiDiGraph[int]") -> None:
        self._symbols = symbols
        self._graph = graph
        self._children: dict[tuple[str, str], list[GraphSymbol]] = defaultdict(list)
        for symbol in symbols.values():
            if symbol.parent is not None:
                self._children[(symbol.path, symbol.parent)].append(symbol)

    @classmethod
    def load(cls, session: Session, repo_id: int) -> "DependencyGraph":
        symbols = {
            id: GraphSymbol(id, kind, qualified_name, path, start_line, end_line, parent)
            for id, kind, qualified_name, path, start_line, end_line, parent in session.execute(
                select(
                    Symbol.id,
                    Symbol.kind,
                    Symbol.qualified_name,
                    File.path,
                    Symbol.start_line,
                    Symbol.end_line,
                    Symbol.parent,
                )
                .join(File, File.id == Symbol.file_id)
                .where(Symbol.repo_id == repo_id)
            )
        }
        graph: nx.MultiDiGraph[int] = nx.MultiDiGraph()
        graph.add_nodes_from(symbols)
        edges = session.execute(
            select(
                Edge.source_symbol_id,
                Edge.target_symbol_id,
                Edge.kind,
                Edge.confidence,
                File.path,
                Edge.line,
            )
            .join(File, File.id == Edge.file_id)
            .where(Edge.repo_id == repo_id)
        )
        for source, target, kind, confidence, path, line in edges:
            graph.add_edge(
                source,
                target,
                kind=EdgeKind(kind),
                confidence=Confidence(confidence),
                path=path,
                line=line,
            )
        return cls(symbols, graph)

    def symbol(self, symbol_id: int) -> GraphSymbol:
        return self._symbols[symbol_id]

    def scope_of(self, symbol: GraphSymbol) -> list[GraphSymbol]:
        """The symbol and everything defined inside it."""
        scope = [symbol]
        pending = [symbol]
        while pending:
            current = pending.pop()
            for child in self._children.get((current.path, current.qualified_name), []):
                if current.start_line <= child.start_line and child.end_line <= current.end_line:
                    scope.append(child)
                    pending.append(child)
        return sorted(scope, key=lambda s: (s.start_line, s.end_line, s.qualified_name))

    def impact(self, symbol_id: int, depth: int = DEFAULT_DEPTH) -> Impact:
        """Everything that depends on the symbol, directly or through up to `depth` steps."""
        target = self._symbols[symbol_id]
        scope = self.scope_of(target)
        inside = {symbol.id for symbol in scope}

        reached: dict[int, Dependent] = {}
        # Confidence of the path by which each symbol on the frontier was reached.
        frontier: dict[int, Confidence] = dict.fromkeys(inside, Confidence.EXACT)
        for distance in range(1, depth + 1):
            found: dict[int, Dependent] = {}
            for node, path_confidence in frontier.items():
                for source, _, data in self._graph.in_edges(node, data=True):
                    if source in inside or source in reached:
                        continue
                    confidence = weakest(path_confidence, data["confidence"])
                    candidate = Dependent(
                        symbol=self._symbols[source],
                        distance=distance,
                        kind=data["kind"],
                        via=self._symbols[node],
                        path=data["path"],
                        line=data["line"],
                        confidence=confidence,
                    )
                    best = found.get(source)
                    if best is None or _preference(candidate) < _preference(best):
                        found[source] = candidate
            if not found:
                break
            reached.update(found)
            frontier = {id: dependent.confidence for id, dependent in found.items()}

        ordered = sorted(reached.values(), key=lambda d: (d.distance, *_preference(d)))
        return Impact(target=target, scope=scope, depth=depth, dependents=ordered)

    def dependencies(self, symbol_id: int) -> list[Dependent]:
        """The other direction, one step: what the symbol (or anything inside it) uses."""
        target = self._symbols[symbol_id]
        inside = {symbol.id for symbol in self.scope_of(target)}
        found: dict[int, Dependent] = {}
        for node in inside:
            for _, used, data in self._graph.out_edges(node, data=True):
                if used in inside:
                    continue
                candidate = Dependent(
                    symbol=self._symbols[used],
                    distance=1,
                    kind=data["kind"],
                    via=self._symbols[node],
                    path=data["path"],
                    line=data["line"],
                    confidence=data["confidence"],
                )
                best = found.get(used)
                if best is None or _preference(candidate) < _preference(best):
                    found[used] = candidate
        return sorted(found.values(), key=_preference)


def _preference(dependent: Dependent) -> tuple[int, int, str, int]:
    """Sort key: surest first, a real use before a bare import, then by location."""
    return (
        -dependent.confidence.rank,
        dependent.kind == EdgeKind.IMPORT,
        dependent.path,
        dependent.line,
    )
