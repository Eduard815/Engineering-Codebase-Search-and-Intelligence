"""Second-stage ranking: score each candidate against the query, reading both together."""

from collections.abc import Sequence
from typing import Any, Protocol

from codesearch.config import Settings
from codesearch.indexing.sparse import tokenize

LEXICAL_MODEL = "lexical"
NO_RERANKER = "none"


class Reranker(Protocol):
    def score(self, query: str, documents: Sequence[str]) -> list[float]:
        """One relevance score per document; higher is more relevant."""
        ...


class LexicalReranker:
    """Share of the query's words that occur in the document. No model.

    Used by the tests and CI; it exercises the reranking code path without a download.
    """

    def score(self, query: str, documents: Sequence[str]) -> list[float]:
        wanted = set(tokenize(query))
        if not wanted:
            return [0.0] * len(documents)
        return [len(wanted & set(tokenize(document))) / len(wanted) for document in documents]


class CrossEncoderReranker:
    """A local cross-encoder model, on the GPU when there is one."""

    def __init__(self, model_name: str, *, batch_size: int, max_tokens: int) -> None:
        self._model_name = model_name
        self._batch_size = batch_size
        self._max_tokens = max_tokens
        self._model: Any = None

    def _load(self) -> Any:
        # Imported here: torch takes seconds to import and is not installed in CI.
        if self._model is None:
            import torch
            from sentence_transformers import CrossEncoder

            on_gpu = torch.cuda.is_available()
            model = CrossEncoder(
                self._model_name,
                device="cuda" if on_gpu else "cpu",
                model_kwargs={"torch_dtype": torch.float16} if on_gpu else {},
            )
            # No further than the model itself can read: many take 512 tokens, and
            # asked for more they fail in the middle of a search.
            own_limit = getattr(model.tokenizer, "model_max_length", self._max_tokens)
            # The setting was renamed between versions of the library.
            setting = "max_seq_length" if hasattr(model, "max_seq_length") else "max_length"
            setattr(model, setting, min(self._max_tokens, own_limit))
            self._model = model
        return self._model

    def score(self, query: str, documents: Sequence[str]) -> list[float]:
        if not documents:
            return []
        scores = self._load().predict(
            [(query, document) for document in documents],
            batch_size=self._batch_size,
            show_progress_bar=False,
        )
        return [float(score) for score in scores]


def create_reranker(settings: Settings) -> Reranker | None:
    if settings.reranker_model == NO_RERANKER:
        return None
    if settings.reranker_model == LEXICAL_MODEL:
        return LexicalReranker()
    return CrossEncoderReranker(
        settings.reranker_model,
        batch_size=settings.reranker_batch_size,
        max_tokens=settings.reranker_max_tokens,
    )
