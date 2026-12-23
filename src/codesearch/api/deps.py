from collections.abc import Iterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from codesearch.answering.llm import ChatModel, create_chat_model
from codesearch.answering.router import QuestionRouter
from codesearch.answering.service import AnswerService
from codesearch.clients import get_qdrant, get_redis
from codesearch.config import get_settings
from codesearch.db.session import get_session_factory
from codesearch.history.search import search_history
from codesearch.indexing.embedder import Embedder, create_embedder
from codesearch.indexing.vector_store import VectorStore
from codesearch.jobs import CeleryJobQueue, Deliveries, JobQueue, RedisDeliveries
from codesearch.search.engine import SearchEngine
from codesearch.search.reranker import Reranker, create_reranker
from codesearch.search.service import SearchResult


def get_session() -> Iterator[Session]:
    with get_session_factory()() as session:
        yield session


@lru_cache
def get_vector_store() -> VectorStore:
    return VectorStore(get_qdrant(), get_settings().qdrant_collection)


@lru_cache
def get_embedder() -> Embedder:
    # One instance per process: the model is loaded once, on first use.
    return create_embedder(get_settings())


@lru_cache
def get_reranker() -> Reranker | None:
    return create_reranker(get_settings())


SessionDep = Annotated[Session, Depends(get_session)]
VectorStoreDep = Annotated[VectorStore, Depends(get_vector_store)]
EmbedderDep = Annotated[Embedder, Depends(get_embedder)]
RerankerDep = Annotated[Reranker | None, Depends(get_reranker)]


def get_search_engine(
    store: VectorStoreDep, embedder: EmbedderDep, reranker: RerankerDep
) -> SearchEngine:
    return SearchEngine(store, embedder, reranker)


SearchEngineDep = Annotated[SearchEngine, Depends(get_search_engine)]


@lru_cache
def get_chat_model() -> ChatModel:
    return create_chat_model(get_settings())


ChatModelDep = Annotated[ChatModel, Depends(get_chat_model)]


def get_answer_service(engine: SearchEngineDep, chat: ChatModelDep) -> AnswerService:
    settings = get_settings()
    return AnswerService(
        engine,
        chat,
        max_sources=settings.answer_max_sources,
        max_context_chars=settings.answer_max_context_chars,
    )


AnswerServiceDep = Annotated[AnswerService, Depends(get_answer_service)]


@lru_cache
def get_history_store() -> VectorStore:
    return VectorStore(get_qdrant(), get_settings().qdrant_history_collection)


HistoryStoreDep = Annotated[VectorStore, Depends(get_history_store)]


def get_question_router(
    answers: AnswerServiceDep,
    chat: ChatModelDep,
    history_store: HistoryStoreDep,
    embedder: EmbedderDep,
    reranker: RerankerDep,
) -> QuestionRouter:
    settings = get_settings()

    def history(repo_id: int, question: str, limit: int) -> list[SearchResult]:
        return search_history(history_store, embedder, reranker, repo_id, question, limit)

    return QuestionRouter(
        answers,
        chat,
        max_sources=settings.answer_max_sources,
        max_context_chars=settings.answer_max_context_chars,
        history=history,
    )


QuestionRouterDep = Annotated[QuestionRouter, Depends(get_question_router)]


@lru_cache
def get_job_queue() -> JobQueue:
    return CeleryJobQueue()


@lru_cache
def get_deliveries() -> Deliveries:
    return RedisDeliveries(get_redis())


JobQueueDep = Annotated[JobQueue, Depends(get_job_queue)]
DeliveriesDep = Annotated[Deliveries, Depends(get_deliveries)]
