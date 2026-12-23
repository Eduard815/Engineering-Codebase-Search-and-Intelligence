"""History in the real stores: commits, pull requests and issues of a small git repository."""

import uuid
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from qdrant_client import models as qdrant
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from codesearch.api.app import create_app
from codesearch.api.deps import (
    get_chat_model,
    get_embedder,
    get_history_store,
    get_reranker,
    get_vector_store,
)
from codesearch.chunking.model import Chunk, ChunkKind
from codesearch.clients import get_qdrant
from codesearch.db.models import Commit, CommitFile, File, Issue, Repository
from codesearch.db.session import get_session_factory
from codesearch.graph.store import find_symbols
from codesearch.history.model import IssueInfo
from codesearch.history.search import changed_together, search_history, symbol_history
from codesearch.history.store import document_id, ingest_commits, ingest_issues
from codesearch.indexing import repositories, sparse
from codesearch.indexing.embedder import HashingEmbedder
from codesearch.indexing.pipeline import index_repository
from codesearch.indexing.reconcile import compare_history, repair_history
from codesearch.indexing.vector_store import IndexedChunk, VectorStore
from codesearch.search.reranker import LexicalReranker
from tests.git_support import GitRepo
from tests.support import TESTS

pytestmark = pytest.mark.integration

ALEMBIC_INI = TESTS.parent / "alembic.ini"

PRICING = '''
RATES = {"WELCOME": 0.1}


def calculate(lines, coupon=None):
    """Total of an order."""
    total = sum(lines)
    return round(total * (1 - discount(coupon)), 2)


def discount(coupon):
    return RATES.get(coupon, 0.0)
'''


TEST_WITH_TAX = (
    "from app.pricing import calculate\n\n\ndef test_it():\n    assert calculate([1]) == 1.19\n"
)


@dataclass
class History:
    session: Session
    repository: Repository
    code: VectorStore
    store: VectorStore
    collection: str
    embedder: HashingEmbedder
    shas: dict[str, str]


@pytest.fixture(scope="module")
def history(tmp_path_factory: pytest.TempPathFactory) -> Iterator[History]:
    command.upgrade(Config(ALEMBIC_INI), "head")
    root = tmp_path_factory.mktemp("widgets")
    repo = GitRepo(root)
    shas = {}

    repo.write("app/pricing.py", PRICING)
    repo.write(
        "tests/test_pricing.py",
        "from app.pricing import calculate\n\n\ndef test_it():\n    calculate([1])\n",
    )
    repo.write("README.md", "# Widgets\n\nPrices and coupons.\n")
    shas["add"] = repo.commit("Add pricing (#1)")

    repo.write(
        "app/pricing.py",
        PRICING.replace(
            "round(total * (1 - discount(coupon)), 2)",
            "round(total * (1 - discount(coupon)) * 1.19, 2)",
        ),
    )
    repo.write("tests/test_pricing.py", TEST_WITH_TAX)
    shas["rounding"] = repo.commit(
        "Fix rounding of totals (#2)\n\nTotals were rounded before tax was added."
    )

    repo.write(
        "README.md",
        "# Widgets\n\nPrices and coupons.\n\n## Coupons\n\nWELCOME gives ten percent.\n",
    )
    shas["docs"] = repo.commit("Document the coupon codes")

    repo.write(
        "app/pricing.py",
        PRICING.replace(
            "round(total * (1 - discount(coupon)), 2)",
            "round(total * (1 - discount(coupon)) * 1.19, 2)",
        ).replace("return RATES.get(coupon, 0.0)", "return RATES.get(coupon) or 0.0"),
    )
    repo.write(
        "tests/test_pricing.py",
        TEST_WITH_TAX + "\n\ndef test_coupon():\n    calculate([1], 'WELCOME')\n",
    )
    shas["lookup"] = repo.commit("Speed up discount lookup (#4)")

    repo.write("app/shipping.py", "def cost(weight):\n    return weight * 2\n")
    shas["shipping"] = repo.commit("Add shipping")

    suffix = uuid.uuid4().hex[:8]
    collection = f"test_history_{suffix}"
    code = VectorStore(get_qdrant(), f"test_history_code_{suffix}")
    store = VectorStore(get_qdrant(), collection)
    embedder = HashingEmbedder()

    with get_session_factory()() as session:
        repository = repositories.register(
            session, f"widgets-{suffix}", "https://github.com/acme/widgets", root
        )
        session.commit()
        index_repository(session, code, embedder, repository)
        try:
            yield History(session, repository, code, store, collection, embedder, shas)
        finally:
            session.rollback()
            session.delete(repository)
            session.commit()
            for name in (collection, f"test_history_code_{suffix}"):
                if get_qdrant().collection_exists(name):
                    get_qdrant().delete_collection(name)


def count(history: History, model: Any) -> int:
    value = history.session.scalar(
        select(func.count()).select_from(model).where(model.repo_id == history.repository.id)
    )
    return int(value or 0)


def points(history: History) -> int:
    return (
        get_qdrant()
        .count(
            history.collection,
            count_filter=qdrant.Filter(
                must=[
                    qdrant.FieldCondition(
                        key="repo_id", match=qdrant.MatchValue(value=history.repository.id)
                    )
                ]
            ),
        )
        .count
    )


def search(history: History, query: str, limit: int = 5) -> list[tuple[str, str]]:
    results = search_history(
        history.store, history.embedder, LexicalReranker(), history.repository.id, query, limit
    )
    return [(result.path, result.title) for result in results]


def test_commits_are_stored_with_their_files_and_indexed(history: History) -> None:
    stats = ingest_commits(
        history.session, history.store, history.embedder, history.repository, limit=100
    )
    history.session.commit()

    assert (stats.commits, stats.documents_embedded) == (5, 5)
    assert count(history, Commit) == 5
    assert count(history, CommitFile) == 3 + 2 + 1 + 2 + 1
    assert points(history) == 5
    rounding = history.session.scalar(select(Commit).where(Commit.sha == history.shas["rounding"]))
    assert rounding is not None
    assert (rounding.pull_number, rounding.files_changed, rounding.author) == (2, 2, "Test Author")
    assert rounding.body == "Totals were rounded before tax was added."


def test_reading_the_history_again_adds_nothing(history: History) -> None:
    stats = ingest_commits(
        history.session, history.store, history.embedder, history.repository, limit=100
    )

    assert (stats.commits, stats.documents_embedded) == (0, 0)
    assert count(history, Commit) == 5 and points(history) == 5


def test_a_commit_is_found_by_what_its_message_says(history: History) -> None:
    found = search(history, "totals rounded before tax")

    assert found[0] == (f"commit:{history.shas['rounding']}", "Fix rounding of totals (#2)")


def test_a_commit_is_found_by_a_file_it_changed(history: History) -> None:
    found = search(history, "shipping.py")

    assert found[0][0] == f"commit:{history.shas['shipping']}"


def test_the_history_of_a_function_lists_only_the_commits_that_changed_it(
    history: History,
) -> None:
    [symbol] = find_symbols(history.session, history.repository.id, "calculate")

    commits = symbol_history(
        history.session, history.repository, "app/pricing.py", symbol.start_line, symbol.end_line
    )

    # "Speed up discount lookup" changed the same file, but not this function.
    assert [c.subject for c in commits] == ["Fix rounding of totals (#2)", "Add pricing (#1)"]
    assert commits[0].pull_number == 2
    assert commits[0].url == (f"https://github.com/acme/widgets/commit/{history.shas['rounding']}")


def test_files_that_change_together_are_found_in_the_history(history: History) -> None:
    together = changed_together(history.session, history.repository.id, "app/pricing.py")

    # Three commits changed pricing.py, and its test changed in every one of them.
    # The README changed with it once, which is below the threshold.
    assert [(c.path, c.together, c.commits) for c in together] == [("tests/test_pricing.py", 3, 3)]
    assert changed_together(history.session, history.repository.id, "app/shipping.py") == []


WHEN = datetime(2024, 3, 1, tzinfo=UTC)


def issue_info(number: int, pull: bool, title: str, body: str, **changes: object) -> IssueInfo:
    info = IssueInfo(
        number=number,
        is_pull_request=pull,
        title=title,
        body=body,
        state="merged" if pull else "closed",
        author="ada",
        created_at=WHEN,
        updated_at=WHEN,
        closed_at=WHEN,
        url=f"https://github.com/acme/widgets/{'pull' if pull else 'issues'}/{number}",
        labels=["bug"],
    )
    return replace(info, **changes)  # type: ignore[arg-type]


class FakeGitHub:
    def __init__(self, issues: list[IssueInfo]) -> None:
        self._issues = issues
        self.since: list[datetime | None] = []

    def issues(self, owner: str, name: str, since: datetime | None = None) -> Iterator[IssueInfo]:
        assert (owner, name) == ("acme", "widgets")
        self.since.append(since)
        return iter([i for i in self._issues if since is None or i.updated_at >= since])


ISSUES = [
    issue_info(2, True, "Fix rounding of totals", "The total must include tax first."),
    issue_info(3, False, "Coupons are case sensitive", "welcome and WELCOME should both work."),
    issue_info(
        99, True, "Rewrite everything", "Later work.", created_at=WHEN + timedelta(days=900)
    ),
]


def test_issues_and_pull_requests_are_stored_and_tied_to_their_commits(history: History) -> None:
    client = FakeGitHub(ISSUES)

    stats = ingest_issues(
        history.session,
        history.store,
        history.embedder,
        history.repository,
        client,  # type: ignore[arg-type]
        until=WHEN + timedelta(days=30),
    )
    history.session.commit()

    # #99 was opened after the indexed code and is left out.
    assert (stats.issues, stats.pull_requests, stats.documents_embedded) == (1, 1, 2)
    assert count(history, Issue) == 2
    assert points(history) == 5 + 2
    found = search_history(
        history.store,
        history.embedder,
        LexicalReranker(),
        history.repository.id,
        "pull request total must include tax",
        3,
    )
    assert found[0].path == "pull:2"
    # The pull request's document names the commit it merged as and the files it changed.
    assert f"Merged as commit {history.shas['rounding'][:12]}" in found[0].snippet
    assert "Files changed: app/pricing.py, tests/test_pricing.py" in found[0].snippet


def test_only_changed_issues_are_redone_and_never_duplicated(history: History) -> None:
    unchanged = FakeGitHub(ISSUES)
    stats = ingest_issues(
        history.session,
        history.store,
        history.embedder,
        history.repository,
        unchanged,  # type: ignore[arg-type]
        until=WHEN + timedelta(days=30),
    )
    # Asked only for what was updated since the newest one stored; that one comes
    # back (the API's `since` is inclusive) and is recognised as already known.
    assert unchanged.since == [WHEN]
    assert (stats.issues, stats.pull_requests, stats.documents_embedded) == (0, 0, 0)

    edited = replace(
        ISSUES[1], title="Coupons should ignore case", updated_at=WHEN + timedelta(days=1)
    )
    stats = ingest_issues(
        history.session,
        history.store,
        history.embedder,
        history.repository,
        FakeGitHub([edited]),  # type: ignore[arg-type]
    )
    history.session.commit()

    assert (stats.issues, stats.documents_embedded) == (0, 1)
    assert count(history, Issue) == 2 and points(history) == 7
    assert ("issue:3", "Coupons should ignore case") in search(history, "coupons ignore case")


class ScriptedChat:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.prompts: list[str] = []

    def complete(self, system: str, user: str) -> str:
        self.prompts.append(user)
        return self.reply


@pytest.fixture
def client(history: History) -> Iterator[TestClient]:
    app = create_app()
    app.dependency_overrides[get_vector_store] = lambda: history.code
    app.dependency_overrides[get_history_store] = lambda: history.store
    app.dependency_overrides[get_embedder] = lambda: history.embedder
    app.dependency_overrides[get_reranker] = LexicalReranker
    with TestClient(app) as test_client:
        yield test_client


def test_api_searches_history(history: History, client: TestClient) -> None:
    response = client.get(
        "/history/search",
        params={"repo_id": history.repository.id, "q": "totals rounded before tax", "limit": 2},
    )

    assert response.status_code == 200
    top = response.json()[0]
    assert top["kind"] == "commit"
    assert top["reference"] == f"commit {history.shas['rounding'][:12]}"
    assert top["title"] == "Fix rounding of totals (#2)"
    assert top["url"] == f"https://github.com/acme/widgets/commit/{history.shas['rounding']}"


def test_api_gives_the_history_of_a_symbol(history: History, client: TestClient) -> None:
    response = client.get(
        "/history/symbol", params={"repo_id": history.repository.id, "symbol": "discount"}
    )

    assert response.status_code == 200
    body = response.json()
    # There is no app/__init__.py in this repository, so the module is `pricing`.
    assert (body["qualified_name"], body["path"]) == ("pricing.discount", "app/pricing.py")
    assert [c["subject"] for c in body["commits"]] == [
        "Speed up discount lookup (#4)",
        "Add pricing (#1)",
    ]
    assert (
        client.get(
            "/history/symbol", params={"repo_id": history.repository.id, "symbol": "nothing_here"}
        ).status_code
        == 404
    )


def test_api_impact_includes_what_history_knows(history: History, client: TestClient) -> None:
    response = client.get(
        "/impact", params={"repo_id": history.repository.id, "symbol": "discount"}
    )

    assert response.status_code == 200
    assert response.json()["changed_together"] == [
        {"path": "tests/test_pricing.py", "together": 3, "commits": 3}
    ]


def test_api_ask_answers_a_question_about_the_past_from_history(
    history: History, client: TestClient
) -> None:
    chat = ScriptedChat("Totals were rounded before tax was added, which was wrong [1].")
    client.app.dependency_overrides[get_chat_model] = lambda: chat  # type: ignore[attr-defined]

    response = client.post(
        "/ask",
        json={
            "repo_id": history.repository.id,
            "question": "Why was the rounding of totals changed?",
        },
    )

    assert response.status_code == 200
    # The model was shown history, named by reference rather than by file and line.
    assert 'location="commit ' in chat.prompts[0] or 'location="pull request #2"' in chat.prompts[0]
    [citation] = response.json()["citations"]
    assert citation["kind"] in ("commit", "pull")
    assert citation["url"].startswith("https://github.com/acme/widgets/")
    assert (citation["start_line"], citation["end_line"]) == (0, 0)


def test_api_ask_still_answers_code_questions_from_the_code(
    history: History, client: TestClient
) -> None:
    chat = ScriptedChat("It sums the lines and applies the discount [1].")
    client.app.dependency_overrides[get_chat_model] = lambda: chat  # type: ignore[attr-defined]

    response = client.post(
        "/ask", json={"repo_id": history.repository.id, "question": "How is the total calculated?"}
    )

    [citation] = response.json()["citations"]
    assert citation["path"] == "app/pricing.py"
    assert citation["url"] is None


def test_a_repository_without_history_searches_nothing(history: History) -> None:
    empty = VectorStore(get_qdrant(), f"never_created_{uuid.uuid4().hex[:8]}")

    assert search_history(empty, history.embedder, None, history.repository.id, "anything", 5) == []


def test_removed_files_do_not_count_as_changing_together(history: History) -> None:
    # tests/test_pricing.py exists in the index; a path that no longer does is ignored.
    stored = set(
        history.session.scalars(select(File.path).where(File.repo_id == history.repository.id))
    )
    together = changed_together(
        history.session, history.repository.id, "app/pricing.py", at_least=1
    )

    assert {c.path for c in together} <= stored
    assert Path("tests/test_pricing.py").as_posix() in {c.path for c in together}


def test_reconciling_history_repairs_lost_and_stray_documents(history: History) -> None:
    session, repo_id = history.session, history.repository.id
    ingest_commits(session, history.store, history.embedder, history.repository, limit=100)
    session.commit()
    assert compare_history(session, history.store, repo_id).clean

    before = set(history.store.point_ids(repo_id))
    lost = sorted(before - {document_id(repo_id, f"commit:{history.shas['add']}")})[:2]
    lost.append(document_id(repo_id, f"commit:{history.shas['add']}"))
    history.store.delete_points(lost)
    text = "a document of a commit that was never stored"
    stray = uuid.uuid4()
    history.store.upsert(
        [
            IndexedChunk(
                id=stray,
                repo_id=repo_id,
                chunk=Chunk(ChunkKind.COMMIT, "commit:0000", "stray", 0, 0, text, text),
                dense=history.embedder.embed_documents([text])[0],
                sparse=sparse.document_vector(text),
            )
        ]
    )

    difference = compare_history(session, history.store, repo_id)
    assert difference.orphans == [stray]
    assert sorted(id for ids in difference.missing.values() for id in ids) == sorted(lost)
    assert f"commit:{history.shas['add']}" in difference.missing

    repair = repair_history(
        session, history.store, history.embedder, history.repository, difference
    )

    assert (repair.deleted, repair.embedded, repair.unrepaired) == (1, 3, {})
    assert set(history.store.point_ids(repo_id)) == before
    assert compare_history(session, history.store, repo_id).clean
