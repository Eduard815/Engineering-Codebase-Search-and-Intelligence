from textwrap import dedent

from codesearch.parsing.model import ParsedFile, ParsedSymbol, ReferenceKind, SymbolKind
from codesearch.parsing.python import parse_python


def parse(source: str, module: str = "mod") -> ParsedFile:
    return parse_python(dedent(source).lstrip("\n").encode(), f"{module}.py", module)


def symbol(parsed: ParsedFile, qualified_name: str) -> ParsedSymbol:
    matches = [s for s in parsed.symbols if s.qualified_name == qualified_name]
    assert len(matches) == 1, f"{qualified_name}: {len(matches)} matches"
    return matches[0]


def test_module_symbol_spans_the_file_and_carries_its_docstring() -> None:
    parsed = parse(
        '''
        # a leading comment
        """Module doc."""

        x = 1
        ''',
        module="pkg.mod",
    )

    module = symbol(parsed, "pkg.mod")
    assert (module.kind, module.name) == (SymbolKind.MODULE, "mod")
    assert (module.start_line, module.end_line) == (1, 4)
    assert module.docstring == "Module doc."
    assert module.parent is None


def test_decorated_definition_range_starts_at_the_first_decorator() -> None:
    parsed = parse(
        """
        import functools

        @functools.cache
        @other(1)
        def cached(a):
            return a
        """
    )

    cached = symbol(parsed, "mod.cached")
    assert (cached.start_line, cached.end_line) == (3, 6)
    assert cached.signature == "def cached(a)"
    assert [(r.kind, r.target, r.source) for r in parsed.references] == [
        (ReferenceKind.DECORATOR, "functools.cache", "mod.cached"),
        (ReferenceKind.DECORATOR, "other", "mod.cached"),
    ]


def test_kinds_follow_the_enclosing_scope() -> None:
    parsed = parse(
        """
        def top():
            def inner():
                pass

        class C:
            def method(self):
                def local():
                    pass

            class Nested:
                async def run(self):
                    pass
        """
    )

    kinds = {s.qualified_name: s.kind for s in parsed.symbols}
    assert kinds == {
        "mod": SymbolKind.MODULE,
        "mod.top": SymbolKind.FUNCTION,
        "mod.top.inner": SymbolKind.FUNCTION,
        "mod.C": SymbolKind.CLASS,
        "mod.C.method": SymbolKind.METHOD,
        "mod.C.method.local": SymbolKind.FUNCTION,
        "mod.C.Nested": SymbolKind.CLASS,
        "mod.C.Nested.run": SymbolKind.METHOD,
    }
    assert symbol(parsed, "mod.C.Nested.run").signature == "async def run(self)"
    assert symbol(parsed, "mod.C.Nested.run").parent == "mod.C.Nested"


def test_signature_stops_at_the_colon_and_joins_lines() -> None:
    parsed = parse(
        """
        def f(
            a: int,
            b: str = ":",
        ) -> dict[str, int]:  # trailing comment
            return {}

        class C(Base, metaclass=Meta):
            pass
        """
    )

    assert symbol(parsed, "mod.f").signature == 'def f(a: int, b: str = ":") -> dict[str, int]'
    assert symbol(parsed, "mod.C").signature == "class C(Base, metaclass=Meta)"


def test_docstrings_are_dedented_and_only_plain_strings_count() -> None:
    parsed = parse(
        '''
        def documented():
            """First line.

            Indented detail.
            """

        def formatted():
            f"not a docstring {1}"

        def empty():
            pass
        '''
    )

    assert symbol(parsed, "mod.documented").docstring == "First line.\n\nIndented detail."
    assert symbol(parsed, "mod.formatted").docstring is None
    assert symbol(parsed, "mod.empty").docstring is None


def test_module_and_class_assignments_are_variables_but_locals_are_not() -> None:
    parsed = parse(
        """
        LIMIT: int = 3
        a, b = 1, 2

        if LIMIT:
            FALLBACK = None

        class C:
            attr = 1

            def method(self):
                local = 2
                self.attr = 3
        """
    )

    variables = [s.qualified_name for s in parsed.symbols if s.kind == SymbolKind.VARIABLE]
    assert variables == ["mod.LIMIT", "mod.FALLBACK", "mod.C.attr"]
    assert symbol(parsed, "mod.LIMIT").signature == "LIMIT: int = 3"


def test_imports_keep_module_name_alias_level_and_scope() -> None:
    parsed = parse(
        """
        from __future__ import annotations
        import os.path as osp, sys
        from . import sibling
        from ..pkg.mod import thing as t, other
        from x import *

        def f():
            import json
        """
    )

    assert [(i.module, i.name, i.alias, i.level, i.scope) for i in parsed.imports] == [
        ("__future__", "annotations", None, 0, "mod"),
        ("os.path", None, "osp", 0, "mod"),
        ("sys", None, None, 0, "mod"),
        ("", "sibling", None, 1, "mod"),
        ("pkg.mod", "other", None, 2, "mod"),
        ("pkg.mod", "thing", "t", 2, "mod"),
        ("x", "*", None, 0, "mod"),
        ("json", None, None, 0, "mod.f"),
    ]


def test_calls_are_recorded_as_written_with_their_enclosing_symbol() -> None:
    parsed = parse(
        """
        class C(Base, pkg.Mixin, Generic[T]):
            def run(self, x=default()):
                self.helper(x)
                super().run()
                make().send(pkg.build())
                handlers[0]()
        """
    )

    calls = [(r.target, r.source) for r in parsed.references if r.kind == ReferenceKind.CALL]
    assert calls == [
        ("default", "mod.C"),
        ("self.helper", "mod.C.run"),
        ("super", "mod.C.run"),
        ("super().run", "mod.C.run"),
        ("?.send", "mod.C.run"),
        ("make", "mod.C.run"),
        ("pkg.build", "mod.C.run"),
    ]
    bases = [r.target for r in parsed.references if r.kind == ReferenceKind.INHERIT]
    assert bases == ["Base", "pkg.Mixin"]


def test_syntax_errors_are_reported_but_the_rest_is_still_extracted() -> None:
    parsed = parse(
        """
        def good():
            return 1

        def broken(:
            pass

        def also_good():
            return 2
        """
    )

    assert parsed.has_errors
    names = {s.name for s in parsed.symbols}
    assert {"good", "also_good"} <= names


def test_empty_file() -> None:
    parsed = parse_python(b"", "pkg/__init__.py", "pkg")

    assert parsed.line_count == 0
    assert [(s.kind, s.start_line, s.end_line) for s in parsed.symbols] == [
        (SymbolKind.MODULE, 1, 1)
    ]


def test_deeply_nested_expression_does_not_hit_the_recursion_limit() -> None:
    source = "x = " + " + ".join(["f()"] * 5000) + "\n"

    parsed = parse_python(source.encode(), "mod.py", "mod")

    assert len(parsed.references) == 5000


# --- what a name holds -------------------------------------------------------------


def bound(parsed: ParsedFile, scope: str) -> dict[str, list[str]]:
    """name -> the types recorded for it in that scope, in the order written."""
    found: dict[str, list[str]] = {}
    for binding in parsed.bindings:
        if binding.scope == scope:
            found.setdefault(binding.name, []).append(binding.type)
    return found


def test_annotations_say_what_parameters_attributes_and_results_are() -> None:
    parsed = parse(
        """
        class Service:
            retries: int
            gateway: "Gateway | None" = None

            def charge(self, order: Order, notes: list[Note], *rest: Extra) -> Receipt: ...

            def close(self) -> None: ...
        """
    )

    assert bound(parsed, "mod.Service") == {"self.retries": ["int"], "self.gateway": ["Gateway"]}
    # A list of notes is a list; `*rest` is a tuple, whatever it holds.
    assert bound(parsed, "mod.Service.charge") == {
        "order": ["Order"],
        "notes": ["list"],
        "return": ["Receipt"],
    }
    assert bound(parsed, "mod.Service.close") == {}


def test_an_assigned_call_is_marked_as_a_call() -> None:
    parsed = parse(
        """
        class Client:
            def __init__(self, transport: Transport, limit=10):
                self.transport = transport
                self.pool = pkg.Pool(limit)
                self.limit = limit

            @classmethod
            def default(cls):
                cls.shared = Client(Transport())

        async def run():
            client = Client(Transport())
            response = await client.get()
            with Session() as session, open("f") as (a, b):
                pass
            first = second = make()
        """
    )

    # `limit` is only ever something unreadable, so nothing is kept about it.
    assert bound(parsed, "mod.Client") == {
        "self.transport": ["Transport"],
        "self.pool": ["pkg.Pool()"],
        "self.shared": ["Client()"],
    }
    assert bound(parsed, "mod.run") == {
        "client": ["Client()"],
        "response": ["client.get()"],
        "session": ["Session()"],
        "first": ["make()"],
        "second": ["make()"],
    }


def test_a_value_that_may_be_either_of_two_is_both() -> None:
    parsed = parse(
        """
        def run(given: Client | None = None, fast=False):
            client = given or Client()
            other = Fast() if fast else Slow()
            empty = None
            count = 0
        """
    )

    found = bound(parsed, "mod.run")
    assert found["given"] == ["Client"]
    assert sorted(found["client"]) == ["Client", "Client()"]
    assert sorted(found["other"]) == ["Fast()", "Slow()"]
    # None and literals are of no class anyone defines: nothing to record.
    assert "empty" not in found and "count" not in found


def test_an_unreadable_value_is_kept_only_beside_a_readable_one() -> None:
    parsed = parse(
        """
        def run(client, items, pair):
            if client is None:
                client = Client()
            for item in items:
                item = Wrapped(item)
            first, second = pair
            second = Second()
            if (match := find(items)) is None:
                match = Match()
            unread = items[0]
        """
    )

    assert bound(parsed, "mod.run") == {
        "client": ["?", "Client()"],
        "item": ["?", "Wrapped()"],
        "second": ["?", "Second()"],
        "match": ["find()", "Match()"],
    }


def test_a_local_name_that_hides_one_of_the_module_is_kept_even_unreadable() -> None:
    parsed = parse(
        """
        from db import connection

        registry = Registry()

        def run(connection, other):
            registry = lookup[other]
            return connection, registry
        """
    )

    assert bound(parsed, "mod") == {"registry": ["Registry()"]}
    assert bound(parsed, "mod.run") == {"connection": ["?"], "registry": ["?"]}
