"""Thin wrappers over the git command line."""

import subprocess
from pathlib import Path


class GitError(RuntimeError):
    pass


def _git(args: list[str], cwd: Path | None = None) -> str:
    result = subprocess.run(
        ["git", "-c", "core.quotepath=off", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise GitError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def is_git_repository(root: Path) -> bool:
    """True when `root` is the top level of a git work tree, not just inside one."""
    try:
        top_level = _git(["rev-parse", "--show-toplevel"], cwd=root).strip()
    except (GitError, OSError):
        return False
    return Path(top_level).resolve() == root.resolve()


def head_commit(root: Path) -> str:
    return _git(["rev-parse", "HEAD"], cwd=root).strip()


def tracked_files(root: Path) -> list[str]:
    """Paths of all tracked files, relative to the root, with forward slashes."""
    output = _git(["ls-files", "-z"], cwd=root)
    return [path for path in output.split("\0") if path]


def clone(url: str, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    _git(["clone", "--quiet", url, str(destination)])


def checkout(root: Path, ref: str) -> None:
    """Put the work tree at a tag, branch or commit, without moving any branch."""
    _git(["checkout", "--quiet", "--detach", ref], cwd=root)


def fetch(root: Path) -> None:
    _git(["fetch", "--quiet", "--tags", "origin"], cwd=root)


def remote_head(root: Path) -> str:
    """The commit the remote's default branch points at, as of the last fetch."""
    return _git(["rev-parse", "origin/HEAD"], cwd=root).strip()


def commit_exists(root: Path, commit: str) -> bool:
    try:
        _git(["cat-file", "-e", f"{commit}^{{commit}}"], cwd=root)
    except GitError:
        return False
    return True


def is_clean(root: Path) -> bool:
    """True when no tracked file differs from HEAD."""
    return _git(["status", "--porcelain", "--untracked-files=no"], cwd=root).strip() == ""


def changed_files(root: Path, old: str, new: str = "HEAD") -> set[str]:
    """Paths that differ between two commits. A rename counts as both its paths."""
    output = _git(["diff", "--name-only", "--no-renames", "-z", old, new], cwd=root)
    return {path for path in output.split("\0") if path}
