"""The dependency graph measured against a real run of a small project's tests.

The project is written so that each thing the measurement has to tell apart
happens once: a call the graph resolves, a method a subclass has in place of its
base's, a call that passes through a decorator's wrapper, a guess by name that
is right and one that is wrong, a call the graph declines to guess at, and code
no test runs.
"""

import os
import subprocess
import sys
import uuid
from collections.abc import Iterator
from textwrap import dedent

import pytest
from alembic import command
from alembic.config import Config

from codesearch.clients import get_qdrant
from codesearch.db.session import get_session_factory
from codesearch.evaluation.graph import Call, GraphAccuracy, evaluate_graph, load_trace
from codesearch.indexing import repositories
from codesearch.indexing.embedder import HashingEmbedder
from codesearch.indexing.pipeline import index_repository
from codesearch.indexing.vector_store import VectorStore
from tests.support import TESTS

pytestmark = pytest.mark.integration

ALEMBIC_INI = TESTS.parent / "alembic.ini"
TRACER = TESTS.parent / "benchmarks" / "graph"

PROJECT = {
    "lib/__init__.py": "",
    "lib/core.py": """
        import functools


        def logged(function):
            @functools.wraps(function)
            def wrapper(*args):
                return function(*args)

            return wrapper


        class Base:
            def __init__(self, value):
                self.value = value

            def run(self):
                return self.step() + 1

            def step(self):
                return self.value


        class Child(Base):
            def step(self):
                return self.value * 2


        @logged
        def make(value):
            return Child(value)


        def compute(value):
            made = make(value)
            return made.run()


        def unused():
            return make(0)
        """,
    "lib/shapes.py": """
        class Square:
            def __init__(self, side):
                self.side = side

            def area(self):
                return self.side**2


        class Circle:
            def __init__(self, radius):
                self.radius = radius

            def area(self):
                return 3 * self.radius**2


        def total(shapes):
            return sum(shape.area() for shape in shapes)


        def of_square(square):
            return square.area()


        def of_circle(circle):
            return circle.area()
        """,
    "tests/test_lib.py": """
        from lib.core import compute
        from lib.shapes import Square, of_circle, of_square, total


        def test_compute():
            assert compute(2) == 5


        def test_total():
            assert total([Square(2)]) == 4


        def test_named():
            assert of_square(Square(2)) == 4
            # A square where the name promises a circle.
            assert of_circle(Square(3)) == 9
        """,
}


@pytest.fixture(scope="module")
def accuracy(tmp_path_factory: pytest.TempPathFactory) -> Iterator[GraphAccuracy]:
    command.upgrade(Config(ALEMBIC_INI), "head")
    root = tmp_path_factory.mktemp("project")
    for path, text in PROJECT.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(dedent(text).lstrip("\n"), encoding="utf-8", newline="\n")

    # The project's tests, run by a Python of their own with the tracer loaded.
    trace_file = root.parent / f"calls-{uuid.uuid4().hex[:8]}.json"
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "trace_calls", "-p", "no:cacheprovider", "-q"],
        cwd=root,
        env={
            **os.environ,
            "PYTHONPATH": str(TRACER),
            "PYTHONDONTWRITEBYTECODE": "1",
            "TRACE_CALLS_ROOT": str(root),
            "TRACE_CALLS_OUT": str(trace_file),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stdout + run.stderr

    suffix = uuid.uuid4().hex[:8]
    collection = f"test_graph_{suffix}"
    store = VectorStore(get_qdrant(), collection)
    with get_session_factory()() as session:
        repository = repositories.register(session, f"traced-{suffix}", str(root), root)
        index_repository(session, store, HashingEmbedder(), repository)
        try:
            yield evaluate_graph(session, repository.id, load_trace(trace_file))
        finally:
            session.rollback()
            session.delete(repository)
            session.commit()
            get_qdrant().delete_collection(collection)


def pairs(calls: list[Call]) -> set[tuple[str, str]]:
    return {(call.caller, call.callee) for call in calls}


def test_calls_that_happened_are_counted_once_per_caller_and_callee(
    accuracy: GraphAccuracy,
) -> None:
    # In the library: the module applies `logged`; compute -> the wrapper around
    # make, the wrapper -> make, make -> Child, compute -> run, run -> step;
    # total, of_square and of_circle -> Square.area. Six more by the tests.
    assert accuracy.observed == 15
    assert accuracy.observed_in_code == 9
    assert accuracy.implicit == 0


def test_what_the_graph_cannot_know_is_what_it_misses(accuracy: GraphAccuracy) -> None:
    assert pairs(accuracy.missed) == {
        # The wrapper calls whatever function it was handed.
        ("lib.core.logged.wrapper", "lib.core.make"),
        # `shape` and `circle` say nothing true about what is passed in.
        ("lib.shapes.total", "lib.shapes.Square.area"),
        ("lib.shapes.of_circle", "lib.shapes.Square.area"),
    }
    assert (accuracy.found, accuracy.recall) == (12, 12 / 15)
    assert (accuracy.found_in_code, accuracy.recall_in_code) == (6, 6 / 9)


def test_a_method_a_subclass_has_in_its_place_is_found_as_a_possibility(
    accuracy: GraphAccuracy,
) -> None:
    # `self.step()` is written in Base; on a Child it ran Child.step. The graph has
    # both: Base.step as written, Child.step as what a subclass would run.
    assert accuracy.found_by["override"] == 1
    override = accuracy.edges["override"]
    assert (override.total, override.confirmed, override.contradicted) == (1, 1, 0)
    # The edge to Base.step was true to the code: neither confirmed nor contradicted.
    assert accuracy.edges["exact"].overridden == 1
    assert ("lib.core.Base.run", "lib.core.Base.step") not in pairs(accuracy.contradicted)


def test_a_call_through_a_decorators_wrapper_is_the_call_that_was_written(
    accuracy: GraphAccuracy,
) -> None:
    # What ran when compute called `make` was the wrapper `logged` put around it,
    # and the module itself called `logged` to put it there.
    missed = pairs(accuracy.missed)
    assert ("lib.core.compute", "lib.core.logged.wrapper") not in missed
    assert ("lib.core", "lib.core.logged") not in missed
    assert ("lib.core.compute", "lib.core.make") in pairs(accuracy.confirmed)


def test_constructing_a_subclass_counts_as_the_call_to_it(accuracy: GraphAccuracy) -> None:
    # Child defines no __init__, so what ran was Base.__init__. The graph says `make`
    # calls Child, and through the inherited constructor Base: both are confirmed by
    # that one call, and it is not reported as a call the graph lacks.
    assert not any(caller == "lib.core.make" for caller, _ in pairs(accuracy.missed))
    exact = accuracy.edges["exact"]
    # compute -> make, make -> Child, make -> Base; run -> step; unused -> make.
    assert (exact.total, exact.confirmed, exact.contradicted, exact.not_run) == (5, 3, 0, 1)


def test_a_guess_by_name_is_judged_by_what_ran(accuracy: GraphAccuracy) -> None:
    # `made.run()`: only one method is called run. `square.area()` and
    # `circle.area()`: named after a class, and once a square was passed for a circle.
    name = accuracy.edges["name"]
    assert pairs(accuracy.contradicted) == {("lib.shapes.of_circle", "lib.shapes.Circle.area")}
    assert (name.total, name.confirmed, name.contradicted) == (3, 2, 1)
    assert name.precision == 2 / 3


def test_code_no_test_ran_is_neither_right_nor_wrong(accuracy: GraphAccuracy) -> None:
    # `unused` calls `make`, and nothing calls `unused`.
    assert accuracy.edges["exact"].not_run == 1
    assert accuracy.edges["import"].precision == 1.0
