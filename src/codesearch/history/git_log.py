"""Read commits out of a git repository."""

import subprocess
from datetime import datetime
from pathlib import Path

from codesearch.history.model import CommitInfo, FileChange
from codesearch.ingest.git import GitError

# Control characters that cannot occur in a commit message, used to cut the
# output of `git log` into commits and fields without guessing.
_RECORD = "\x1e"
_FIELD = "\x1f"
_FORMAT = f"{_RECORD}%H{_FIELD}%an{_FIELD}%aI{_FIELD}%s{_FIELD}%b{_FIELD}"


def _git(args: list[str], cwd: Path) -> str:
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
        raise GitError(f"git {' '.join(args[:3])} failed: {result.stderr.strip()}")
    return result.stdout


def recent_shas(root: Path, *, limit: int) -> list[str]:
    """The commits `read_commits` would return for this limit, as hashes only.

    Cheap, because git does not have to work out what each commit changed.
    """
    return _git(["rev-list", "--no-merges", f"--max-count={limit}", "HEAD"], root).split()


def read_commits(
    root: Path, *, after: str | None = None, limit: int | None = None
) -> list[CommitInfo]:
    """Commits reachable from HEAD, newest first, with the files each changed.

    `after` restricts the result to commits that came after that one. Merge
    commits are left out: they change nothing that their parents did not.
    """
    args = ["log", "--no-merges", "--no-renames", "--numstat", f"--format={_FORMAT}"]
    if limit is not None:
        args.append(f"--max-count={limit}")
    args.append(f"{after}..HEAD" if after else "HEAD")

    commits = []
    for record in _git(args, root).split(_RECORD)[1:]:
        sha, author, date, subject, body, changes = record.split(_FIELD)
        files = []
        for line in changes.splitlines():
            if not line.strip():
                continue
            added, deleted, path = line.split("\t", 2)
            files.append(
                FileChange(
                    path=path,
                    additions=None if added == "-" else int(added),
                    deletions=None if deleted == "-" else int(deleted),
                )
            )
        commits.append(
            CommitInfo(
                sha=sha,
                author=author,
                authored_at=datetime.fromisoformat(date),
                subject=subject,
                body=body.strip(),
                files=files,
            )
        )
    return commits


def commits_touching_lines(
    root: Path, path: str, start_line: int, end_line: int, limit: int
) -> list[str]:
    """Commits that changed the given lines of a file, newest first.

    git follows the range back through history, so this is the history of the
    code that is on those lines now, wherever it stood in older versions.
    """
    output = _git(
        [
            "log",
            f"-L{start_line},{end_line}:{path}",
            "--no-patch",
            "--format=%H",
            f"--max-count={limit}",
        ],
        root,
    )
    return [line for line in output.splitlines() if line.strip()]
