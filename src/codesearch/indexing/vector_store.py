"""The retrieval index in Qdrant: one point per chunk, with a dense and a sparse vector."""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from qdrant_client import QdrantClient, models

from codesearch.chunking.model import Chunk
from codesearch.indexing.sparse import SparseVector

DENSE = "dense"
SPARSE = "bm25"

_UPSERT_BATCH = 256
_SCROLL_BATCH = 5000


class DimensionMismatchError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class IndexedChunk:
    id: uuid.UUID
    repo_id: int
    chunk: Chunk
    dense: list[float]
    sparse: SparseVector


@dataclass(frozen=True, slots=True)
class Hit:
    chunk_id: str
    score: float
    path: str
    kind: str
    title: str
    start_line: int
    end_line: int
    content: str


class VectorStore:
    def __init__(self, client: QdrantClient, collection: str) -> None:
        self._client = client
        self._collection = collection

    def exists(self) -> bool:
        return self._client.collection_exists(self._collection)

    def ensure_collection(self, dimension: int) -> None:
        if not self._client.collection_exists(self._collection):
            self._client.create_collection(
                self._collection,
                vectors_config={
                    DENSE: models.VectorParams(size=dimension, distance=models.Distance.COSINE)
                },
                sparse_vectors_config={
                    SPARSE: models.SparseVectorParams(modifier=models.Modifier.IDF)
                },
            )
            self._client.create_payload_index(
                self._collection, "repo_id", field_schema=models.PayloadSchemaType.INTEGER
            )
            return

        vectors = self._client.get_collection(self._collection).config.params.vectors
        existing = vectors[DENSE].size if isinstance(vectors, dict) else None
        if existing != dimension:
            raise DimensionMismatchError(
                f"collection {self._collection!r} holds {existing}-dimensional vectors but the "
                f"embedding model produces {dimension}; it was built with a different model. "
                "Drop the collection, or configure a different collection name, and index again."
            )

    def upsert(self, chunks: Sequence[IndexedChunk]) -> None:
        for start in range(0, len(chunks), _UPSERT_BATCH):
            self._client.upsert(
                self._collection,
                points=[_point(item) for item in chunks[start : start + _UPSERT_BATCH]],
                wait=True,
            )

    def delete_repository(self, repo_id: int) -> None:
        if self._client.collection_exists(self._collection):
            self._client.delete(
                self._collection,
                points_selector=models.FilterSelector(filter=_repository(repo_id)),
                wait=True,
            )

    def delete_points(self, ids: Sequence[uuid.UUID]) -> None:
        for start in range(0, len(ids), _UPSERT_BATCH):
            batch = [str(id) for id in ids[start : start + _UPSERT_BATCH]]
            self._client.delete(
                self._collection, points_selector=models.PointIdsList(points=batch), wait=True
            )

    def update_lines(self, moved: Sequence[tuple[uuid.UUID, int, int]]) -> None:
        """Set new line ranges on points whose text, and so whose vectors, did not change."""
        for start in range(0, len(moved), _UPSERT_BATCH):
            self._client.batch_update_points(
                self._collection,
                update_operations=[
                    models.SetPayloadOperation(
                        set_payload=models.SetPayload(
                            payload={"start_line": start_line, "end_line": end_line},
                            points=[str(id)],
                        )
                    )
                    for id, start_line, end_line in moved[start : start + _UPSERT_BATCH]
                ],
                wait=True,
            )

    def point_ids(self, repo_id: int | None = None) -> dict[uuid.UUID, int]:
        """Every stored point's id with the repository it belongs to.

        One repository's when given, otherwise the whole collection's. Reads
        ids and one number per point, not the vectors.
        """
        if not self.exists():
            return {}
        found: dict[uuid.UUID, int] = {}
        offset = None
        while True:
            points, offset = self._client.scroll(
                self._collection,
                scroll_filter=_repository(repo_id) if repo_id is not None else None,
                limit=_SCROLL_BATCH,
                offset=offset,
                with_payload=["repo_id"],
                with_vectors=False,
            )
            for point in points:
                found[uuid.UUID(str(point.id))] = (point.payload or {})["repo_id"]
            if offset is None:
                return found

    def search_dense(self, vector: list[float], repo_id: int, limit: int) -> list[Hit]:
        return self._query(vector, DENSE, repo_id, limit)

    def search_sparse(self, vector: SparseVector, repo_id: int, limit: int) -> list[Hit]:
        if not vector.indices:
            return []
        query = models.SparseVector(indices=vector.indices, values=vector.values)
        return self._query(query, SPARSE, repo_id, limit)

    def _query(
        self, query: list[float] | models.SparseVector, using: str, repo_id: int, limit: int
    ) -> list[Hit]:
        response = self._client.query_points(
            self._collection,
            query=query,
            using=using,
            query_filter=_repository(repo_id),
            limit=limit,
            with_payload=True,
        )
        return list(_hits(response.points))


def _repository(repo_id: int) -> models.Filter:
    return models.Filter(
        must=[models.FieldCondition(key="repo_id", match=models.MatchValue(value=repo_id))]
    )


def _point(item: IndexedChunk) -> models.PointStruct:
    chunk = item.chunk
    return models.PointStruct(
        id=str(item.id),
        vector={
            DENSE: item.dense,
            SPARSE: models.SparseVector(indices=item.sparse.indices, values=item.sparse.values),
        },
        payload={
            "repo_id": item.repo_id,
            "path": chunk.path,
            "kind": str(chunk.kind),
            "title": chunk.title,
            "start_line": chunk.start_line,
            "end_line": chunk.end_line,
            "content": chunk.content,
        },
    )


def _hits(points: Iterable[models.ScoredPoint]) -> Iterable[Hit]:
    for point in points:
        payload = point.payload or {}
        yield Hit(
            chunk_id=str(point.id),
            score=point.score,
            path=payload["path"],
            kind=payload["kind"],
            title=payload["title"],
            start_line=payload["start_line"],
            end_line=payload["end_line"],
            content=payload["content"],
        )
