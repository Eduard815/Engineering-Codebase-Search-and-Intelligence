"""Keyword and semantic search end to end, against an in-process Qdrant.

The embedder is the model-free hashing one, so these run anywhere; they check
the plumbing (indexing, filtering, payloads), not the quality of a real model.
"""

from pathlib import Path

import pytest
from qdrant_client import QdrantClient

from codesearch.chunking.model import chunk_id
from codesearch.indexing import sparse
from codesearch.indexing.embedder import HashingEmbedder
from codesearch.indexing.pipeline import process_file
from codesearch.indexing.vector_store import DimensionMismatchError, IndexedChunk, VectorStore
from codesearch.ingest.files import list_indexable_files
from codesearch.search.service import SearchResult, search_keyword, search_semantic

REPO_ID = 1
OTHER_REPO_ID = 2


def index_directory(
    store: VectorStore, embedder: HashingEmbedder, root: Path, repo_id: int
) -> None:
    paths = list_indexable_files(root)
    chunks = [c for path in paths for c in process_file(root, path, set(paths)).chunks]
    vectors = embedder.embed_documents([c.text for c in chunks])
    store.ensure_collection(embedder.dimension)
    store.upsert(
        [
            IndexedChunk(
                id=chunk_id(repo_id, chunk),
                repo_id=repo_id,
                chunk=chunk,
                dense=vector,
                sparse=sparse.document_vector(chunk.text),
            )
            for chunk, vector in zip(chunks, vectors, strict=True)
        ]
    )


@pytest.fixture
def embedder() -> HashingEmbedder:
    return HashingEmbedder()


@pytest.fixture
def store(sample_repo: Path, embedder: HashingEmbedder) -> VectorStore:
    store = VectorStore(QdrantClient(":memory:"), "chunks")
    index_directory(store, embedder, sample_repo, REPO_ID)
    return store


def location(result: SearchResult) -> str:
    return f"{result.path}:{result.start_line}-{result.end_line}"


def test_keyword_search_finds_an_identifier_at_its_definition(store: VectorStore) -> None:
    results = search_keyword(store, REPO_ID, "validate_access_token", limit=5)

    assert results[0].title == "shop.auth.tokens.validate_access_token"
    assert location(results[0]) == "shop/auth/tokens.py:30-40"
    assert results[0].kind == "function"
    assert results[0].snippet.startswith("def validate_access_token(token: str")


def test_keyword_search_matches_words_inside_identifiers(store: VectorStore) -> None:
    results = search_keyword(store, REPO_ID, "apply discount coupon", limit=3)

    assert results[0].title == "shop.services.pricing.apply_discount"
    assert location(results[0]) == "shop/services/pricing.py:12-15"


def test_keyword_search_covers_documentation(store: VectorStore) -> None:
    results = search_keyword(store, REPO_ID, "HMAC-SHA256 signature payload", limit=3)

    assert (results[0].kind, results[0].title) == ("doc", "Authentication > Token format")
    assert location(results[0]) == "docs/auth.md:5-8"


def test_keyword_search_with_no_usable_terms_returns_nothing(store: VectorStore) -> None:
    assert search_keyword(store, REPO_ID, "?!", limit=5) == []


def test_semantic_search_returns_chunks_with_file_and_lines(
    store: VectorStore, embedder: HashingEmbedder
) -> None:
    results = search_semantic(store, embedder, REPO_ID, "calculate price of an order", limit=5)

    assert "shop.services.pricing.calculate_price" in [r.title for r in results]
    assert all(r.start_line >= 1 and r.end_line >= r.start_line for r in results)
    assert [r.score for r in results] == sorted((r.score for r in results), reverse=True)


def test_results_are_limited_to_the_requested_repository(
    store: VectorStore, embedder: HashingEmbedder, tmp_path: Path
) -> None:
    (tmp_path / "other.py").write_text("def validate_access_token():\n    return 1\n", "utf-8")
    index_directory(store, embedder, tmp_path, OTHER_REPO_ID)

    mine = search_keyword(store, REPO_ID, "validate_access_token", limit=20)
    theirs = search_keyword(store, OTHER_REPO_ID, "validate_access_token", limit=20)

    assert "other.py" not in {r.path for r in mine}
    assert {r.path for r in theirs} == {"other.py"}


def test_reindexing_a_repository_replaces_its_points(
    store: VectorStore, embedder: HashingEmbedder, sample_repo: Path
) -> None:
    before = search_keyword(store, REPO_ID, "validate_access_token", limit=50)

    index_directory(store, embedder, sample_repo, REPO_ID)
    assert search_keyword(store, REPO_ID, "validate_access_token", limit=50) == before

    store.delete_repository(REPO_ID)
    assert search_keyword(store, REPO_ID, "validate_access_token", limit=50) == []


def test_collection_built_with_another_model_is_rejected(store: VectorStore) -> None:
    store.ensure_collection(256)  # same dimension: fine

    with pytest.raises(DimensionMismatchError):
        store.ensure_collection(1024)
