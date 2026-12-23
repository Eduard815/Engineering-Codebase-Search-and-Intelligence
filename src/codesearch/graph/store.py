"""Between the database and the graph: rebuild the edges, load them, find a symbol by name."""

import threading
from collections import Counter, OrderedDict, defaultdict

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from codesearch.db.bulk import insert_rows
from codesearch.db.models import Binding, Edge, File, Import, Reference, Symbol
from codesearch.graph.impact import DependencyGraph
from codesearch.graph.model import BindingRow, FileRow, ImportRow, ReferenceRow, SymbolRow
from codesearch.graph.resolver import resolve
from codesearch.search.service import PUBLIC_PATH_SCORE, search_symbols

_DELETE_BATCH = 5000


def rebuild_edges(session: Session, repo_id: int) -> int:
    """Resolve the repository's imports and references again and bring its edges up to date.

    Resolved for the whole repository: renaming a function in one file changes
    what a call in any other file refers to. Nothing is parsed or embedded.
    Written as a difference: after a commit that touched a few files nearly
    every edge is the one already stored, and rewriting all 174,000 of Django's
    was most of the time an update took. Returns the number of edges.
    """
    files = [
        FileRow(id, path, module_name)
        for id, path, module_name in session.execute(
            select(File.id, File.path, File.module_name).where(File.repo_id == repo_id)
        )
    ]
    symbols = [
        SymbolRow(*row)
        for row in session.execute(
            select(
                Symbol.id,
                Symbol.file_id,
                Symbol.kind,
                Symbol.name,
                Symbol.qualified_name,
                Symbol.start_line,
                Symbol.end_line,
                Symbol.parent,
            ).where(Symbol.repo_id == repo_id)
        )
    ]
    imports = [
        ImportRow(*row)
        for row in session.execute(
            select(
                Import.file_id,
                Import.module,
                Import.name,
                Import.alias,
                Import.level,
                Import.line,
                Import.scope,
            ).where(Import.repo_id == repo_id)
        )
    ]
    references = [
        ReferenceRow(*row)
        for row in session.execute(
            select(
                Reference.file_id,
                Reference.kind,
                Reference.target,
                Reference.line,
                Reference.source,
            ).where(Reference.repo_id == repo_id)
        )
    ]

    bindings = [
        BindingRow(*row)
        for row in session.execute(
            select(Binding.file_id, Binding.scope, Binding.name, Binding.type, Binding.line).where(
                Binding.repo_id == repo_id
            )
        )
    ]

    edges = resolve(files, symbols, imports, references, bindings)
    wanted = Counter(
        (e.source_id, e.target_id, str(e.kind), str(e.confidence), e.file_id, e.line) for e in edges
    )

    # The same edge can be stored more than once (two calls on one line), so
    # the comparison counts them.
    stored: dict[tuple[int, int, str, str, int, int], list[int]] = defaultdict(list)
    for id, source, target, kind, confidence, file_id, line in session.execute(
        select(
            Edge.id,
            Edge.source_symbol_id,
            Edge.target_symbol_id,
            Edge.kind,
            Edge.confidence,
            Edge.file_id,
            Edge.line,
        ).where(Edge.repo_id == repo_id)
    ):
        stored[(source, target, kind, confidence, file_id, line)].append(id)

    surplus: list[int] = []
    missing = []
    for key, count in wanted.items():
        have = stored.pop(key, [])
        surplus += have[count:]
        source, target, kind, confidence, file_id, line = key
        missing += [
            {
                "repo_id": repo_id,
                "source_symbol_id": source,
                "target_symbol_id": target,
                "kind": kind,
                "confidence": confidence,
                "file_id": file_id,
                "line": line,
            }
        ] * max(0, count - len(have))
    for ids in stored.values():
        surplus += ids

    for start in range(0, len(surplus), _DELETE_BATCH):
        session.execute(delete(Edge).where(Edge.id.in_(surplus[start : start + _DELETE_BATCH])))
    insert_rows(session, Edge, missing)
    return len(edges)


# Graphs kept between requests: repository id -> (version of its rows, graph).
# Loading Django's (59,000 symbols, 174,000 edges) takes over a second and 150 MB,
# so a request should not do it again, and no more than two are kept.
_KEPT = 2
_Version = tuple[int | None, int, int | None, int]
_graphs: OrderedDict[int, tuple[_Version, DependencyGraph]] = OrderedDict()
_graphs_lock = threading.Lock()


def load_graph(session: Session, repo_id: int) -> DependencyGraph:
    """The repository's dependency graph, loaded once and kept until its rows change.

    A row is never edited in place: a symbol or an edge that changes is deleted
    and inserted again under a new, higher id. So the highest id and the number
    of rows, for symbols and for edges, differ whenever the graph does.
    """
    row = session.execute(
        select(
            select(func.max(Edge.id)).where(Edge.repo_id == repo_id).scalar_subquery(),
            select(func.count()).where(Edge.repo_id == repo_id).scalar_subquery(),
            select(func.max(Symbol.id)).where(Symbol.repo_id == repo_id).scalar_subquery(),
            select(func.count()).where(Symbol.repo_id == repo_id).scalar_subquery(),
        )
    ).one()
    version: _Version = (row[0], row[1], row[2], row[3])
    if version[0] is None:
        return DependencyGraph.load(session, repo_id)  # no edges: nothing worth keeping
    with _graphs_lock:
        kept = _graphs.get(repo_id)
        if kept is not None and kept[0] == version:
            _graphs.move_to_end(repo_id)
            return kept[1]
    graph = DependencyGraph.load(session, repo_id)
    with _graphs_lock:
        _graphs[repo_id] = (version, graph)
        _graphs.move_to_end(repo_id)
        while len(_graphs) > _KEPT:
            _graphs.popitem(last=False)
    return graph


def find_symbols(session: Session, repo_id: int, name: str, limit: int = 5) -> list[Symbol]:
    """Symbols a user most likely means by `name`, best first.

    Only matches of the name itself (exact, other case, dotted or public path):
    an impact analysis of something merely similar would be misleading.
    """
    matches = [
        m for m in search_symbols(session, repo_id, name, limit) if m.score >= PUBLIC_PATH_SCORE
    ]
    found: list[Symbol] = []
    for match in matches:
        symbol = session.scalar(
            select(Symbol)
            .join(File, File.id == Symbol.file_id)
            .where(
                Symbol.repo_id == repo_id,
                Symbol.qualified_name == match.title,
                Symbol.start_line == match.start_line,
                File.path == match.path,
            )
            .limit(1)
        )
        if symbol is not None and symbol.id not in {s.id for s in found}:
            found.append(symbol)
    return found
