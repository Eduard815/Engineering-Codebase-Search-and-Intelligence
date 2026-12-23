from textwrap import dedent

from codesearch.chunking.markdown import chunk_markdown
from codesearch.chunking.model import ChunkKind


def test_one_chunk_per_section_titled_by_its_heading_trail() -> None:
    source = dedent(
        """\
        Intro before any heading.

        # Guide

        ## Install

        Run the installer.

        ## Usage

        Call it.

        # Reference

        Details.
        """
    )

    chunks = chunk_markdown("docs/guide.md", source)

    assert [(c.title, c.start_line, c.end_line) for c in chunks] == [
        ("docs/guide.md", 1, 1),
        ("Guide > Install", 5, 7),
        ("Guide > Usage", 9, 11),
        ("Reference", 13, 15),
    ]
    assert all(c.kind == ChunkKind.DOC for c in chunks)
    assert chunks[1].content == "## Install\n\nRun the installer."
    assert chunks[1].text.startswith(
        "Document: docs/guide.md\nSection: Guide > Install\n\n## Install"
    )


def test_hash_lines_inside_code_fences_are_not_headings() -> None:
    source = dedent(
        """\
        # Setup

        ```bash
        # not a heading
        pip install thing
        ```

        Done.
        """
    )

    chunks = chunk_markdown("README.md", source)

    assert [(c.title, c.start_line, c.end_line) for c in chunks] == [("Setup", 1, 8)]


def test_repeated_headings_get_distinct_occurrences() -> None:
    source = "# Notes\n\nfirst\n\n# Notes\n\nsecond\n"

    chunks = chunk_markdown("notes.md", source)

    assert [(c.title, c.occurrence) for c in chunks] == [("Notes", 0), ("Notes", 1)]


def test_empty_document() -> None:
    assert chunk_markdown("empty.md", "") == []
    assert chunk_markdown("blank.md", "\n\n") == []
