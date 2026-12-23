from pathlib import Path

from codesearch.ingest.files import (
    PYTHON,
    detect_language,
    list_indexable_files,
    python_module_name,
)
from codesearch.parsing.python import parse_python
from tests.support import assert_matches_snapshot


def _render(root: Path) -> str:
    paths = list_indexable_files(root)
    known = set(paths)
    lines: list[str] = []
    for path in paths:
        if detect_language(path) != PYTHON:
            continue
        parsed = parse_python((root / path).read_bytes(), path, python_module_name(path, known))
        lines.append(f"# {path}")
        lines.extend(
            f"symbol    {s.start_line}-{s.end_line} {s.kind} {s.qualified_name}"
            for s in parsed.symbols
        )
        lines.extend(
            f"import    {i.line} {'.' * i.level}{i.module}"
            + (f" :: {i.name}" if i.name else "")
            + (f" as {i.alias}" if i.alias else "")
            + f" in {i.scope}"
            for i in parsed.imports
        )
        lines.extend(
            f"reference {r.line} {r.kind} {r.target} in {r.source}" for r in parsed.references
        )
        lines.append("")
    return "\n".join(lines)


def test_sample_repo_symbols_match_snapshot(sample_repo: Path) -> None:
    assert_matches_snapshot("sample_repo_symbols.txt", _render(sample_repo))
