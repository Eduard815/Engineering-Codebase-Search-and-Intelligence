"""What history is made of: commits from git, issues and pull requests from the host."""

import re
from dataclasses import dataclass, field
from datetime import datetime

# The reference a history document is stored and cited under, in place of a file path.
COMMIT_PREFIX = "commit:"
PULL_PREFIX = "pull:"
ISSUE_PREFIX = "issue:"

# "Fix timeouts (#1234)": the number GitHub appends when it squash-merges a pull request.
_PULL_NUMBER = re.compile(r"\(#(\d+)\)\s*$")


@dataclass(frozen=True, slots=True)
class FileChange:
    path: str
    # None for binary files, where git counts no lines.
    additions: int | None
    deletions: int | None


@dataclass(frozen=True, slots=True)
class CommitInfo:
    sha: str
    author: str
    authored_at: datetime
    subject: str
    body: str
    files: list[FileChange] = field(default_factory=list)

    @property
    def pull_number(self) -> int | None:
        match = _PULL_NUMBER.search(self.subject)
        return int(match.group(1)) if match else None


@dataclass(frozen=True, slots=True)
class IssueInfo:
    number: int
    is_pull_request: bool
    title: str
    body: str
    state: str
    author: str | None
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None
    url: str
    labels: list[str] = field(default_factory=list)


def describe_reference(reference: str) -> str:
    """How a history document is named to a reader: `commit 26d48e0634e6`, `pull request #12`."""
    if reference.startswith(COMMIT_PREFIX):
        return f"commit {reference.removeprefix(COMMIT_PREFIX)[:12]}"
    if reference.startswith(PULL_PREFIX):
        return f"pull request #{reference.removeprefix(PULL_PREFIX)}"
    if reference.startswith(ISSUE_PREFIX):
        return f"issue #{reference.removeprefix(ISSUE_PREFIX)}"
    return reference


def reference_url(source: str, reference: str) -> str | None:
    """Where a history document can be read on the web, for a repository hosted on GitHub."""
    match = re.match(r"^(?:https?://|git@)github\.com[/:]([^/]+)/([^/]+?)(?:\.git)?/?$", source)
    if match is None:
        return None
    base = f"https://github.com/{match.group(1)}/{match.group(2)}"
    if reference.startswith(COMMIT_PREFIX):
        return f"{base}/commit/{reference.removeprefix(COMMIT_PREFIX)}"
    if reference.startswith(PULL_PREFIX):
        return f"{base}/pull/{reference.removeprefix(PULL_PREFIX)}"
    if reference.startswith(ISSUE_PREFIX):
        return f"{base}/issues/{reference.removeprefix(ISSUE_PREFIX)}"
    return None
