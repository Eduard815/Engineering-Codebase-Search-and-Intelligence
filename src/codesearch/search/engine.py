"""One entry point for every search mode, shared by the API, the CLI and the benchmark."""

from sqlalchemy.orm import Session

from codesearch.indexing.embedder import Embedder
from codesearch.indexing.vector_store import VectorStore
from codesearch.search.hybrid import search_hybrid
from codesearch.search.reranker import Reranker
from codesearch.search.service import (
    SearchMode,
    SearchResult,
    search_keyword,
    search_semantic,
    search_symbols,
)


class SearchEngine:
    def __init__(self, store: VectorStore, embedder: Embedder, reranker: Reranker | None) -> None:
        self._store = store
        self._embedder = embedder
        self._reranker = reranker

    def search(
        self,
        session: Session,
        repo_id: int,
        query: str,
        mode: SearchMode,
        limit: int,
        *,
        rerank: bool = True,
    ) -> list[SearchResult]:
        """`rerank` only affects the hybrid mode; the others return their own order."""
        if mode == SearchMode.SYMBOL:
            return search_symbols(session, repo_id, query, limit)
        if mode == SearchMode.KEYWORD:
            return search_keyword(self._store, repo_id, query, limit)
        if mode == SearchMode.SEMANTIC:
            return search_semantic(self._store, self._embedder, repo_id, query, limit)
        return search_hybrid(
            session,
            self._store,
            self._embedder,
            self._reranker if rerank else None,
            repo_id,
            query,
            limit,
        )
