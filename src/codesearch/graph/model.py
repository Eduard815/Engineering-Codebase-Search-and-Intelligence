"""The dependency graph's vocabulary: what an edge is and how sure we are of it."""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath


class EdgeKind(StrEnum):
    # The source imports the target.
    IMPORT = "import"
    # The source calls the target; for a class target, it creates an instance.
    CALL = "call"
    # The source class has the target as a base class.
    INHERIT = "inherit"
    # The source is decorated with the target.
    DECORATE = "decorate"
    # The source calls something on the target (`config.SECRET_KEY.encode()`),
    # so it depends on the target without calling it.
    USE = "use"


class Confidence(StrEnum):
    """How an edge was established. Python is dynamically typed, so not every
    call can be traced to its definition; the graph says which ones were."""

    # Followed through Python's scoping rules to a definition in the same file.
    EXACT = "exact"
    # Followed through imports, re-exports, base classes or declared types to
    # another file.
    IMPORT = "import"
    # The value is of a known class and this is the method a subclass of it has
    # in place of that class's own. Which of them runs is decided at run time.
    OVERRIDE = "override"
    # The receiver's type is unknown (`obj.save()`); matched by method name, when
    # one method has it or the receiver is named after the class.
    NAME = "name"

    @property
    def rank(self) -> int:
        return _RANK[self]


_RANK = {
    Confidence.NAME: 0,
    Confidence.OVERRIDE: 1,
    Confidence.IMPORT: 2,
    Confidence.EXACT: 3,
}


def is_test_path(path: str) -> bool:
    """Test code, by where it lives: it notices a change, but nothing in use breaks with it."""
    file = PurePosixPath(path)
    return (
        "tests" in file.parts
        or "test" in file.parts
        or file.name.startswith("test_")
        or file.name.endswith("_test.py")
        or file.name == "conftest.py"
    )


def weakest(first: Confidence, second: Confidence) -> Confidence:
    """A chain of edges is only as sure as its least sure link."""
    return first if first.rank <= second.rank else second


@dataclass(frozen=True, slots=True)
class SymbolRow:
    id: int
    file_id: int
    kind: str
    name: str
    qualified_name: str
    start_line: int
    end_line: int
    parent: str | None


@dataclass(frozen=True, slots=True)
class FileRow:
    id: int
    path: str
    # None for files that are not source code (documentation).
    module_name: str | None


@dataclass(frozen=True, slots=True)
class ImportRow:
    file_id: int
    module: str
    name: str | None
    alias: str | None
    level: int
    line: int
    scope: str


@dataclass(frozen=True, slots=True)
class ReferenceRow:
    file_id: int
    kind: str
    target: str
    line: int
    source: str


@dataclass(frozen=True, slots=True)
class BindingRow:
    file_id: int
    # The function, class or module the name belongs to.
    scope: str
    # `client`, `self.transport`, or `return` for what a function returns.
    name: str
    # The type as written: a class, or a function whose return says more.
    type: str
    line: int


@dataclass(frozen=True, slots=True)
class ResolvedEdge:
    source_id: int
    target_id: int
    kind: EdgeKind
    confidence: Confidence
    # Where in the source the dependency is written: the call site or import line.
    file_id: int
    line: int
