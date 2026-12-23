"""Dense embeddings behind one interface, so the model can be swapped by configuration."""

import hashlib
import math
from collections.abc import Sequence
from typing import Any, Protocol

from codesearch.config import Settings
from codesearch.indexing.sparse import tokenize

HASHING_MODEL = "hashing"


class Embedder(Protocol):
    @property
    def dimension(self) -> int: ...

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class HashingEmbedder:
    """Deterministic bag-of-words vectors: no model, no download, no GPU.

    Used by the tests and CI. It only matches on shared words, so it is not a
    substitute for a real model, but it exercises the same code path.
    """

    def __init__(self, dimension: int = 256) -> None:
        self._dimension = dimension

    @property
    def dimension(self) -> int:
        return self._dimension

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self._dimension
        for token in tokenize(text):
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            bucket = int.from_bytes(digest[:4], "little") % self._dimension
            vector[bucket] += 1.0 if digest[4] & 1 else -1.0
        norm = math.sqrt(sum(value * value for value in vector))
        return [value / norm for value in vector] if norm else vector


class SentenceTransformerEmbedder:
    """A local sentence-transformers model, on the GPU when there is one."""

    def __init__(
        self,
        model_name: str,
        *,
        batch_size: int,
        max_tokens: int,
        query_instruction: str | None,
    ) -> None:
        self._model_name = model_name
        self._batch_size = batch_size
        self._max_tokens = max_tokens
        self._query_instruction = query_instruction
        self._model: Any = None

    def _load(self) -> Any:
        # Imported here: torch takes seconds to import and is not installed in CI.
        if self._model is None:
            import torch
            from sentence_transformers import SentenceTransformer

            on_gpu = torch.cuda.is_available()
            self._model = SentenceTransformer(
                self._model_name,
                device="cuda" if on_gpu else "cpu",
                # Half precision halves GPU memory with no measurable loss for retrieval.
                model_kwargs={"torch_dtype": torch.float16} if on_gpu else {},
            )
            self._model.max_seq_length = self._max_tokens
        return self._model

    @property
    def dimension(self) -> int:
        dimension = self._load().get_embedding_dimension()
        assert isinstance(dimension, int)
        return dimension

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = self._load().encode_document(
            list(texts),
            batch_size=self._batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return [[float(value) for value in vector] for vector in vectors]

    def embed_query(self, text: str) -> list[float]:
        model = self._load()
        if self._query_instruction:
            prompt = f"Instruct: {self._query_instruction}\nQuery:"
            vector = model.encode_query(text, prompt=prompt, normalize_embeddings=True)
        else:
            vector = model.encode_query(text, normalize_embeddings=True)
        return [float(value) for value in vector]


def create_embedder(settings: Settings) -> Embedder:
    if settings.embedding_model == HASHING_MODEL:
        return HashingEmbedder()
    return SentenceTransformerEmbedder(
        settings.embedding_model,
        batch_size=settings.embedding_batch_size,
        max_tokens=settings.embedding_max_tokens,
        query_instruction=settings.embedding_query_instruction,
    )
