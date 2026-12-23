from pathlib import Path
from textwrap import dedent

from codesearch.chunking.code import chunk_code
from codesearch.chunking.model import MAX_CHUNK_CHARS, Chunk, ChunkKind, chunk_id
from codesearch.indexing.pipeline import process_file
from codesearch.ingest.files import list_indexable_files
from codesearch.parsing.python import parse_python
from tests.support import assert_matches_snapshot


def chunks_of(source: str, path: str = "pkg/mod.py", module: str = "pkg.mod") -> list[Chunk]:
    text = dedent(source).lstrip("\n")
    return chunk_code(parse_python(text.encode(), path, module), text)


def by_title(chunks: list[Chunk], title: str) -> Chunk:
    matches = [c for c in chunks if c.title == title]
    assert len(matches) == 1, f"{title}: {len(matches)} chunks"
    return matches[0]


SOURCE = '''
"""Billing."""

import os

RATE = 0.2


@decorated
def total(items):
    """Sum the items."""
    def helper(item):
        return item.price
    return sum(helper(i) for i in items)


class Invoice(Base):
    """An invoice."""

    currency = "EUR"

    def pay(self):
        return charge(self)

    class Line:
        def amount(self):
            return 1
'''


def test_one_chunk_per_function_method_class_and_module() -> None:
    chunks = chunks_of(SOURCE)

    assert [(c.kind, c.title, c.start_line, c.end_line) for c in chunks] == [
        (ChunkKind.MODULE, "pkg.mod", 1, 26),
        (ChunkKind.FUNCTION, "pkg.mod.total", 8, 13),
        (ChunkKind.CLASS, "pkg.mod.Invoice", 16, 26),
        (ChunkKind.METHOD, "pkg.mod.Invoice.pay", 21, 22),
        (ChunkKind.CLASS, "pkg.mod.Invoice.Line", 24, 26),
        (ChunkKind.METHOD, "pkg.mod.Invoice.Line.amount", 25, 26),
    ]


def test_function_chunk_is_the_exact_source_including_decorators_and_nested_functions() -> None:
    total = by_title(chunks_of(SOURCE), "pkg.mod.total")

    assert total.content == dedent(
        '''
        @decorated
        def total(items):
            """Sum the items."""
            def helper(item):
                return item.price
            return sum(helper(i) for i in items)
        '''
    ).strip("\n")


def test_class_chunk_keeps_attributes_and_reduces_methods_to_signatures() -> None:
    invoice = by_title(chunks_of(SOURCE), "pkg.mod.Invoice")

    assert invoice.content == dedent(
        '''
        class Invoice(Base):
            """An invoice."""

            currency = "EUR"

            def pay(self): ...

            class Line: ...
        '''
    ).strip("\n")


def test_module_chunk_keeps_top_level_code_and_elides_definitions() -> None:
    module = by_title(chunks_of(SOURCE), "pkg.mod")

    assert module.content == dedent(
        '''
        """Billing."""

        import os

        RATE = 0.2

        def total(items): ...

        class Invoice(Base): ...
        '''
    ).strip("\n")


def test_embedded_text_starts_with_where_the_code_lives() -> None:
    chunks = chunks_of(SOURCE)

    assert by_title(chunks, "pkg.mod.Invoice.pay").text.startswith(
        "# pkg/mod.py\n"
        "# method pkg.mod.Invoice.pay\n"
        "# in class Invoice(Base): An invoice.\n"
        "    def pay(self):"
    )
    assert by_title(chunks, "pkg.mod.total").text.startswith(
        "# pkg/mod.py\n# function pkg.mod.total\n# in module pkg.mod: Billing.\n@decorated"
    )


def test_empty_module_produces_no_chunk() -> None:
    assert chunks_of("", path="pkg/__init__.py", module="pkg") == []
    assert chunks_of("\n\n", path="pkg/__init__.py", module="pkg") == []


def test_long_function_is_split_into_overlapping_parts_with_true_line_ranges() -> None:
    body = "\n".join(f"    value_{n} = compute_something_long_enough({n})" for n in range(300))
    source = f"def big():\n{body}\n"

    parts = [
        c
        for c in chunk_code(parse_python(source.encode(), "m.py", "m"), source)
        if c.title == "m.big"
    ]

    assert len(parts) > 1
    assert [p.part for p in parts] == list(range(len(parts)))
    assert all(len(p.content) <= MAX_CHUNK_CHARS for p in parts)
    assert parts[0].start_line == 1
    assert parts[-1].end_line == 301
    lines = source.split("\n")
    for part in parts:
        assert part.content == "\n".join(lines[part.start_line - 1 : part.end_line])
        assert f"# part {part.part + 1} of {len(parts)}" in part.text
    for earlier, later in zip(parts, parts[1:], strict=False):
        assert later.start_line <= earlier.end_line  # overlap, no gap


def test_redefinitions_get_distinct_occurrences_and_ids() -> None:
    chunks = chunks_of(
        """
        def handler(x: int): ...

        def handler(x: str): ...
        """
    )

    handlers = [c for c in chunks if c.title == "pkg.mod.handler"]
    assert [c.occurrence for c in handlers] == [0, 1]
    assert chunk_id(1, handlers[0]) != chunk_id(1, handlers[1])


def test_chunk_id_survives_edits_and_moves_but_differs_per_repository() -> None:
    before = by_title(chunks_of("def f():\n    return 1\n"), "pkg.mod.f")
    after = by_title(chunks_of("import os\n\n\ndef f():\n    return 2\n"), "pkg.mod.f")

    assert before.content_hash != after.content_hash
    assert chunk_id(1, before) == chunk_id(1, after)
    assert chunk_id(1, before) != chunk_id(2, before)


def test_sample_repo_chunks_match_snapshot(sample_repo: Path) -> None:
    paths = list_indexable_files(sample_repo)
    lines = [
        f"{chunk.path}:{chunk.start_line}-{chunk.end_line} {chunk.kind} {chunk.title}"
        for path in paths
        for chunk in process_file(sample_repo, path, set(paths)).chunks
    ]

    assert_matches_snapshot("sample_repo_chunks.txt", "\n".join(lines) + "\n")
