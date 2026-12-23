"""Decide which files of a repository get indexed, and what they are."""

import os
from collections.abc import Collection
from pathlib import Path, PurePosixPath

from codesearch.ingest import git

PYTHON = "python"
MARKDOWN = "markdown"

_LANGUAGES = {".py": PYTHON, ".md": MARKDOWN}

# Only consulted for directories that are not git repositories; in a git
# repository the tracked-file list already excludes all of these.
_SKIPPED_DIRECTORIES = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    "build",
    "dist",
}

# Larger files are generated or vendored data far more often than hand-written code.
MAX_FILE_BYTES = 1_000_000


def detect_language(path: str) -> str | None:
    return _LANGUAGES.get(PurePosixPath(path).suffix.lower())


def list_indexable_files(root: Path) -> list[str]:
    """Relative posix paths of the files to index, sorted."""
    candidates = git.tracked_files(root) if git.is_git_repository(root) else _walk(root)
    indexable = []
    for path in candidates:
        if detect_language(path) is None:
            continue
        absolute = root / path
        if absolute.is_file() and absolute.stat().st_size <= MAX_FILE_BYTES:
            indexable.append(path)
    return sorted(indexable)


def _walk(root: Path) -> list[str]:
    paths = []
    for directory, subdirectories, filenames in os.walk(root):
        subdirectories[:] = [name for name in subdirectories if name not in _SKIPPED_DIRECTORIES]
        for filename in filenames:
            paths.append((Path(directory) / filename).relative_to(root).as_posix())
    return paths


def python_module_name(path: str, all_paths: Collection[str]) -> str:
    """Dotted import name of a Python file, e.g. `src/pkg/sub/mod.py` -> `pkg.sub.mod`.

    Package boundaries are found by walking up while the directory has an
    `__init__.py`, so a `src/` or `tests/` prefix that is not itself a package is
    left out. Namespace packages (no `__init__.py`) are therefore cut short.
    """
    file = PurePosixPath(path)
    parts: list[str] = [] if file.stem == "__init__" else [file.stem]
    directory = file.parent
    while directory.name and (directory / "__init__.py").as_posix() in all_paths:
        parts.insert(0, directory.name)
        directory = directory.parent
    return ".".join(parts) or file.stem
