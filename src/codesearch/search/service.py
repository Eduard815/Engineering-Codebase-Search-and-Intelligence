"""The three basic search modes. `hybrid` combines and reranks them."""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import ColumnElement, and_, case, desc, false, func, or_, select
from sqlalchemy.orm import InstrumentedAttribute, Session

from codesearch.db.models import File, Symbol
from codesearch.indexing import sparse
from codesearch.indexing.embedder import Embedder
from codesearch.indexing.vector_store import Hit, VectorStore
from codesearch.parsing.model import SymbolKind
from codesearch.telemetry import stage


class SearchMode(StrEnum):
    # Exact and near-exact lookup of a symbol name in Postgres.
    SYMBOL = "symbol"
    # BM25 over code-aware tokens.
    KEYWORD = "keyword"
    # Nearest neighbours of the query embedding.
    SEMANTIC = "semantic"
    # All three fused by rank, then reranked by a cross-encoder.
    HYBRID = "hybrid"


@dataclass(frozen=True, slots=True)
class SearchResult:
    path: str
    start_line: int
    end_line: int
    kind: str
    # Qualified symbol name, or the heading trail of a documentation section.
    title: str
    score: float
    snippet: str


# Symbol matches at or above this score name the thing asked for; below it
# (prefix and trigram matches) they are only similar to it.
PUBLIC_PATH_SCORE = 0.85


def existing_symbol_names(session: Session, repo_id: int, names: Sequence[str]) -> set[str]:
    """Which of these are, spelled exactly so, the name of a symbol in the repository."""
    if not names:
        return set()
    statement = (
        select(Symbol.name).where(Symbol.repo_id == repo_id, Symbol.name.in_(names)).distinct()
    )
    return set(session.scalars(statement))


def search_symbols(session: Session, repo_id: int, query: str, limit: int) -> list[SearchResult]:
    """Symbols whose name is, ends with, starts with or closely resembles the query.

    Scores are fixed per kind of match, so an exact name always outranks a
    case-insensitive one, which outranks a dotted suffix (`Service.charge`),
    a public path (`package.name` for `package._module.name`), a prefix, and
    finally a trigram (typo-tolerant) match.
    """
    text = query.strip()
    if not text:
        return []
    # ILIKE rather than a comparison of lower(...): the trigram indexes on both
    # names serve it, so the lookup reads the matching symbols and not all of them.
    literal = _like_literal(text)

    exact = or_(Symbol.name == text, Symbol.qualified_name == text)
    exact_ignoring_case = or_(_ilike(Symbol.name, literal), _ilike(Symbol.qualified_name, literal))
    dotted_suffix = _ilike(Symbol.qualified_name, f"%.{literal}")
    prefix = _ilike(Symbol.name, f"{literal}%")
    similar = Symbol.name.op("%")(text)
    # `package.name` as users write it, for something defined in a private
    # module and re-exported: the name matches and it lives under that package.
    # The shortest qualified name wins, i.e. the definition nearest the package.
    package, _, last = text.rpartition(".")
    public_path = (
        and_(
            _ilike(Symbol.name, _like_literal(last)),
            _ilike(Symbol.qualified_name, f"{_like_literal(package.split('.')[0])}.%"),
        )
        if package
        else false()
    )

    score = case(
        (exact, 1.0),
        (exact_ignoring_case, 0.95),
        (dotted_suffix, 0.9),
        (public_path, PUBLIC_PATH_SCORE),
        (prefix, 0.75),
        else_=func.similarity(Symbol.name, text) * 0.7,
    ).label("score")
    # Among equal scores a definition is more useful than a variable or a module.
    definition_first = case(
        (Symbol.kind.in_([SymbolKind.CLASS, SymbolKind.FUNCTION, SymbolKind.METHOD]), 0), else_=1
    )

    statement = (
        select(Symbol, File.path, score)
        .join(File, File.id == Symbol.file_id)
        .where(
            Symbol.repo_id == repo_id,
            or_(exact_ignoring_case, dotted_suffix, public_path, prefix, similar),
        )
        .order_by(desc("score"), definition_first, func.length(Symbol.qualified_name))
        .limit(limit)
    )
    with stage("symbol_lookup"):
        rows = session.execute(statement).all()
    return [
        SearchResult(
            path=path,
            start_line=symbol.start_line,
            end_line=symbol.end_line,
            kind=symbol.kind,
            title=symbol.qualified_name,
            score=float(match_score),
            snippet=_symbol_snippet(symbol),
        )
        for symbol, path, match_score in rows
    ]


def _like_literal(text: str) -> str:
    """The text as a LIKE pattern that matches only itself: `%` and `_` lose their meaning."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _ilike(column: InstrumentedAttribute[str], pattern: str) -> ColumnElement[bool]:
    return column.ilike(pattern, escape="\\")


def search_keyword(store: VectorStore, repo_id: int, query: str, limit: int) -> list[SearchResult]:
    with stage("keyword_search"):
        hits = store.search_sparse(sparse.query_vector(query), repo_id, limit)
    return [_from_hit(hit) for hit in hits]


def search_semantic(
    store: VectorStore, embedder: Embedder, repo_id: int, query: str, limit: int
) -> list[SearchResult]:
    with stage("embed_query"):
        vector = embedder.embed_query(query)
    with stage("vector_search"):
        hits = store.search_dense(vector, repo_id, limit)
    return [_from_hit(hit) for hit in hits]


def _symbol_snippet(symbol: Symbol) -> str:
    summary = (symbol.docstring or "").split("\n", 1)[0].strip()
    return "\n".join(part for part in (symbol.signature, summary) if part)


def _from_hit(hit: Hit) -> SearchResult:
    return SearchResult(
        path=hit.path,
        start_line=hit.start_line,
        end_line=hit.end_line,
        kind=hit.kind,
        title=hit.title,
        score=hit.score,
        snippet=hit.content,
    )
