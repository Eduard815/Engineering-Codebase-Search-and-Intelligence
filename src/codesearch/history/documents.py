"""Turn commits, pull requests and issues into documents that can be searched like code.

A history document is a `Chunk` whose path is a reference (`commit:<sha>`,
`pull:<number>`, `issue:<number>`) instead of a file, and which has no lines.
That lets the vector store, the search and the citations treat it as they
treat everything else.
"""

from collections.abc import Sequence

from codesearch.chunking.model import MAX_CHUNK_CHARS, Chunk, ChunkKind
from codesearch.history.model import (
    COMMIT_PREFIX,
    ISSUE_PREFIX,
    PULL_PREFIX,
    CommitInfo,
    IssueInfo,
)

# A commit touching more files than this is listed by count, not by name.
_MAX_LISTED_FILES = 15


def _files(paths: Sequence[str]) -> str:
    listed = ", ".join(paths[:_MAX_LISTED_FILES])
    more = len(paths) - _MAX_LISTED_FILES
    return listed + (f" and {more} more" if more > 0 else "")


def _document(kind: ChunkKind, reference: str, title: str, text: str) -> Chunk:
    # Long discussions are cut: the title and the opening carry what it is about.
    text = text.strip()[:MAX_CHUNK_CHARS]
    return Chunk(
        kind=kind,
        path=reference,
        title=title,
        start_line=0,
        end_line=0,
        content=text,
        text=text,
    )


def commit_document(commit: CommitInfo) -> Chunk:
    lines = [
        f"Commit {commit.sha[:12]} by {commit.author} on {commit.authored_at.date()}",
        commit.subject,
    ]
    if commit.body:
        lines += ["", commit.body]
    if commit.files:
        lines += ["", f"Files changed: {_files([f.path for f in commit.files])}"]
    return _document(
        ChunkKind.COMMIT, f"{COMMIT_PREFIX}{commit.sha}", commit.subject, "\n".join(lines)
    )


def issue_document(issue: IssueInfo, merged_as: CommitInfo | None = None) -> Chunk:
    """`merged_as` is the commit a pull request landed as, when the history has it:
    it ties the discussion to the files it changed."""
    what = "Pull request" if issue.is_pull_request else "Issue"
    lines = [
        f"{what} #{issue.number}: {issue.title}",
        f"{issue.state.capitalize()}, opened {issue.created_at.date()}"
        + (f" by {issue.author}" if issue.author else ""),
    ]
    if issue.labels:
        lines.append(f"Labels: {', '.join(issue.labels)}")
    if merged_as is not None:
        lines.append(f"Merged as commit {merged_as.sha[:12]}")
        if merged_as.files:
            lines.append(f"Files changed: {_files([f.path for f in merged_as.files])}")
    if issue.body.strip():
        lines += ["", issue.body.strip()]
    kind = ChunkKind.PULL if issue.is_pull_request else ChunkKind.ISSUE
    prefix = PULL_PREFIX if issue.is_pull_request else ISSUE_PREFIX
    return _document(kind, f"{prefix}{issue.number}", issue.title, "\n".join(lines))
