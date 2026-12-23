from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings, read from CODESEARCH_* environment variables or .env."""

    model_config = SettingsConfigDict(env_prefix="CODESEARCH_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://codesearch:codesearch@localhost:5432/codesearch"
    qdrant_url: str = "http://localhost:6333"
    redis_url: str = "redis://localhost:6379/0"

    # Seconds to wait on a backing service before reporting it as down.
    service_timeout: float = 3.0
    # Seconds allowed for one Qdrant operation (creating a collection, a batch upsert).
    qdrant_timeout: float = 60.0

    # Where traces are sent, as an OTLP/HTTP endpoint such as http://localhost:4318
    # (the Jaeger service of docker-compose.yml). Unset: no traces are exported.
    otlp_endpoint: str | None = None

    # Optional. When set, searching, asking and queueing work need
    # `Authorization: Bearer <key>`; health checks and the webhook do not.
    api_key: str | None = None

    # Shared secret of the GitHub webhook. Push events are accepted only if
    # signed with it; without one the webhook endpoint refuses everything.
    github_webhook_secret: str | None = None

    # Where repositories given as a git URL are cloned.
    repos_dir: Path = Path("data/repos")

    qdrant_collection: str = "chunks"
    # Commits, pull requests and issues live apart from the code, so that
    # searching code is not diluted by thousands of discussions about it.
    qdrant_history_collection: str = "history"
    # How far back the commit history is read.
    history_max_commits: int = 5000
    # Optional. Public repositories are readable without one, at 60 requests an hour.
    github_token: str | None = None
    github_api_url: str = "https://api.github.com"

    # A sentence-transformers model name, or "hashing" for the model-free
    # embedder the tests use. Changing the model needs a new collection.
    embedding_model: str = "Qwen/Qwen3-Embedding-0.6B"
    embedding_batch_size: int = 16
    # Longer inputs are truncated by the model.
    embedding_max_tokens: int = 1536
    # Tells instruction-tuned models what a query is looking for. Documents get none.
    embedding_query_instruction: str | None = (
        "Given a question about a codebase, retrieve the code or documentation that answers it"
    )

    # A sentence-transformers cross-encoder that reorders the fused results;
    # "lexical" for the model-free one the tests use, "none" to skip reranking.
    reranker_model: str = "Alibaba-NLP/gte-reranker-modernbert-base"
    reranker_batch_size: int = 16
    reranker_max_tokens: int = 1024

    # The language model that writes answers, reached over the OpenAI
    # chat-completions protocol. The default is the Ollama service of
    # docker-compose.yml; any compatible server or hosted API works.
    llm_base_url: str = "http://localhost:11434/v1"
    # Small enough to sit on a 6 GB GPU next to the embedding model and the
    # reranker. With more memory, a larger model such as qwen2.5-coder:7b fits.
    llm_model: str = "qwen2.5-coder:3b"
    llm_api_key: str | None = None
    llm_timeout: float = 180.0
    llm_max_tokens: int = 600
    # Extra fields for the request body, as JSON: provider-specific switches
    # such as {"reasoning_effort": "none"} for a model that would otherwise
    # spend its output on thinking aloud.
    llm_extra_body: dict[str, Any] = {}

    # How many search results the model is shown, and their total size. With
    # about 3 characters per token of code this stays inside an 8k-token context.
    answer_max_sources: int = 8
    answer_max_context_chars: int = 16000


@lru_cache
def get_settings() -> Settings:
    return Settings()
