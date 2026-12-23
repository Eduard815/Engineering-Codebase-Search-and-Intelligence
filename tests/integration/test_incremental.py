"""An index updated commit by commit must equal one built from scratch at the same commit.

A small git repository is taken through a series of commits. After each one,
one index is updated incrementally and compared, row for row and vector for
vector, with a second index built from nothing.
"""

import subprocess
import uuid
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from textwrap import dedent
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from qdrant_client import models as qdrant
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, aliased

from codesearch import worker
from codesearch.api.app import create_app
from codesearch.api.deps import get_job_queue
from codesearch.clients import get_qdrant, get_redis
from codesearch.config import get_settings
from codesearch.db.models import (
    Binding,
    Chunk,
    Edge,
    File,
    Import,
    IndexRun,
    Reference,
    Repository,
    Symbol,
)
from codesearch.db.session import get_session_factory
from codesearch.indexing import repositories
from codesearch.indexing.embedder import HashingEmbedder
from codesearch.indexing.pipeline import IndexStats, index_repository, update_repository
from codesearch.indexing.sync import sync_repository
from codesearch.indexing.vector_store import VectorStore
from codesearch.jobs import RedisDeliveries
from tests.support import TESTS

pytestmark = pytest.mark.integration

ALEMBIC_INI = TESTS.parent / "alembic.ini"


class CountingEmbedder(HashingEmbedder):
    """Counts the texts it is asked to embed, to check that unchanged code is not redone."""

    def __init__(self) -> None:
        super().__init__()
        self.embedded = 0

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        self.embedded += len(texts)
        return super().embed_documents(texts)


class GitRepo:
    def __init__(self, root: Path) -> None:
        self.root = root
        self._git("init", "--quiet", "--initial-branch=main")

    def _git(self, *args: str) -> None:
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=Test",
                "-c",
                "user.email=test@example.com",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "core.autocrlf=false",
                *args,
            ],
            cwd=self.root,
            check=True,
            capture_output=True,
        )

    def write(self, path: str, text: str) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(dedent(text).lstrip("\n"), encoding="utf-8", newline="\n")

    def delete(self, path: str) -> None:
        (self.root / path).unlink()

    def move(self, source: str, destination: str) -> None:
        self._git("mv", source, destination)

    def commit(self, message: str) -> None:
        self._git("add", "-A")
        self._git("commit", "--quiet", "--allow-empty", "-m", message)


@dataclass
class Environment:
    session: Session
    store: VectorStore
    collection: str
    embedder: CountingEmbedder
    repo: GitRepo
    incremental: Repository


@pytest.fixture
def env(tmp_path: Path) -> Iterator[Environment]:
    command.upgrade(Config(ALEMBIC_INI), "head")
    suffix = uuid.uuid4().hex[:8]
    collection = f"test_incremental_{suffix}"
    store = VectorStore(get_qdrant(), collection)
    repo = GitRepo(tmp_path)
    created: list[Repository] = []

    with get_session_factory()() as session:
        incremental = repositories.register(session, f"inc-{suffix}", str(tmp_path), tmp_path)
        created.append(incremental)
        # Committed, so that a worker task with a session of its own can see it.
        session.commit()
        environment = Environment(session, store, collection, CountingEmbedder(), repo, incremental)
        environment.created = created  # type: ignore[attr-defined]
        try:
            yield environment
        finally:
            session.rollback()
            for repository in created:
                session.delete(repository)
            session.commit()
            # The second is the history collection the worker test writes to.
            for name in (collection, f"{collection}_history"):
                if get_qdrant().collection_exists(name):
                    get_qdrant().delete_collection(name)


def snapshot(env: Environment, repo_id: int) -> dict[str, Any]:
    """Everything the index holds for a repository, in a form that does not depend on row ids."""
    session = env.session

    def rows(statement: Any) -> list[tuple[Any, ...]]:
        # Rows hold None next to strings (an import without an alias), which do not compare.
        return sorted(
            (tuple(row) for row in session.execute(statement)),
            key=lambda row: tuple("" if value is None else str(value) for value in row),
        )

    source, target, source_file, target_file, written_in = (
        aliased(Symbol),
        aliased(Symbol),
        aliased(File),
        aliased(File),
        aliased(File),
    )
    points, _ = get_qdrant().scroll(
        env.collection,
        scroll_filter=qdrant.Filter(
            must=[qdrant.FieldCondition(key="repo_id", match=qdrant.MatchValue(value=repo_id))]
        ),
        limit=10_000,
        with_payload=True,
        with_vectors=True,
    )

    def point(p: qdrant.Record) -> tuple[Any, ...]:
        payload = dict(p.payload or {})
        payload.pop("repo_id")
        vectors: Any = p.vector
        sparse = vectors["bm25"]
        return (
            tuple(sorted(payload.items())),
            tuple(round(value, 6) for value in vectors["dense"]),
            tuple(sorted(zip(sparse.indices, (round(v, 6) for v in sparse.values), strict=True))),
        )

    return {
        "files": rows(
            select(
                File.path,
                File.language,
                File.module_name,
                File.content_hash,
                File.line_count,
                File.has_errors,
            ).where(File.repo_id == repo_id)
        ),
        "symbols": rows(
            select(
                File.path,
                Symbol.kind,
                Symbol.name,
                Symbol.qualified_name,
                Symbol.signature,
                Symbol.docstring,
                Symbol.start_line,
                Symbol.end_line,
                Symbol.parent,
            )
            .join(File, File.id == Symbol.file_id)
            .where(Symbol.repo_id == repo_id)
        ),
        "imports": rows(
            select(
                File.path,
                Import.module,
                Import.name,
                Import.alias,
                Import.level,
                Import.line,
                Import.scope,
            )
            .join(File, File.id == Import.file_id)
            .where(Import.repo_id == repo_id)
        ),
        "bindings": rows(
            select(File.path, Binding.scope, Binding.name, Binding.type, Binding.line)
            .join(File, File.id == Binding.file_id)
            .where(Binding.repo_id == repo_id)
        ),
        "references": rows(
            select(File.path, Reference.kind, Reference.target, Reference.line, Reference.source)
            .join(File, File.id == Reference.file_id)
            .where(Reference.repo_id == repo_id)
        ),
        "chunks": rows(
            select(
                File.path,
                Chunk.kind,
                Chunk.title,
                Chunk.start_line,
                Chunk.end_line,
                Chunk.content,
                Chunk.content_hash,
            )
            .join(File, File.id == Chunk.file_id)
            .where(Chunk.repo_id == repo_id)
        ),
        "edges": rows(
            select(
                source_file.path,
                source.qualified_name,
                source.start_line,
                target_file.path,
                target.qualified_name,
                target.start_line,
                Edge.kind,
                Edge.confidence,
                written_in.path,
                Edge.line,
            )
            .join(source, source.id == Edge.source_symbol_id)
            .join(target, target.id == Edge.target_symbol_id)
            .join(source_file, source_file.id == source.file_id)
            .join(target_file, target_file.id == target.file_id)
            .join(written_in, written_in.id == Edge.file_id)
            .where(Edge.repo_id == repo_id)
        ),
        "points": sorted(point(p) for p in points),
        # The vector index and Postgres must hold exactly the same chunks.
        "ids_agree": sorted(str(p.id) for p in points)
        == sorted(
            str(id) for id in session.scalars(select(Chunk.id).where(Chunk.repo_id == repo_id))
        ),
    }


def assert_same_as_a_fresh_index(env: Environment, step: str) -> None:
    fresh = repositories.register(
        env.session, f"full-{uuid.uuid4().hex[:8]}", str(env.repo.root), env.repo.root
    )
    env.created.append(fresh)  # type: ignore[attr-defined]
    index_repository(env.session, env.store, HashingEmbedder(), fresh)

    incremental = snapshot(env, env.incremental.id)
    scratch = snapshot(env, fresh.id)
    assert incremental["ids_agree"] and scratch["ids_agree"], step
    parts = ("files", "symbols", "imports", "references", "bindings", "chunks", "edges", "points")
    for part in parts:
        assert incremental[part] == scratch[part], f"{step}: {part} differ"
    assert env.incremental.indexed_commit == fresh.indexed_commit, step


def update(env: Environment) -> IndexStats:
    before = env.embedder.embedded
    stats = update_repository(env.session, env.store, env.embedder, env.incremental)
    assert env.embedder.embedded - before == stats.chunks_embedded
    return stats


CORE = '''
"""Core arithmetic."""

LIMIT = 10


def double(x):
    return x * 2


def triple(x):
    return x * 3


class Counter:
    """Counts things."""

    step = 1

    def bump(self, value):
        return double(value) + self.step

    def reset(self):
        return 0
'''


def test_incremental_updates_equal_a_full_index_after_every_commit(env: Environment) -> None:
    repo = env.repo
    steps: list[tuple[str, Callable[[], None], Callable[[IndexStats], None]]] = []

    def step(name: str, change: Callable[[], None], check: Callable[[IndexStats], None]) -> None:
        steps.append((name, change, check))

    # --- the history -----------------------------------------------------------
    def initial() -> None:
        repo.write("app/__init__.py", "from .core import double\n")
        repo.write("app/core.py", CORE)
        repo.write(
            "app/util.py", "from app.core import triple\n\n\ndef nine():\n    return triple(3)\n"
        )
        repo.write("scripts/run.py", "from app.core import Counter\n\nCounter().bump(1)\n")
        repo.write("README.md", "# App\n\nIntro.\n\n## Usage\n\nCall it.\n\n## Notes\n\nNone.\n")

    def check_initial(stats: IndexStats) -> None:
        assert (stats.files_added, stats.files_modified, stats.files_deleted) == (5, 0, 0)
        assert stats.chunks_embedded == stats.chunks > 0
        assert stats.from_commit is None and stats.to_commit is not None

    step("initial commit", initial, check_initial)

    def edit_one_function() -> None:
        repo.write("app/core.py", CORE.replace("return x * 3", "return x + x + x"))

    def check_one_function(stats: IndexStats) -> None:
        assert (stats.files_added, stats.files_modified, stats.files_deleted) == (0, 1, 0)
        assert stats.files_unchanged == 4
        # Only `triple` has new text. Everything else in the file keeps its vectors.
        assert stats.chunks_embedded == 1
        assert stats.chunks_reused == stats.chunks - 1 > 0
        assert stats.from_commit != stats.to_commit

    step("edit the body of one function", edit_one_function, check_one_function)

    def insert_at_the_top() -> None:
        text = CORE.replace("return x * 3", "return x + x + x")
        repo.write(
            "app/core.py",
            text.replace("LIMIT = 10\n", "LIMIT = 10\n\n\ndef zero():\n    return 0\n"),
        )

    def check_insert(stats: IndexStats) -> None:
        # The new function, and the module outline that now lists it. Every
        # other chunk moved down four lines but reads the same.
        assert stats.chunks_embedded == 2
        assert stats.chunks_reused > 0

    step("insert a function above the others", insert_at_the_top, check_insert)

    def add_and_delete() -> None:
        repo.write(
            "app/extra.py", "from .core import Counter\n\n\ndef make():\n    return Counter()\n"
        )
        repo.delete("app/util.py")

    def check_add_delete(stats: IndexStats) -> None:
        assert (stats.files_added, stats.files_modified, stats.files_deleted) == (1, 0, 1)
        assert stats.chunks_deleted > 0

    step("add one file, delete another", add_and_delete, check_add_delete)

    def rename() -> None:
        repo.move("app/core.py", "app/engine.py")
        repo.write("app/__init__.py", "from .engine import double\n")
        repo.write(
            "app/extra.py", "from .engine import Counter\n\n\ndef make():\n    return Counter()\n"
        )
        repo.write("scripts/run.py", "from app.engine import Counter\n\nCounter().bump(1)\n")

    def check_rename(stats: IndexStats) -> None:
        assert (stats.files_added, stats.files_deleted) == (1, 1)

    step("rename a module and fix its importers", rename, check_rename)

    def become_a_package() -> None:
        repo.write("scripts/__init__.py", "")

    def check_package(stats: IndexStats) -> None:
        # scripts/run.py was not edited, but it is now `scripts.run`, not `run`:
        # its symbols are renamed, so it has to be redone.
        assert stats.files_added == 1
        assert stats.files_modified == 1

    step("add an __init__.py next to an untouched file", become_a_package, check_package)

    def edit_docs() -> None:
        repo.write("README.md", "# App\n\nIntro.\n\n## Usage\n\nCall it twice.\n")

    def check_docs(stats: IndexStats) -> None:
        assert stats.files_modified == 1
        assert stats.chunks_embedded == 1  # the Usage section
        assert stats.chunks_deleted == 1  # the Notes section is gone

    step("edit one documentation section, remove another", edit_docs, check_docs)

    def nothing_indexable() -> None:
        repo.write("data.json", "{}\n")

    def check_nothing(stats: IndexStats) -> None:
        assert (stats.files_added, stats.files_modified, stats.files_deleted) == (0, 0, 0)
        assert (stats.chunks_embedded, stats.chunks_reused, stats.chunks_deleted) == (0, 0, 0)

    step("commit that touches nothing indexed", nothing_indexable, check_nothing)

    # --- walk through it -------------------------------------------------------
    for name, change, check in steps:
        change()
        repo.commit(name)
        check(update(env))
        assert_same_as_a_fresh_index(env, name)

    # Updating again with nothing new is a no-op: nothing embedded, and the graph
    # not resolved again (its rows are the same rows, not equal new ones).
    edge_ids = select(Edge.id).where(Edge.repo_id == env.incremental.id).order_by(Edge.id)
    before = list(env.session.scalars(edge_ids))
    again = update(env)
    assert (again.files_added, again.files_modified, again.files_deleted) == (0, 0, 0)
    assert again.chunks_embedded == 0
    assert before and list(env.session.scalars(edge_ids)) == before
    assert again.edges == len(before)
    assert_same_as_a_fresh_index(env, "nothing new")


def test_uncommitted_edits_are_picked_up_too(env: Environment) -> None:
    env.repo.write("app/core.py", CORE)
    env.repo.commit("initial")
    update(env)

    # Edited but not committed: git reports no difference between commits, so
    # the update has to notice by comparing file contents.
    env.repo.write("app/core.py", CORE.replace("return x * 2", "return x + x"))
    stats = update(env)

    assert stats.files_modified == 1
    assert stats.chunks_embedded == 1
    assert_same_as_a_fresh_index(env, "uncommitted edit")


def test_a_rewritten_history_falls_back_to_comparing_contents(env: Environment) -> None:
    env.repo.write("app/core.py", CORE)
    env.repo.commit("initial")
    update(env)

    # As after a force-push: the index remembers a commit the repository no longer has.
    env.incremental.indexed_commit = "0" * 40
    env.session.commit()
    env.repo.write("app/core.py", CORE.replace("return 0", "return -1"))
    env.repo.commit("amended")
    stats = update(env)

    assert stats.files_modified == 1
    assert_same_as_a_fresh_index(env, "rewritten history")


TYPED = """
class Gateway:
    def submit(self, amount):
        return amount


class Other:
    def submit(self, amount):
        return -amount


def pay(gateway: Gateway, amount):
    return gateway.submit(amount)
"""


def test_parsing_everything_again_fills_in_what_an_older_parser_left_out(
    env: Environment,
) -> None:
    env.repo.write("app/core.py", CORE)
    env.repo.write("app/pay.py", TYPED)
    env.repo.commit("initial")
    update(env)

    # As an index made before the parser recorded what type a name holds.
    repo_id = env.incremental.id
    env.session.execute(delete(Binding).where(Binding.repo_id == repo_id))
    env.session.commit()
    assert update(env).files_modified == 0

    before = env.embedder.embedded
    stats = update_repository(env.session, env.store, env.embedder, env.incremental, reparse=True)

    assert stats.files_modified == 2
    assert stats.chunks_embedded == 0 and env.embedder.embedded == before
    bindings = select(func.count()).select_from(Binding).where(Binding.repo_id == repo_id)
    assert env.session.scalar(bindings)
    assert_same_as_a_fresh_index(env, "parsed again")


# --- runs, the queue and the worker ---------------------------------------------


def runs_of(env: Environment) -> list[IndexRun]:
    return list(
        env.session.scalars(
            select(IndexRun).where(IndexRun.repo_id == env.incremental.id).order_by(IndexRun.id)
        )
    )


def test_every_sync_is_recorded_with_what_it_did(env: Environment) -> None:
    env.repo.write("app/core.py", CORE)
    env.repo.commit("initial")
    sync_repository(env.session, env.store, env.embedder, env.incremental)
    env.repo.write("app/core.py", CORE.replace("return x * 2", "return x + x"))
    env.repo.commit("edit")
    sync_repository(env.session, env.store, env.embedder, env.incremental)

    first, second = runs_of(env)
    assert (first.kind, first.status, first.from_commit) == ("incremental", "succeeded", None)
    assert first.files_added == 1 and first.chunks_embedded > 1
    assert (second.status, second.files_modified, second.chunks_embedded) == ("succeeded", 1, 1)
    assert second.from_commit == first.to_commit != second.to_commit
    assert second.chunks_reused > 0
    assert second.finished_at is not None and second.seconds is not None


def test_a_failed_sync_is_recorded_and_leaves_the_index_as_it_was(env: Environment) -> None:
    env.repo.write("app/core.py", CORE)
    env.repo.commit("initial")
    sync_repository(env.session, env.store, env.embedder, env.incremental)
    before = snapshot(env, env.incremental.id)
    commit_before = env.incremental.indexed_commit

    class BrokenEmbedder(HashingEmbedder):
        def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
            raise RuntimeError("the GPU went away")

    env.repo.write("app/core.py", CORE.replace("return x * 2", "return x + x"))
    env.repo.commit("edit")
    with pytest.raises(RuntimeError, match="the GPU went away"):
        sync_repository(env.session, env.store, BrokenEmbedder(), env.incremental)

    failed = runs_of(env)[-1]
    assert (failed.status, failed.error) == ("failed", "RuntimeError: the GPU went away")
    env.session.refresh(env.incremental)
    assert env.incremental.indexed_commit == commit_before
    assert snapshot(env, env.incremental.id) == before

    # The next attempt, with a working embedder, catches up.
    sync_repository(env.session, env.store, env.embedder, env.incremental)
    assert runs_of(env)[-1].status == "succeeded"
    assert_same_as_a_fresh_index(env, "after a failed run")


def test_the_worker_task_updates_the_index(
    env: Environment, monkeypatch: pytest.MonkeyPatch
) -> None:
    env.repo.write("app/core.py", CORE)
    env.repo.commit("initial")
    history_collection = f"{env.collection}_history"
    settings = get_settings().model_copy(
        update={
            "qdrant_collection": env.collection,
            "qdrant_history_collection": history_collection,
        }
    )
    monkeypatch.setattr(worker, "get_settings", lambda: settings)
    monkeypatch.setattr(worker, "_embedder", lambda: env.embedder)

    # `apply` runs the task in this process, through Celery's task machinery.
    result = worker.sync_repository_task.apply(args=(env.incremental.id,)).get()

    assert result["files_added"] == 1
    assert result["chunks_embedded"] > 1
    env.session.refresh(env.incremental)
    assert env.incremental.indexed_commit == result["to_commit"]
    assert_same_as_a_fresh_index(env, "after the worker task")


def test_the_worker_task_survives_a_deleted_repository() -> None:
    result = worker.sync_repository_task.apply(args=(999_999_999,)).get()

    assert result == {"status": "repository no longer exists"}


def test_redis_remembers_webhook_deliveries() -> None:
    deliveries = RedisDeliveries(get_redis())
    delivery = f"test-{uuid.uuid4()}"

    assert deliveries.first_time(delivery) is True
    assert deliveries.first_time(delivery) is False
    assert deliveries.first_time(f"test-{uuid.uuid4()}") is True


class RecordingQueue:
    def __init__(self) -> None:
        self.jobs: list[tuple[int, str | None, bool]] = []

    def enqueue_sync(self, repo_id: int, ref: str | None = None, *, full: bool = False) -> str:
        self.jobs.append((repo_id, ref, full))
        return "job-1"


def test_api_queues_a_sync_and_lists_runs(env: Environment) -> None:
    env.repo.write("app/core.py", CORE)
    env.repo.commit("initial")
    sync_repository(env.session, env.store, env.embedder, env.incremental)
    queue = RecordingQueue()
    app = create_app()
    app.dependency_overrides[get_job_queue] = lambda: queue
    client = TestClient(app)
    repo_id = env.incremental.id

    queued = client.post(f"/repos/{repo_id}/sync", json={"ref": "v1.2", "full": True})
    default = client.post(f"/repos/{repo_id}/sync")
    runs = client.get(f"/repos/{repo_id}/runs")

    assert (queued.status_code, queued.json()) == (202, {"job": "job-1"})
    assert default.status_code == 202
    assert queue.jobs == [(repo_id, "v1.2", True), (repo_id, None, False)]
    assert runs.status_code == 200
    [run] = runs.json()
    assert (run["kind"], run["status"], run["files_added"]) == ("incremental", "succeeded", 1)
    assert client.post("/repos/999999999/sync").status_code == 404
    assert client.get("/repos/999999999/runs").status_code == 404
