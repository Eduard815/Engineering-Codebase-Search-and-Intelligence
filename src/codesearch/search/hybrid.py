"""Combine the search modes: fuse their rankings, then let a cross-encoder reorder the top.

Fusion is reciprocal rank fusion (RRF): a result's score is the sum, over the
lists it appears in, of weight / (k + rank). Only ranks are used, so the lists
need not have comparable scores, which BM25, cosine similarity and the symbol
lookup do not.

A query that is just a name is treated as a lookup rather than a question:
the symbol table's matches come first, in its own order, and the fused results
follow.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from sqlalchemy import select
from sqlalchemy.orm import Session

from codesearch.db.models import Chunk, File
from codesearch.indexing.embedder import Embedder
from codesearch.indexing.vector_store import VectorStore
from codesearch.search.query import QueryKind, analyse, looks_like_code
from codesearch.search.reranker import Reranker
from codesearch.search.service import (
    PUBLIC_PATH_SCORE,
    SearchResult,
    existing_symbol_names,
    search_keyword,
    search_semantic,
    search_symbols,
)
from codesearch.telemetry import stage

# The constant from the original RRF paper; it damps the advantage of rank 1.
RRF_K = 60
# How many results each mode contributes, and how many the reranker reads.
CANDIDATES = 30
_SYMBOL_LIMIT = 10
# A trigram match this good (similarity of 0.5) is most likely a misspelling
# of the name, not a different name.
CLOSE_MATCH_SCORE = 0.35

Key = tuple[str, str]


@dataclass(frozen=True, slots=True)
class RankedList:
    name: str
    weight: float
    results: list[SearchResult]


@dataclass(frozen=True, slots=True)
class Weights:
    """How much each list counts, per kind of query."""

    # Symbols the query names exactly (or by a dotted or public path).
    exact_symbol: float
    # Prefix and typo-tolerant symbol matches.
    similar_symbol: float
    keyword: float
    semantic: float


# For questions, keyword search counts half as much as semantic search: on its
# own it finds the right source far less often (see the benchmark report), and
# at full weight its results crowd semantic ones out of the reranker's input.
# Results on the httpx benchmark are the same for any value from 0.3 to 0.7.
WEIGHTS = {
    QueryKind.IDENTIFIER: Weights(exact_symbol=3, similar_symbol=1, keyword=1, semantic=1),
    # A question naming something: that definition matters, fuzzy matches of a
    # word in a sentence do not.
    QueryKind.MIXED: Weights(exact_symbol=3, similar_symbol=0, keyword=0.5, semantic=1),
    QueryKind.NATURAL: Weights(exact_symbol=2, similar_symbol=0, keyword=0.5, semantic=1),
}


def key_of(result: SearchResult) -> Key:
    return (result.path, result.title)


def reciprocal_rank_fusion(lists: Sequence[RankedList], k: int = RRF_K) -> list[SearchResult]:
    """Fuse ranked lists into one. Results are identified by file and title.

    The first list a result appears in supplies its snippet and line range, so
    lists with fuller results should come first.
    """
    scores: dict[Key, float] = {}
    representative: dict[Key, SearchResult] = {}
    for ranked in lists:
        if ranked.weight <= 0:
            continue
        seen: set[Key] = set()
        rank = 0
        for result in ranked.results:
            key = key_of(result)
            if key in seen:  # a second part of the same symbol
                continue
            seen.add(key)
            rank += 1
            scores[key] = scores.get(key, 0.0) + ranked.weight / (k + rank)
            representative.setdefault(key, result)
    ordered = sorted(scores, key=lambda key: scores[key], reverse=True)
    return [replace(representative[key], score=scores[key]) for key in ordered]


def names_first(
    query: str, matches: Sequence[SearchResult], fused: Sequence[SearchResult]
) -> list[SearchResult]:
    """For a query that is a name: what the symbol table trusts, then everything else.

    Trusted are matches of the name itself (exact, in another case, by dotted or
    public path). When the query is unmistakably code, such as `raise_for_staus`,
    close misspellings and prefixes are trusted too; for a plain word such as
    `authentication` they are not, and the fused order stands.
    """
    threshold = CLOSE_MATCH_SCORE if looks_like_code(query) else PUBLIC_PATH_SCORE
    by_key = {key_of(r): r for r in fused}
    first: dict[Key, SearchResult] = {}
    for match in matches:
        if match.score >= threshold:
            # Prefer the fused entry: it carries the code, a symbol match only a signature.
            # It keeps the symbol table's score, which is what put it here; fused
            # scores are far smaller, so the list still reads in descending order.
            entry = replace(by_key.get(key_of(match), match), score=match.score)
            first.setdefault(key_of(match), entry)
    return [*first.values(), *(r for r in fused if key_of(r) not in first)]


def with_chunk_content(
    session: Session, repo_id: int, results: list[SearchResult], have_content: set[Key]
) -> list[SearchResult]:
    """Give results that came only from the symbol table the code of their chunk.

    `have_content` are the results a chunk search returned, which carry their
    code already. Variables have no chunk of their own; they keep their
    signature line, which is also their exact location.
    """
    missing = {key_of(r) for r in results} - have_content
    if not missing:
        return results
    statement = (
        select(File.path, Chunk.title, Chunk.content)
        .join(File, File.id == Chunk.file_id)
        .where(Chunk.repo_id == repo_id, Chunk.title.in_({title for _, title in missing}))
        .order_by(Chunk.start_line.desc())
    )
    # Descending, so that for a symbol split in parts the first part is kept.
    content = {(path, title): text for path, title, text in session.execute(statement)}
    return [replace(r, snippet=content[key_of(r)]) if key_of(r) in content else r for r in results]


def rerank(query: str, results: list[SearchResult], reranker: Reranker) -> list[SearchResult]:
    documents = [f"# {r.path}\n# {r.kind} {r.title}\n{r.snippet}" for r in results]
    scores = reranker.score(query, documents)
    ranked = sorted(zip(results, scores, strict=True), key=lambda pair: pair[1], reverse=True)
    return [replace(result, score=score) for result, score in ranked]


def search_hybrid(
    session: Session,
    store: VectorStore,
    embedder: Embedder,
    reranker: Reranker | None,
    repo_id: int,
    query: str,
    limit: int,
) -> list[SearchResult]:
    analysis = analyse(query)
    weights = WEIGHTS[analysis.kind]

    # Chunk searches first: their results carry the code, so they supply the
    # snippet of anything the symbol lookup finds as well.
    chunk_lists = [
        RankedList(
            "semantic",
            weights.semantic,
            search_semantic(store, embedder, repo_id, query, CANDIDATES),
        ),
        RankedList("keyword", weights.keyword, search_keyword(store, repo_id, query, CANDIDATES)),
    ]

    names = list(analysis.identifiers)
    # A capitalised word is a name only if the repository defines exactly that.
    names += sorted(existing_symbol_names(session, repo_id, analysis.maybe_identifiers))
    symbol_matches = {name: search_symbols(session, repo_id, name, _SYMBOL_LIMIT) for name in names}
    symbol_lists = []
    for name, matches in symbol_matches.items():
        exact = [m for m in matches if m.score >= PUBLIC_PATH_SCORE]
        similar = [m for m in matches if m.score < PUBLIC_PATH_SCORE]
        symbol_lists.append(RankedList(f"symbol:{name}", weights.exact_symbol, exact))
        symbol_lists.append(RankedList(f"symbol~{name}", weights.similar_symbol, similar))

    fused = reciprocal_rank_fusion([*chunk_lists, *symbol_lists])
    is_lookup = analysis.kind == QueryKind.IDENTIFIER
    if is_lookup:
        fused = names_first(names[0], symbol_matches[names[0]], fused)

    from_chunks = {key_of(r) for ranked in chunk_lists for r in ranked.results}
    candidates = with_chunk_content(session, repo_id, fused[: max(CANDIDATES, limit)], from_chunks)
    # A lookup is already in the symbol table's order, and a cross-encoder has
    # nothing to read in a one-word query.
    if reranker is not None and not is_lookup:
        with stage("rerank", candidates=len(candidates)):
            candidates = rerank(query, candidates, reranker)
    return candidates[:limit]
