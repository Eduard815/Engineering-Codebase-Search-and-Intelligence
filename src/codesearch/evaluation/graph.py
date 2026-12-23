"""Measure the dependency graph against what really happens when the code runs.

The graph is built by reading the code. A trace of the project's own test suite
(benchmarks/graph/trace_calls.py) says which function actually called which.
Comparing the two answers two questions:

- **Recall**: of the calls that really happened, how many does the graph have?
- **Precision**: of the calls the graph claims, how many are true? Asked only of
  call sites the tests ran: an edge is *confirmed* if that call was seen, and
  *contradicted* if its line ran but the call went somewhere else.

What a trace cannot settle is left out of the figures and counted apart: edges
whose line no test ran, and calls that leave no Python-level trace (constructing
a class that defines no `__init__`) or whose target is a generator, which runs
when something iterates over it, not when it is called.

A call often reaches the function it was written for through something else: the
wrapper a decorator put around it, a context manager entered by contextlib. The
trace records who was behind such a call, and the graph is given credit for it:
what ran in between is how the program was put together, not what the code says.
For the same reason a decorator being applied counts as the call it is, though
the graph records it as a decoration.

Constructing a class is one call here, to the class: the graph also records an
edge to its `__init__`, and the two are counted as the one thing they are.
"""

import json
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from codesearch.db.models import Edge, File, Reference, Symbol
from codesearch.graph.impact import GraphSymbol
from codesearch.graph.model import EdgeKind

# From the surest down.
CONFIDENCES = ("exact", "import", "override", "name")
# How many calls of each kind the readable report lists, and the data file.
MAX_LISTED = 300
MAX_IN_DATA = 1000

# Code that has no name of its own belongs to the definition around it.
_ANONYMOUS = {"<module>", "<lambda>", "<genexpr>", "<listcomp>", "<setcomp>", "<dictcomp>"}
_CONSTRUCTORS = {"__init__", "__new__"}
_PROPERTIES = {"property", "cached_property", "functools.cached_property"}
_PROPERTY_PARTS = (".setter", ".getter", ".deleter")
# Decorators that leave the function itself to be called. Any other may put a
# wrapper in its place, and then the call seen at run time is to the wrapper.
_NOT_WRAPPING = {"staticmethod", "classmethod", "abstractmethod", "abc.abstractmethod"}
# What `dict(thing)` and `**thing` call on anything that looks like a mapping. Run
# from the caller's line like any call, but written there only if the name is.
_MAPPING_PROTOCOL = {"keys"}


@dataclass(frozen=True, slots=True)
class Trace:
    # (path, first line, qualified name as Python reports it, kind); the kind is
    # `function`, `generator`, or `body` for the body of a module or class.
    codes: list[tuple[str, int, str, str]]
    # (caller, line in the caller, callee), as indexes into `codes`
    calls: set[tuple[int, int, int]]
    lines: dict[int, set[int]]
    # (caller, line, callee, via): the callee was reached through `via`, a wrapper
    # the caller called, or through code outside the project when `via` is -1.
    through: set[tuple[int, int, int, int]] = field(default_factory=set)


def load_trace(path: Path) -> Trace:
    data = json.loads(path.read_text(encoding="utf-8"))
    return Trace(
        codes=[(c[0], c[1], c[2], str(c[3])) for c in data["codes"]],
        calls={(c[0], c[1], c[2]) for c in data["calls"]},
        lines={int(index): set(lines) for index, lines in data["lines"].items()},
        # Absent from traces recorded before wrappers were followed.
        through={(c[0], c[1], c[2], c[3]) for c in data.get("through", [])},
    )


@dataclass(frozen=True, slots=True)
class Call:
    caller: str
    callee: str
    # Where the call is written: for a missed call, where it was seen to happen.
    path: str
    line: int
    confidence: str = ""


@dataclass(slots=True)
class EdgeCounts:
    total: int = 0
    confirmed: int = 0
    contradicted: int = 0
    # The call was made as written and a subclass's own method answered it.
    overridden: int = 0
    # The tests never ran the line the call is written on.
    not_run: int = 0
    # The call cannot show up in a trace even when it happens.
    not_observable: int = 0

    @property
    def precision(self) -> float | None:
        judged = self.confirmed + self.contradicted
        return self.confirmed / judged if judged else None


@dataclass(slots=True)
class GraphAccuracy:
    # Symbols of the project whose code ran, modules and classes included.
    symbols_run: int = 0
    # Calls seen between two of them, each pair of caller and callee counted once.
    observed: int = 0
    found: int = 0
    found_by: dict[str, int] = field(default_factory=dict)
    # The same, for calls made by code outside the tests.
    observed_in_code: int = 0
    found_in_code: int = 0
    # Seen but not counted above: calls nobody wrote as a call (`a == b`, `x.prop`),
    # and code of generators, which runs for whoever iterates, not for the caller.
    implicit: int = 0
    missed: list[Call] = field(default_factory=list)
    # Of the missed: made by code outside the tests to something a test defined,
    # a callback or stand-in object handed to it. Not a dependency of that code.
    missed_into_tests: int = 0
    edges: dict[str, EdgeCounts] = field(default_factory=dict)
    confirmed: list[Call] = field(default_factory=list)
    contradicted: list[Call] = field(default_factory=list)

    @property
    def recall(self) -> float | None:
        return self.found / self.observed if self.observed else None

    @property
    def recall_in_code(self) -> float | None:
        return self.found_in_code / self.observed_in_code if self.observed_in_code else None


class _Symbols:
    """The repository's symbols, findable the way a running program names its code."""

    def __init__(self, symbols: Iterable[GraphSymbol]) -> None:
        self.by_id: dict[int, GraphSymbol] = {}
        self._by_name: dict[tuple[str, str], list[GraphSymbol]] = defaultdict(list)
        self._by_path: dict[str, list[GraphSymbol]] = defaultdict(list)
        self._modules: dict[str, GraphSymbol] = {}
        for symbol in symbols:
            self.by_id[symbol.id] = symbol
            self._by_name[(symbol.path, symbol.qualified_name)].append(symbol)
            self._by_path[symbol.path].append(symbol)
            if symbol.kind == "module":
                self._modules[symbol.path] = symbol

    def of_code(self, path: str, first_line: int, qualname: str) -> GraphSymbol | None:
        module = self._modules.get(path)
        if module is None:
            return None  # a file the index does not hold
        parts = [part for part in qualname.split(".") if part != "<locals>"]
        while parts and parts[-1] in _ANONYMOUS:
            parts.pop()
        if not parts:
            return module
        named = self._by_name.get((path, f"{module.qualified_name}.{'.'.join(parts)}"))
        if named:
            # A property and its setter share a name: the one that starts here.
            return min(named, key=lambda s: abs(s.start_line - first_line))
        # Not a name the index has (anonymous code inside a nested function,
        # say): whatever definition encloses the line.
        around = [
            s
            for s in self._by_path[path]
            if s.kind != "variable" and s.start_line <= first_line <= s.end_line
        ]
        return min(around, key=lambda s: s.end_line - s.start_line) if around else module

    def named(self, path: str, qualified_name: str, kind: str) -> GraphSymbol | None:
        found = [s for s in self._by_name.get((path, qualified_name), []) if s.kind == kind]
        return found[0] if found else None

    def parent_of(self, symbol: GraphSymbol) -> GraphSymbol | None:
        """The module, class or function the symbol is defined in."""
        if symbol.parent is None:
            return None
        around = self._by_name.get((symbol.path, symbol.parent), [])
        containing = [s for s in around if s.start_line <= symbol.start_line <= s.end_line]
        return next(iter(containing or around), None)

    def functions_around(self, symbol: GraphSymbol) -> list[GraphSymbol]:
        """The functions the symbol is nested in, innermost first: for the wrapper
        a decorator returns, the decorator."""
        found: list[GraphSymbol] = []
        current = self.parent_of(symbol)
        while current is not None and len(found) < 8:
            if current.kind in ("function", "method"):
                found.append(current)
            current = self.parent_of(current)
        return found

    def class_of(self, method: GraphSymbol) -> GraphSymbol | None:
        if method.parent is None:
            return None
        for symbol in self._by_name.get((method.path, method.parent), []):
            if symbol.kind == "class":
                return symbol
        return None

    def defines_constructor(self, cls: GraphSymbol) -> bool:
        return any(
            self._by_name.get((cls.path, f"{cls.qualified_name}.{name}")) for name in _CONSTRUCTORS
        )


def _name(symbol: GraphSymbol) -> str:
    return symbol.qualified_name.rsplit(".", 1)[-1]


def evaluate_graph(session: Session, repo_id: int, trace: Trace) -> GraphAccuracy:
    symbols = _Symbols(
        GraphSymbol(id, kind, qualified_name, path, start_line, end_line, parent)
        for id, kind, qualified_name, path, start_line, end_line, parent in session.execute(
            select(
                Symbol.id,
                Symbol.kind,
                Symbol.qualified_name,
                File.path,
                Symbol.start_line,
                Symbol.end_line,
                Symbol.parent,
            )
            .join(File, File.id == Symbol.file_id)
            .where(Symbol.repo_id == repo_id)
        )
    )
    decorators: dict[tuple[str, str], set[str]] = defaultdict(set)
    for decorated_in, decorated, decorator in session.execute(
        select(File.path, Reference.source, Reference.target)
        .join(File, File.id == Reference.file_id)
        .where(Reference.repo_id == repo_id, Reference.kind == "decorator")
    ):
        decorators[(decorated_in, decorated)].add(decorator)

    edges = session.execute(
        select(
            Edge.source_symbol_id,
            Edge.target_symbol_id,
            Edge.kind,
            Edge.confidence,
            File.path,
            Edge.line,
        )
        .join(File, File.id == Edge.file_id)
        .where(Edge.repo_id == repo_id)
    ).all()
    bases: dict[int, set[int]] = defaultdict(set)
    # What each symbol is decorated with; and for each module, class or function,
    # the decorators applied to what is defined in it, which it calls to apply them.
    decorated_with: dict[int, set[int]] = defaultdict(set)
    applied_in: dict[int, dict[int, str]] = defaultdict(dict)
    for from_id, to_id, kind, how_sure, _, _ in edges:
        if kind == EdgeKind.INHERIT:
            bases[from_id].add(to_id)
        elif kind == EdgeKind.DECORATE:
            decorated_with[from_id].add(to_id)
            around = symbols.parent_of(symbols.by_id[from_id])
            if around is not None:
                surest = applied_in[around.id].get(to_id)
                if surest is None or CONFIDENCES.index(how_sure) < CONFIDENCES.index(surest):
                    applied_in[around.id][to_id] = how_sure

    def ancestors(cls: int) -> set[int]:
        found: set[int] = set()
        pending = [cls]
        while pending:
            for base in bases.get(pending.pop(), ()):
                if base not in found:
                    found.add(base)
                    pending.append(base)
        return found

    # A metaclass runs when a class statement does: a call nobody wrote as one.
    from_type = {
        symbol.id
        for path, source in session.execute(
            select(File.path, Reference.source)
            .join(File, File.id == Reference.file_id)
            .where(
                Reference.repo_id == repo_id,
                Reference.kind == "inherit",
                Reference.target == "type",
            )
        )
        if (symbol := symbols.named(path, source, "class")) is not None
    }
    metaclasses = {
        symbol.id
        for symbol in symbols.by_id.values()
        if symbol.kind == "class"
        and from_type
        and (symbol.id in from_type or ancestors(symbol.id) & from_type)
    }
    # Names that are called without being written when the language itself does
    # the calling, and (path, line, name) of where they are written out as calls.
    unwritten = _MAPPING_PROTOCOL | {_name(symbols.by_id[id]) for id in metaclasses}
    written_out = {
        (written_in, on_line, target.rsplit(".", 1)[-1])
        for written_in, on_line, target in session.execute(
            select(File.path, Reference.line, Reference.target)
            .join(File, File.id == Reference.file_id)
            .where(Reference.repo_id == repo_id, Reference.kind == "call")
        )
        if target.rsplit(".", 1)[-1] in unwritten
    }

    def is_property(symbol: GraphSymbol) -> bool:
        used = decorators.get((symbol.path, symbol.qualified_name), set())
        return any(d in _PROPERTIES or d.endswith(_PROPERTY_PARTS) for d in used)

    def may_be_wrapped(symbol: GraphSymbol) -> bool:
        used = decorators.get((symbol.path, symbol.qualified_name), set())
        return any(d not in _NOT_WRAPPING and not d.startswith("pytest.mark.") for d in used)

    # --- what the trace saw, in terms of the index's symbols -------------------
    of_code = [symbols.of_code(path, line, qualname) for path, line, qualname, _ in trace.codes]
    # A generator expression is a generator too, but it is not the function it sits in.
    generators = {
        symbol.id
        for symbol, code in zip(of_code, trace.codes, strict=True)
        if symbol is not None
        and code[3] == "generator"
        and code[2].rsplit(".", 1)[-1] not in _ANONYMOUS
    }
    lines_run: dict[int, set[int]] = defaultdict(set)
    for index, lines in trace.lines.items():
        symbol = of_code[index]
        if symbol is not None:
            lines_run[symbol.id] |= lines

    def called(callee: GraphSymbol) -> GraphSymbol:
        """A constructor counts as its class."""
        if _name(callee) in _CONSTRUCTORS:
            return symbols.class_of(callee) or callee
        return callee

    # (caller, callee) -> a line the call was seen on.
    seen: dict[tuple[int, int], int] = {}
    seen_from: dict[int, set[int]] = defaultdict(set)
    written: set[tuple[int, int]] = set()
    for caller_index, line, callee_index in trace.calls:
        caller, callee = of_code[caller_index], of_code[callee_index]
        if caller is None or callee is None or trace.codes[callee_index][3] == "body":
            continue  # the body of a module or class starting to run is not a call
        if caller.id == callee.id:
            # A function running its own lambda or comprehension, or calling itself:
            # either way it depends on nothing but itself.
            continue
        name = _name(callee)
        target = called(callee)
        explicit = not is_property(callee) and callee.id not in generators
        if name not in _CONSTRUCTORS and name.startswith("__") and name.endswith("__"):
            explicit = False
        if name in _MAPPING_PROTOCOL or target.id in metaclasses:
            explicit = explicit and (caller.path, line, _name(target)) in written_out
        seen.setdefault((caller.id, target.id), line)
        seen_from[caller.id].add(target.id)
        if explicit:
            written.add((caller.id, target.id))

    # Calls that reached their target through something else, and for each
    # wrapper a caller called, what was reached through it.
    behind: set[tuple[int, int]] = set()
    reached_via: dict[tuple[int, int], set[int]] = defaultdict(set)
    for caller_index, _, callee_index, via_index in trace.through:
        caller, callee = of_code[caller_index], of_code[callee_index]
        if caller is None or callee is None or caller.id == callee.id:
            continue
        target = called(callee)
        behind.add((caller.id, target.id))
        via = of_code[via_index] if via_index >= 0 else None
        if via is not None:
            reached_via[(caller.id, called(via).id)].add(target.id)

    # --- recall: is each call that happened in the graph? ----------------------
    # One entry per call written in the code: (source, target, line) -> the surest
    # confidence and the file. An edge to `X.__init__` is the call to `X`.
    calls: dict[tuple[int, int, int], tuple[str, str]] = {}
    for from_id, to_id, kind, how_sure, in_file, on_line in edges:
        if kind != EdgeKind.CALL:
            continue
        to = symbols.by_id[to_id]
        if _name(to) in _CONSTRUCTORS:
            to = symbols.class_of(to) or to
        known = calls.get((from_id, to.id, on_line))
        if known is None or CONFIDENCES.index(how_sure) < CONFIDENCES.index(known[0]):
            calls[(from_id, to.id, on_line)] = (how_sure, in_file)
    claimed: dict[tuple[int, int], str] = {}
    for (from_id, to_id, _), (how_sure, _) in calls.items():
        best = claimed.get((from_id, to_id))
        if best is None or CONFIDENCES.index(how_sure) < CONFIDENCES.index(best):
            claimed[(from_id, to_id)] = how_sure
    claimed_from: dict[int, set[int]] = defaultdict(set)
    for from_id, to_id in claimed:
        claimed_from[from_id].add(to_id)

    def said_otherwise(caller_id: int, made_to: GraphSymbol) -> str | None:
        """How sure the graph is of a call it records in another form, if it does.

        A decorator being applied is recorded as a decoration. A call to the
        wrapper a decorator returned is, in the code, a call to what was
        decorated, or to the function that made the wrapper.
        """
        applied = applied_in.get(caller_id, {})
        if made_to.id in applied:
            return applied[made_to.id]
        makers = symbols.functions_around(made_to)
        if not makers or any(maker.id == caller_id for maker in makers):
            return None  # not something made at run time, or the caller's own
        for maker in makers:
            if (caller_id, maker.id) in claimed:
                return claimed[(caller_id, maker.id)]  # `factory()(...)`
            if maker.id in applied:
                return applied[maker.id]  # `@decorator(option)` returns what does the work
        made_by = {maker.id for maker in makers}
        for other in sorted(claimed_from[caller_id]):
            # The wrapper of something the caller is said to call.
            if decorated_with.get(other, set()) & made_by:
                return claimed[(caller_id, other)]
        for other in sorted(reached_via.get((caller_id, made_to.id), ())):
            if (caller_id, other) in claimed:
                return claimed[(caller_id, other)]
        return None

    result = GraphAccuracy(
        symbols_run=len({s.id for s in of_code if s is not None}),
        implicit=len(seen) - len(written),
        found_by=dict.fromkeys(CONFIDENCES, 0),
        edges={confidence: EdgeCounts() for confidence in CONFIDENCES},
    )
    for caller_id, target_id in sorted(written):
        made_by, made_to = symbols.by_id[caller_id], symbols.by_id[target_id]
        through = claimed.get((caller_id, target_id))
        if through is None and made_to.kind == "class":
            # `Child(...)` runs `Base.__init__` when Child defines none: the
            # graph is right to name Child.
            for other in claimed_from[caller_id]:
                if target_id in ancestors(other):
                    through = claimed[(caller_id, other)]
                    break
        if through is None:
            through = said_otherwise(caller_id, made_to)
        result.observed += 1
        result.observed_in_code += not made_by.is_test
        if through is None:
            result.missed_into_tests += made_to.is_test and not made_by.is_test
            result.missed.append(
                Call(
                    made_by.qualified_name,
                    made_to.qualified_name,
                    made_by.path,
                    seen[(caller_id, target_id)],
                )
            )
            continue
        result.found += 1
        result.found_in_code += not made_by.is_test
        result.found_by[through] += 1

    def ran_in_a_subclass(source_id: int, method: GraphSymbol) -> bool:
        """The caller was seen calling the method of this name that a subclass has."""
        owner = symbols.class_of(method)
        if owner is None:
            return False
        for other_id in seen_from.get(source_id, ()):
            other = symbols.by_id[other_id]
            if other.kind != "method" or _name(other) != _name(method):
                continue
            other_owner = symbols.class_of(other)
            if other_owner is not None and owner.id in ancestors(other_owner.id):
                return True
        return False

    # --- precision: did each call the graph claims happen? ---------------------
    for (source_id, claimed_id, written_on), (confidence, written_in) in calls.items():
        source, claimed_target = symbols.by_id[source_id], symbols.by_id[claimed_id]
        counts = result.edges[confidence]
        counts.total += 1
        if claimed_target.kind == "class":
            family = [claimed_target, *(symbols.by_id[a] for a in ancestors(claimed_id))]
            observable = any(symbols.defines_constructor(cls) for cls in family)
            confirmed = any(
                (source_id, cls.id) in seen or (source_id, cls.id) in behind for cls in family
            )
        else:
            observable = not may_be_wrapped(claimed_target) and claimed_id not in generators
            confirmed = (source_id, claimed_id) in seen or (source_id, claimed_id) in behind
        if confirmed:
            counts.confirmed += 1
            result.confirmed.append(
                Call(
                    source.qualified_name,
                    claimed_target.qualified_name,
                    written_in,
                    written_on,
                    confidence,
                )
            )
        elif written_on not in lines_run.get(source_id, ()):
            counts.not_run += 1
        elif not observable:
            counts.not_observable += 1
        elif ran_in_a_subclass(source_id, claimed_target):
            counts.overridden += 1
        else:
            counts.contradicted += 1
            result.contradicted.append(
                Call(
                    source.qualified_name,
                    claimed_target.qualified_name,
                    written_in,
                    written_on,
                    confidence,
                )
            )

    result.missed.sort(key=lambda call: (call.path, call.line, call.callee))
    result.contradicted.sort(key=lambda call: (call.confidence, call.path, call.line, call.callee))
    return result


def _percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def to_data(accuracy: GraphAccuracy, details: dict[str, str]) -> dict[str, Any]:
    return {
        "details": details,
        "recall": {
            "observed": accuracy.observed,
            "found": accuracy.found,
            "recall": accuracy.recall,
            "found_by": accuracy.found_by,
            "observed_outside_tests": accuracy.observed_in_code,
            "found_outside_tests": accuracy.found_in_code,
            "recall_outside_tests": accuracy.recall_in_code,
            "implicit_calls_left_out": accuracy.implicit,
            "missed_from_code_into_tests": accuracy.missed_into_tests,
        },
        "precision": {
            confidence: {
                "edges": counts.total,
                "confirmed": counts.confirmed,
                "contradicted": counts.contradicted,
                "ran_in_a_subclass": counts.overridden,
                "line_not_run": counts.not_run,
                "not_observable": counts.not_observable,
                "precision": counts.precision,
            }
            for confidence, counts in accuracy.edges.items()
        },
        "missed_count": len(accuracy.missed),
        "missed": [_call_data(call) for call in accuracy.missed[:MAX_IN_DATA]],
        "contradicted_count": len(accuracy.contradicted),
        "contradicted": [_call_data(call) for call in accuracy.contradicted[:MAX_IN_DATA]],
    }


def _call_data(call: Call) -> dict[str, Any]:
    return {
        "caller": call.caller,
        "callee": call.callee,
        "path": call.path,
        "line": call.line,
        **({"confidence": call.confidence} if call.confidence else {}),
    }


def render_markdown(title: str, accuracy: GraphAccuracy, details: dict[str, str]) -> str:
    lines = [f"# Dependency graph accuracy: {title}", ""]
    lines += [f"- {key}: {value}" for key, value in details.items()]
    lines += [
        "",
        "The graph built by reading the code, compared with a trace of the project's own",
        "tests: which function really called which. **Recall** is the share of the calls",
        "seen that the graph has. **Precision** is asked only of call sites the tests ran:",
        "a claimed call is *confirmed* if it was seen, *contradicted* if its line ran and the",
        "call went elsewhere. Where it went to the method a subclass has in place of the one",
        "named, the claim was true to the code and is counted as neither.",
        "",
        "An edge of confidence *override* says less than the others: that the call may run",
        "this method, when the value is of this subclass. Its precision is the share of those",
        "possibilities that the tests happened to exercise.",
        "",
        "## Recall",
        "",
        "| Calls seen | In the graph | Recall |",
        "|---:|---:|---:|",
        f"| {accuracy.observed} | {accuracy.found} | {_percent(accuracy.recall)} |",
        f"| {accuracy.observed_in_code} made outside the tests | {accuracy.found_in_code} "
        f"| {_percent(accuracy.recall_in_code)} |",
        "",
        "Found through an edge of confidence: "
        + ", ".join(f"{name} {accuracy.found_by[name]}" for name in CONFIDENCES)
        + ".",
        f"Left out: {accuracy.implicit} calls nobody wrote as one (operators, properties,",
        "other special methods, `keys` run by `dict(...)`, a metaclass run by a class",
        "statement), and code of generators, which runs for whoever iterates. A function",
        "calling itself is no dependency and no call here. A call that went through a",
        "decorator's wrapper counts as the call to what was decorated.",
        "",
        "## Precision",
        "",
        "| Confidence | Call edges | Confirmed | Contradicted | Precision "
        "| Ran in a subclass | Line not run | Not observable |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name in CONFIDENCES:
        counts = accuracy.edges[name]
        lines.append(
            f"| {name} | {counts.total} | {counts.confirmed} | {counts.contradicted} "
            f"| {_percent(counts.precision)} | {counts.overridden} | {counts.not_run} "
            f"| {counts.not_observable} |"
        )
    lines += [
        "",
        f"## Calls seen that the graph does not have ({len(accuracy.missed)})",
        "",
        f"{accuracy.missed_into_tests} of them were made by code outside the tests to something",
        "a test defined: a callback or a stand-in object handed to it. The graph leaves those",
        "out on purpose, since that code does not depend on its tests.",
        "",
    ]
    lines += [
        f"- `{call.caller}` called `{call.callee}` ({call.path}:{call.line})"
        for call in accuracy.missed[:MAX_LISTED]
    ]
    lines += _and_more(len(accuracy.missed))
    lines += ["", f"## Claimed calls that were contradicted ({len(accuracy.contradicted)})", ""]
    lines += [
        f"- {call.confidence}: `{call.caller}` to `{call.callee}` ({call.path}:{call.line})"
        for call in accuracy.contradicted[:MAX_LISTED]
    ]
    lines += _and_more(len(accuracy.contradicted))
    return "\n".join(lines) + "\n"


def _and_more(count: int) -> list[str]:
    if count <= MAX_LISTED:
        return []
    return [f"- and {count - MAX_LISTED} more."]
