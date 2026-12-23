"""Registering repositories: turning a URL or a directory into a row and a checkout."""

import os
import re
import shutil
import stat
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from codesearch.db.models import Repository
from codesearch.ingest import git

_URL = re.compile(r"^(https?://|ssh://|git://|git@)")


class RepositoryNotFoundError(LookupError):
    pass


def is_url(source: str) -> bool:
    return _URL.match(source) is not None


def default_name(source: str) -> str:
    """`https://github.com/owner/project.git` and `C:/code/project` both give `project`."""
    tail = source.rstrip("/\\").replace("\\", "/").rsplit("/", 1)[-1]
    return tail.removesuffix(".git") or "repository"


def checkout(source: str, name: str, repos_dir: Path, ref: str | None = None) -> Path:
    """Local directory to index: the source itself, or a clone of it under `repos_dir`.

    `ref` (a tag, branch or commit) is checked out in the clone, so an index can
    be pinned to an exact version. A local directory is indexed as it is.
    """
    if not is_url(source):
        root = Path(source).resolve()
        if not root.is_dir():
            raise NotADirectoryError(f"{source} is not a directory")
        if ref is not None:
            raise ValueError("--ref only applies to a git URL; a local directory is indexed as is")
        return root
    destination = (repos_dir / name).resolve()
    if not destination.exists():
        git.clone(source, destination)
    if ref is not None:
        git.checkout(destination, ref)
    return destination


def is_own_clone(source: str, root: Path, repos_dir: Path) -> bool:
    """True for a checkout this tool cloned itself, which it may therefore delete.

    That is a repository given as a URL whose files sit directly under
    `repos_dir`. A directory the user pointed at is theirs and is never one.
    """
    return is_url(source) and root.is_dir() and root.resolve().parent == repos_dir.resolve()


def delete_clone(root: Path) -> None:
    def make_writable(function: Callable[..., Any], path: str, _error: BaseException) -> None:
        # Git marks its object files read-only, and Windows will not delete those.
        os.chmod(path, stat.S_IWRITE)
        function(path)

    shutil.rmtree(root, onexc=make_writable)


def register(session: Session, name: str, source: str, root: Path) -> Repository:
    repository = session.scalar(select(Repository).where(Repository.name == name))
    if repository is None:
        repository = Repository(name=name, source=source, root_path=str(root))
        session.add(repository)
    else:
        repository.source = source
        repository.root_path = str(root)
    session.flush()
    return repository


def get_by_name(session: Session, name: str) -> Repository:
    repository = session.scalar(select(Repository).where(Repository.name == name))
    if repository is None:
        raise RepositoryNotFoundError(f"no repository named {name!r} has been indexed")
    return repository
