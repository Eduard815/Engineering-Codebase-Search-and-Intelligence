"""Index the sample repository into real Postgres and Qdrant, then search it."""

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.orm import Session

from codesearch.answering.llm import LLMError
from codesearch.api.app import create_app
from codesearch.api.deps import get_chat_model, get_embedder, get_reranker, get_vector_store
from codesearch.clients import get_qdrant
from codesearch.db.models import Chunk, Edge, File, Repository, Symbol
from codesearch.db.session import get_session_factory
from codesearch.evaluation.benchmark import Benchmark, ExpectedSource, Question, unknown_sources
from codesearch.evaluation.runner import expected_paths
from codesearch.graph.impact import DependencyGraph
from codesearch.graph.store import find_symbols, load_graph, rebuild_edges
from codesearch.indexing import repositories, sparse
from codesearch.indexing.embedder import HashingEmbedder
from codesearch.indexing.pipeline import IndexStats, index_repository, process_file
from codesearch.indexing.reconcile import compare_code, repair_code, unowned
from codesearch.indexing.vector_store import IndexedChunk, VectorStore
from codesearch.ingest.files import list_indexable_files
from codesearch.search.engine import SearchEngine
from codesearch.search.reranker import LexicalReranker
from codesearch.search.service import (
    SearchMode,
    SearchResult,
    search_keyword,
    search_symbols,
)
from tests.support import TESTS

pytestmark = pytest.mark.integration

ALEMBIC_INI = TESTS.parent / "alembic.ini"


@dataclass
class Indexed:
    repository: Repository
    stats: IndexStats
    store: VectorStore
    embedder: HashingEmbedder
    session: Session


@pytest.fixture(scope="module")
def indexed(sample_repo_path: Path) -> Iterator[Indexed]:
    command.upgrade(Config(ALEMBIC_INI), "head")

    # Unique names, so a run never collides with real data or with a parallel run.
    suffix = uuid.uuid4().hex[:8]
    collection = f"test_chunks_{suffix}"
    store = VectorStore(get_qdrant(), collection)
    embedder = HashingEmbedder()

    with get_session_factory()() as session:
        repository = repositories.register(
            session, f"sample-{suffix}", str(sample_repo_path), sample_repo_path
        )
        stats = index_repository(session, store, embedder, repository)
        try:
            yield Indexed(repository, stats, store, embedder, session)
        finally:
            session.rollback()
            session.delete(repository)
            session.commit()
            get_qdrant().delete_collection(collection)


@pytest.fixture(scope="module")
def sample_repo_path() -> Path:
    return TESTS / "fixtures" / "sample_repo"


@pytest.fixture
def client(indexed: Indexed) -> Iterator[TestClient]:
    app = create_app()
    app.dependency_overrides[get_vector_store] = lambda: indexed.store
    app.dependency_overrides[get_embedder] = lambda: indexed.embedder
    app.dependency_overrides[get_reranker] = LexicalReranker
    with TestClient(app) as test_client:
        yield test_client


def location(result: SearchResult) -> str:
    return f"{result.path}:{result.start_line}-{result.end_line}"


def test_models_and_migrations_agree_on_the_live_database() -> None:
    command.upgrade(Config(ALEMBIC_INI), "head")
    command.check(Config(ALEMBIC_INI))  # raises if autogenerate would find a difference


def test_a_full_index_leaves_the_planner_with_fresh_statistics(indexed: Indexed) -> None:
    analysed: dict[str, datetime | None] = dict(
        indexed.session.execute(
            text(
                "SELECT relname, last_analyze FROM pg_stat_user_tables "
                "WHERE relname IN ('symbols', 'chunks', 'edges')"
            )
        ).all()
    )

    indexed_at = indexed.repository.indexed_at
    assert indexed_at is not None
    assert set(analysed) == {"symbols", "chunks", "edges"}
    for table, when in analysed.items():
        assert when is not None and when >= indexed_at, table


def test_everything_parsed_is_stored(indexed: Indexed) -> None:
    session, repo_id = indexed.session, indexed.repository.id

    files = session.scalar(select(func.count()).select_from(File).where(File.repo_id == repo_id))
    symbols = session.scalar(
        select(func.count()).select_from(Symbol).where(Symbol.repo_id == repo_id)
    )
    chunks = session.scalar(select(func.count()).select_from(Chunk).where(Chunk.repo_id == repo_id))

    assert (files, symbols, chunks) == (
        indexed.stats.files,
        indexed.stats.symbols,
        indexed.stats.chunks,
    )
    assert indexed.stats.files == 14
    assert indexed.stats.files_with_errors == 0
    assert indexed.repository.indexed_at is not None


@pytest.mark.parametrize(
    ("query", "title", "where"),
    [
        (
            "PaymentService",
            "shop.services.payment.PaymentService",
            "shop/services/payment.py:15-34",
        ),
        (
            "paymentservice",
            "shop.services.payment.PaymentService",
            "shop/services/payment.py:15-34",
        ),
        (
            "PaymentService.charge",
            "shop.services.payment.PaymentService.charge",
            "shop/services/payment.py:22-29",
        ),
        (
            "validate_acc",
            "shop.auth.tokens.validate_access_token",
            "shop/auth/tokens.py:30-40",
        ),
        (
            "calculate_prise",
            "shop.services.pricing.calculate_price",
            "shop/services/pricing.py:18-28",
        ),
        ("TAX_RATE", "shop.config.TAX_RATE", "shop/config.py:7-7"),
    ],
    ids=["exact", "case-insensitive", "dotted-suffix", "prefix", "typo", "constant"],
)
def test_symbol_search(indexed: Indexed, query: str, title: str, where: str) -> None:
    results = search_symbols(indexed.session, indexed.repository.id, query, limit=5)

    assert results, f"no results for {query!r}"
    assert (results[0].title, location(results[0])) == (title, where)


def test_symbol_search_treats_like_wildcards_literally(indexed: Indexed) -> None:
    # `_` and `%` are wildcards in SQL LIKE. Unescaped, "_" would match every
    # symbol with a name at least one character long, and "%" every symbol.
    underscore = search_symbols(indexed.session, indexed.repository.id, "_", limit=50)
    percent = search_symbols(indexed.session, indexed.repository.id, "%", limit=50)

    assert underscore, "private names such as _sign should match"
    assert all(r.title.rsplit(".", 1)[-1].startswith("_") for r in underscore)
    assert percent == []


def test_symbol_search_ranks_exact_above_partial(indexed: Indexed) -> None:
    results = search_symbols(indexed.session, indexed.repository.id, "TokenError", limit=5)

    assert [r.title for r in results[:2]] == [
        "shop.auth.tokens.TokenError",
        "shop.auth.tokens.TokenExpiredError",
    ]
    assert results[0].score > results[1].score


def test_keyword_search_against_the_server(indexed: Indexed) -> None:
    results = search_keyword(indexed.store, indexed.repository.id, "validate_access_token", limit=3)

    assert location(results[0]) == "shop/auth/tokens.py:30-40"


def test_reindexing_replaces_instead_of_duplicating(indexed: Indexed) -> None:
    again = index_repository(indexed.session, indexed.store, indexed.embedder, indexed.repository)

    session, repo_id = indexed.session, indexed.repository.id
    chunks = session.scalar(select(func.count()).select_from(Chunk).where(Chunk.repo_id == repo_id))
    assert (again.files, again.symbols, again.chunks) == (
        indexed.stats.files,
        indexed.stats.symbols,
        indexed.stats.chunks,
    )
    assert chunks == indexed.stats.chunks


def test_api_lists_symbols_with_exact_lines(indexed: Indexed, client: TestClient) -> None:
    response = client.get(
        f"/repos/{indexed.repository.id}/symbols",
        params={"kind": "class", "path": "shop/auth/tokens.py"},
    )

    assert response.status_code == 200
    assert [(s["qualified_name"], s["start_line"], s["end_line"]) for s in response.json()] == [
        ("shop.auth.tokens.TokenError", 10, 11),
        ("shop.auth.tokens.TokenExpiredError", 14, 15),
    ]


@pytest.mark.parametrize("mode", ["symbol", "keyword", "semantic", "hybrid"])
def test_api_search_returns_file_and_lines_in_every_mode(
    indexed: Indexed, client: TestClient, mode: str
) -> None:
    response = client.get(
        "/search",
        params={"repo_id": indexed.repository.id, "q": "calculate_price", "mode": mode},
    )

    assert response.status_code == 200
    results = response.json()
    assert results, f"{mode} search returned nothing"
    assert {"path", "start_line", "end_line", "kind", "title", "score", "snippet"} <= set(
        results[0]
    )
    assert "shop/services/pricing.py" in {r["path"] for r in results}


def test_api_unknown_repository_is_404(client: TestClient) -> None:
    assert client.get("/repos/999999/symbols").status_code == 404
    assert client.get("/search", params={"repo_id": 999999, "q": "x"}).status_code == 404
    assert client.get("/repos/999999/file", params={"path": "x.py"}).status_code == 404


def test_api_search_reports_where_the_time_went(indexed: Indexed, client: TestClient) -> None:
    response = client.get(
        "/search",
        params={"repo_id": indexed.repository.id, "q": "how is a price calculated"},
    )

    stages = [entry.split(";")[0] for entry in response.headers["Server-Timing"].split(", ")]
    assert stages == ["embed_query", "vector_search", "keyword_search", "rerank"]


def test_api_serves_an_indexed_file_line_by_line(indexed: Indexed, client: TestClient) -> None:
    response = client.get(
        f"/repos/{indexed.repository.id}/file", params={"path": "shop/auth/tokens.py"}
    )

    assert response.status_code == 200
    body = response.json()
    assert (body["path"], body["language"]) == ("shop/auth/tokens.py", "python")
    # Line 10 of the file is entry 9: the same numbers the symbols and citations use.
    assert body["lines"][9].startswith("class TokenError(")


@pytest.mark.parametrize(
    "path",
    [
        "shop/auth/missing.py",
        # Real files, but not ones the index holds: nothing outside it is readable.
        "../../../pyproject.toml",
        "shop/../../../../README.md",
        str(ALEMBIC_INI),
    ],
)
def test_api_serves_no_file_outside_the_index(
    indexed: Indexed, client: TestClient, path: str
) -> None:
    response = client.get(f"/repos/{indexed.repository.id}/file", params={"path": path})

    assert response.status_code == 404


def test_benchmark_sources_are_checked_against_the_index(indexed: Indexed) -> None:
    benchmark = Benchmark(
        repository="sample",
        ref="-",
        commit="-",
        questions=(
            Question(
                id="known",
                category="concept",
                question="how is the price computed?",
                expected=(
                    ExpectedSource.parse("shop.services.pricing.calculate_price"),
                    ExpectedSource.parse("docs/auth.md::Authentication > Expiry"),
                ),
            ),
            Question(
                id="unknown",
                category="concept",
                question="?",
                expected=(
                    ExpectedSource.parse("shop.services.pricing.calculate_prise"),
                    ExpectedSource.parse("README.md::Authentication > Expiry"),
                ),
            ),
        ),
    )
    session, repo_id = indexed.session, indexed.repository.id

    assert unknown_sources(session, repo_id, benchmark) == [
        "unknown: shop.services.pricing.calculate_prise",
        "unknown: README.md::Authentication > Expiry",
    ]
    assert expected_paths(session, repo_id, benchmark) == {
        "known": {"shop/services/pricing.py", "docs/auth.md"},
        "unknown": {"README.md"},
    }


def hybrid(indexed: Indexed, query: str, *, rerank: bool = True) -> list[SearchResult]:
    engine = SearchEngine(indexed.store, indexed.embedder, LexicalReranker())
    return engine.search(
        indexed.session, indexed.repository.id, query, SearchMode.HYBRID, limit=5, rerank=rerank
    )


def test_hybrid_puts_an_exact_name_first_with_its_code(indexed: Indexed) -> None:
    results = hybrid(indexed, "PaymentService")

    assert results[0].title == "shop.services.payment.PaymentService"
    assert location(results[0]) == "shop/services/payment.py:15-34"
    assert results[0].snippet.startswith("class PaymentService(BaseService):")


def test_hybrid_follows_a_public_path_to_the_private_module(indexed: Indexed) -> None:
    # `shop/__init__.py` re-exports PaymentService from shop.services.payment.
    results = hybrid(indexed, "shop.PaymentService")

    assert results[0].title == "shop.services.payment.PaymentService"


def test_hybrid_survives_a_typo_in_a_name(indexed: Indexed) -> None:
    results = hybrid(indexed, "calculate_prise")

    assert results[0].title == "shop.services.pricing.calculate_price"


def test_hybrid_finds_a_name_mentioned_in_a_question(indexed: Indexed) -> None:
    for rerank in (False, True):
        results = hybrid(indexed, "What does validate_access_token check?", rerank=rerank)

        assert results[0].title == "shop.auth.tokens.validate_access_token"
        assert "hmac.compare_digest" in results[0].snippet


def test_hybrid_returns_a_constant_at_its_exact_line(indexed: Indexed) -> None:
    results = hybrid(indexed, "TAX_RATE")

    assert (results[0].title, results[0].kind) == ("shop.config.TAX_RATE", "variable")
    assert location(results[0]) == "shop/config.py:7-7"
    assert results[0].snippet == "TAX_RATE = 0.19"


def test_hybrid_answers_a_plain_question(indexed: Indexed) -> None:
    results = hybrid(indexed, "apply a discount coupon to an amount")

    assert results[0].title == "shop.services.pricing.apply_discount"


class ScriptedChat:
    """Stands in for the language model: replies with a fixed text."""

    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.prompts: list[str] = []

    def complete(self, system: str, user: str) -> str:
        self.prompts.append(user)
        return self.reply


def test_api_ask_returns_an_answer_with_checked_citations(
    indexed: Indexed, client: TestClient
) -> None:
    chat = ScriptedChat("It checks the signature and the expiry [1]. See also [99].")
    client.app.dependency_overrides[get_chat_model] = lambda: chat  # type: ignore[attr-defined]

    response = client.post(
        "/ask",
        json={"repo_id": indexed.repository.id, "question": "What does validate_access_token do?"},
    )

    assert response.status_code == 200
    body = response.json()
    # The model was shown the function the question names, as source 1.
    assert 'name="shop.auth.tokens.validate_access_token"' in chat.prompts[0]
    assert body["sources"][0]["title"] == "shop.auth.tokens.validate_access_token"
    # The citation of a source it was given is kept and resolved to file and lines ...
    assert body["answer"] == "It checks the signature and the expiry [1]. See also."
    # ... together with the code it points at, for a reader to check.
    assert body["citations"][0].pop("content").startswith("def validate_access_token(")
    assert body["citations"] == [
        {
            "number": 1,
            "path": "shop/auth/tokens.py",
            "start_line": 30,
            "end_line": 40,
            "kind": "function",
            "title": "shop.auth.tokens.validate_access_token",
            "url": None,
        }
    ]
    # ... and the invented one is removed and reported.
    assert body["rejected_citations"] == ["[99]"]
    assert body["grounded"] is True


def test_api_ask_reports_an_unreachable_model_as_unavailable(
    indexed: Indexed, client: TestClient
) -> None:
    class DownChat:
        def complete(self, system: str, user: str) -> str:
            raise LLMError("cannot reach the language model")

    client.app.dependency_overrides[get_chat_model] = DownChat  # type: ignore[attr-defined]

    response = client.post("/ask", json={"repo_id": indexed.repository.id, "question": "anything"})

    assert response.status_code == 503
    assert "cannot reach the language model" in response.json()["detail"]


def test_api_ask_unknown_repository_is_404(client: TestClient) -> None:
    assert client.post("/ask", json={"repo_id": 999999, "question": "x"}).status_code == 404


def edge_count(indexed: Indexed) -> int:
    count = indexed.session.scalar(
        select(func.count()).select_from(Edge).where(Edge.repo_id == indexed.repository.id)
    )
    assert count is not None
    return count


def test_indexing_stores_the_resolved_dependencies(indexed: Indexed) -> None:
    assert indexed.stats.edges > 0
    assert edge_count(indexed) == indexed.stats.edges


def edge_ids(indexed: Indexed) -> list[int]:
    return list(
        indexed.session.scalars(
            select(Edge.id).where(Edge.repo_id == indexed.repository.id).order_by(Edge.id)
        )
    )


def test_rebuilding_an_unchanged_graph_leaves_its_rows_alone(indexed: Indexed) -> None:
    before = edge_ids(indexed)

    rebuilt = rebuild_edges(indexed.session, indexed.repository.id)
    indexed.session.commit()

    assert rebuilt == len(before)
    assert edge_ids(indexed) == before


def test_rebuilding_the_graph_repairs_only_what_differs(indexed: Indexed) -> None:
    before = edge_ids(indexed)
    lost, kept, copied = before[0], before[1:], before[-1]
    # One edge goes missing and another is stored twice.
    session = indexed.session
    session.execute(delete(Edge).where(Edge.id == lost))
    twin = session.get(Edge, copied)
    assert twin is not None
    session.add(
        Edge(
            repo_id=twin.repo_id,
            source_symbol_id=twin.source_symbol_id,
            target_symbol_id=twin.target_symbol_id,
            kind=twin.kind,
            confidence=twin.confidence,
            file_id=twin.file_id,
            line=twin.line,
        )
    )
    session.flush()

    rebuilt = rebuild_edges(session, indexed.repository.id)
    session.commit()

    after = edge_ids(indexed)
    assert rebuilt == len(before) == len(after)
    # Every row that was right is the same row; the lost edge is back as a new one.
    assert after[:-1] == kept
    assert after[-1] > before[-1]


def test_the_graph_is_loaded_once_and_again_when_its_edges_change(indexed: Indexed) -> None:
    first = load_graph(indexed.session, indexed.repository.id)

    assert load_graph(indexed.session, indexed.repository.id) is first

    # An edge disappears, as when the file it is written in is deleted ...
    indexed.session.execute(delete(Edge).where(Edge.id == edge_ids(indexed)[0]))
    indexed.session.commit()
    without = load_graph(indexed.session, indexed.repository.id)
    assert without is not first

    # ... and comes back when the graph is resolved again.
    rebuild_edges(indexed.session, indexed.repository.id)
    indexed.session.commit()
    after = load_graph(indexed.session, indexed.repository.id)
    assert after is not without
    assert load_graph(indexed.session, indexed.repository.id) is after


def test_impact_from_the_database(indexed: Indexed) -> None:
    [symbol] = find_symbols(indexed.session, indexed.repository.id, "apply_discount")

    graph = DependencyGraph.load(indexed.session, indexed.repository.id)
    impact = graph.impact(symbol.id, depth=3)

    assert [(d.distance, d.symbol.qualified_name, d.confidence) for d in impact.dependents] == [
        (1, "shop.services.pricing.calculate_price", "exact"),
        (2, "shop.services.payment.PaymentService.charge", "import"),
        (2, "shop", "import"),
        (2, "shop.services.payment", "import"),
        (3, "shop.api.checkout", "import"),
    ]
    charge = impact.dependents[1]
    assert (charge.path, charge.line) == ("shop/services/payment.py", 26)


def test_api_impact_lists_dependents_with_where_and_how_sure(
    indexed: Indexed, client: TestClient
) -> None:
    response = client.get(
        "/impact",
        params={"repo_id": indexed.repository.id, "symbol": "calculate_price", "depth": 1},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["target"]["qualified_name"] == "shop.services.pricing.calculate_price"
    assert body["explanation"] is None
    assert body["dependents"][0] == {
        "symbol": {
            "kind": "method",
            "qualified_name": "shop.services.payment.PaymentService.charge",
            "path": "shop/services/payment.py",
            "start_line": 22,
            "end_line": 29,
            "is_test": False,
        },
        "distance": 1,
        "kind": "call",
        "via": "shop.services.pricing.calculate_price",
        "path": "shop/services/payment.py",
        "line": 26,
        "confidence": "import",
    }


def test_api_impact_can_explain_one_dependent_at_a_time(
    indexed: Indexed, client: TestClient
) -> None:
    chat = ScriptedChat("`charge` passes the order to `calculate_price` to get the amount [7].")
    client.app.dependency_overrides[get_chat_model] = lambda: chat  # type: ignore[attr-defined]

    response = client.get(
        "/impact",
        params={"repo_id": indexed.repository.id, "symbol": "calculate_price", "explain": "true"},
    )

    assert response.status_code == 200
    # One question, about the one function that calls it; the module that only
    # imports it is not asked about.
    (prompt,) = chat.prompts
    assert prompt.startswith('<code name="shop.services.payment.PaymentService.charge">')
    assert (
        "`shop.services.payment.PaymentService.charge` calls "
        "`shop.services.pricing.calculate_price` on line 26:"
    ) in prompt
    assert "calculate_price(" in prompt.split("on line 26:")[1].split("\n")[2]
    assert "is defined as `def calculate_price(" in prompt
    explanation = response.json()["explanation"]
    # What the graph established first; then the model's sentence, under the
    # number of the code it was written from and not the one the model gave.
    summary, description = explanation["answer"].split("\n\n")
    assert summary.startswith(
        "`shop.services.pricing.calculate_price` is used directly by "
        "`shop.services.payment.PaymentService.charge` [2]"
    )
    assert description == (
        "- `charge` passes the order to `calculate_price` to get the amount [2]."
    )
    assert explanation["citations"][0]["title"] == "shop.services.payment.PaymentService.charge"
    assert explanation["rejected_citations"] == []
    assert explanation["by_model"] is True


@pytest.mark.parametrize(
    "reply",
    [
        "The code does not show this.",
        "Changing `calculate_price` could cause wrong totals to be charged by `charge`.",
        "`charge` calls `calculate_price` and then `apply_tax` on what it returns.",
        "`charge` audits the order before anything else.",
    ],
    ids=["gives up", "says what might happen", "invents a function", "is about something else"],
)
def test_api_impact_falls_back_on_the_graph_when_the_model_says_nothing_usable(
    indexed: Indexed, client: TestClient, reply: str
) -> None:
    chat = ScriptedChat(reply)
    client.app.dependency_overrides[get_chat_model] = lambda: chat  # type: ignore[attr-defined]

    response = client.get(
        "/impact",
        params={"repo_id": indexed.repository.id, "symbol": "calculate_price", "explain": "true"},
    )

    explanation = response.json()["explanation"]
    assert explanation["by_model"] is False
    assert "\n" not in explanation["answer"]
    assert explanation["answer"].startswith(
        "`shop.services.pricing.calculate_price` is used directly by "
        "`shop.services.payment.PaymentService.charge` [2]"
    )
    assert "shop.services.payment.PaymentService.charge" in [
        c["title"] for c in explanation["citations"]
    ]


def test_api_impact_does_not_ask_the_model_about_something_nobody_uses(
    indexed: Indexed, client: TestClient
) -> None:
    chat = ScriptedChat("should never be asked")
    client.app.dependency_overrides[get_chat_model] = lambda: chat  # type: ignore[attr-defined]

    response = client.get(
        "/impact",
        params={"repo_id": indexed.repository.id, "symbol": "make_app", "explain": "true"},
    )

    assert chat.prompts == []
    explanation = response.json()["explanation"]
    assert explanation["by_model"] is False
    assert explanation["answer"] == (
        "Static analysis found nothing in the repository that depends on `shop.api.make_app`."
    )


def test_api_impact_unknown_symbol_is_404(indexed: Indexed, client: TestClient) -> None:
    response = client.get(
        "/impact", params={"repo_id": indexed.repository.id, "symbol": "no_such_thing"}
    )

    assert response.status_code == 404


def test_api_ask_answers_a_question_about_dependents_from_the_graph(
    indexed: Indexed, client: TestClient
) -> None:
    chat = ScriptedChat("`charge` passes the order to `calculate_price` to get the amount.")
    client.app.dependency_overrides[get_chat_model] = lambda: chat  # type: ignore[attr-defined]

    response = client.post(
        "/ask",
        json={
            "repo_id": indexed.repository.id,
            "question": "What could break if I modify calculate_price?",
        },
    )

    assert response.status_code == 200
    # The model was asked about a dependent the graph found, not handed search results.
    assert chat.prompts[0].startswith('<code name="shop.services.payment.PaymentService.charge">')
    assert response.json()["answer"].endswith("to get the amount [2].")
    assert response.json()["citations"][0]["title"] == "shop.services.payment.PaymentService.charge"


def test_api_ask_leaves_other_questions_to_search(indexed: Indexed, client: TestClient) -> None:
    chat = ScriptedChat("It totals the order [1].")
    client.app.dependency_overrides[get_chat_model] = lambda: chat  # type: ignore[attr-defined]

    client.post(
        "/ask",
        json={"repo_id": indexed.repository.id, "question": "What does calculate_price do?"},
    )

    assert "Static analysis" not in chat.prompts[0]


def test_reconciling_a_consistent_index_finds_nothing(indexed: Indexed) -> None:
    assert compare_code(indexed.session, indexed.store, indexed.repository.id).clean
    assert unowned(indexed.session, indexed.store) == {}


def test_reconciling_repairs_lost_and_stray_vectors(
    indexed: Indexed, sample_repo_path: Path
) -> None:
    repo_id = indexed.repository.id
    before = set(indexed.store.point_ids(repo_id))
    lost = sorted(before)[:3]
    indexed.store.delete_points(lost)
    # A vector no row accounts for, as a run cut off before its commit leaves behind.
    known = set(list_indexable_files(sample_repo_path))
    chunk = process_file(sample_repo_path, "shop/auth/tokens.py", known).chunks[0]
    stray = uuid.uuid4()
    indexed.store.upsert(
        [
            IndexedChunk(
                id=stray,
                repo_id=repo_id,
                chunk=chunk,
                dense=indexed.embedder.embed_documents([chunk.text])[0],
                sparse=sparse.document_vector(chunk.text),
            )
        ]
    )

    difference = compare_code(indexed.session, indexed.store, repo_id)
    assert difference.orphans == [stray]
    assert sorted(id for ids in difference.missing.values() for id in ids) == lost

    repair = repair_code(
        indexed.session, indexed.store, indexed.embedder, indexed.repository, difference
    )

    assert (repair.deleted, repair.embedded, repair.unrepaired) == (1, 3, {})
    assert set(indexed.store.point_ids(repo_id)) == before
    assert compare_code(indexed.session, indexed.store, repo_id).clean
    # The vectors written again are found like any other.
    assert search_keyword(indexed.store, repo_id, "calculate_price", 5)


def test_reconciling_does_not_guess_when_a_file_has_changed(indexed: Indexed) -> None:
    session, repo_id = indexed.session, indexed.repository.id
    lost = sorted(indexed.store.point_ids(repo_id))[0]
    path = session.scalar(
        select(File.path).join(Chunk, Chunk.file_id == File.id).where(Chunk.id == lost)
    )
    assert path is not None
    indexed.store.delete_points([lost])
    # The row describes other text than the file holds, as after an edit never indexed.
    session.execute(update(Chunk).where(Chunk.id == lost).values(content_hash="0" * 64))

    repair = repair_code(
        session,
        indexed.store,
        indexed.embedder,
        indexed.repository,
        compare_code(session, indexed.store, repo_id),
    )

    assert repair.embedded == 0
    assert repair.unrepaired == {path: "the file has changed since it was indexed"}

    # With the row as it was, the same repair succeeds.
    session.rollback()
    again = repair_code(
        session,
        indexed.store,
        indexed.embedder,
        indexed.repository,
        compare_code(session, indexed.store, repo_id),
    )
    assert (again.embedded, again.unrepaired) == (1, {})
    assert compare_code(session, indexed.store, repo_id).clean
