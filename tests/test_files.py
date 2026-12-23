import subprocess
from pathlib import Path

import pytest

from codesearch.ingest.files import detect_language, list_indexable_files, python_module_name


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("src/pkg/sub/mod.py", "pkg.sub.mod"),
        ("src/pkg/sub/__init__.py", "pkg.sub"),
        ("src/pkg/__init__.py", "pkg"),
        ("scripts/tool.py", "tool"),
        ("setup.py", "setup"),
        ("__init__.py", "__init__"),
    ],
)
def test_python_module_name(path: str, expected: str) -> None:
    known = {
        "src/pkg/__init__.py",
        "src/pkg/sub/__init__.py",
        "src/pkg/sub/mod.py",
        "scripts/tool.py",
        "setup.py",
        "__init__.py",
    }

    assert python_module_name(path, known) == expected


def test_detect_language() -> None:
    assert detect_language("a/b.py") == "python"
    assert detect_language("README.MD") == "markdown"
    assert detect_language("image.png") is None
    assert detect_language("Makefile") is None


def _write(root: Path, files: dict[str, str]) -> None:
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def test_plain_directory_skips_caches_and_unknown_file_types(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "app/main.py": "x = 1\n",
            "README.md": "# hi\n",
            "data.json": "{}",
            "__pycache__/main.cpython-313.py": "",
            ".venv/lib/site.py": "",
            "node_modules/pkg/index.py": "",
        },
    )

    assert list_indexable_files(tmp_path) == ["README.md", "app/main.py"]


def test_git_repository_lists_only_tracked_files(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {"tracked.py": "x = 1\n", "ignored.py": "y = 2\n", ".gitignore": "ignored.py\n"},
    )
    subprocess.run(["git", "init", "--quiet"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    _write(tmp_path, {"untracked.py": "z = 3\n"})

    assert list_indexable_files(tmp_path) == ["tracked.py"]


def test_oversized_files_are_skipped(tmp_path: Path) -> None:
    _write(tmp_path, {"small.py": "x = 1\n", "huge.py": "x = 1\n" * 200_000})

    assert list_indexable_files(tmp_path) == ["small.py"]
