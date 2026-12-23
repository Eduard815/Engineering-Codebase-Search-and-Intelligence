import json
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

from codesearch.answering.context import Source
from codesearch.answering.router import QuestionRouter, is_about_history
from codesearch.answering.service import Answer
from codesearch.chunking.model import MAX_CHUNK_CHARS, ChunkKind
from codesearch.history.documents import commit_document, issue_document
from codesearch.history.git_log import commits_touching_lines, read_commits
from codesearch.history.github import GitHubClient, GitHubError, parse_repository
from codesearch.history.model import (
    CommitInfo,
    FileChange,
    IssueInfo,
    describe_reference,
    reference_url,
)
from codesearch.search.service import SearchResult
from tests.git_support import GitRepo

WHEN = datetime(2024, 12, 6, 10, 0, tzinfo=UTC)


# --- reading git -----------------------------------------------------------------


@pytest.fixture
def repo(tmp_path: Path) -> GitRepo:
    return GitRepo(tmp_path)


def test_commits_come_newest_first_with_message_and_files(repo: GitRepo) -> None:
    repo.write("app.py", "def run():\n    return 1\n")
    repo.write("README.md", "# App\n")
    first = repo.commit("Add the app")
    repo.write("app.py", "def run():\n    return 2\n\n\ndef stop():\n    return 0\n")
    second = repo.commit("Return two (#12)\n\nOne was not enough.\nSee the discussion.")

    commits = read_commits(repo.root)

    assert [c.sha for c in commits] == [second, first]
    newest = commits[0]
    assert newest.author == "Test Author"
    assert newest.subject == "Return two (#12)"
    assert newest.body == "One was not enough.\nSee the discussion."
    assert newest.pull_number == 12
    assert newest.files == [FileChange("app.py", additions=5, deletions=1)]
    assert newest.authored_at.tzinfo is not None
    assert commits[1].pull_number is None
    assert {f.path for f in commits[1].files} == {"app.py", "README.md"}


def test_commits_can_be_limited_and_read_from_a_point_on(repo: GitRepo) -> None:
    shas = []
    for n in range(4):
        repo.write("n.txt", f"{n}\n")
        shas.append(repo.commit(f"commit {n}"))

    assert [c.sha for c in read_commits(repo.root, limit=2)] == [shas[3], shas[2]]
    assert [c.sha for c in read_commits(repo.root, after=shas[1])] == [shas[3], shas[2]]
    assert read_commits(repo.root, after=shas[3]) == []


def test_the_history_of_some_lines_follows_them_back(repo: GitRepo) -> None:
    repo.write("m.py", "def a():\n    return 1\n\n\ndef b():\n    return 1\n")
    created = repo.commit("add a and b")
    repo.write("m.py", "def a():\n    return 1\n\n\ndef b():\n    return 2\n")
    edited_b = repo.commit("change b")
    # Lines inserted above move `b` down; this commit does not change `b` itself.
    repo.write("m.py", "import os\n\n\ndef a():\n    return 1\n\n\ndef b():\n    return 2\n")
    repo.commit("add an import")

    assert commits_touching_lines(repo.root, "m.py", 8, 9, limit=10) == [edited_b, created]
    assert commits_touching_lines(repo.root, "m.py", 8, 9, limit=1) == [edited_b]


# --- documents ---------------------------------------------------------------------


def commit(subject: str = "Fix timeouts (#7)", body: str = "", files: int = 2) -> CommitInfo:
    return CommitInfo(
        sha="a" * 40,
        author="Ada",
        authored_at=WHEN,
        subject=subject,
        body=body,
        files=[FileChange(f"pkg/f{n}.py", 1, 1) for n in range(files)],
    )


def issue(number: int = 7, pull: bool = True, body: str = "Details.", **changes: Any) -> IssueInfo:
    values: dict[str, Any] = {
        "number": number,
        "is_pull_request": pull,
        "title": "Fix timeouts",
        "body": body,
        "state": "merged" if pull else "open",
        "author": "ada",
        "created_at": WHEN,
        "updated_at": WHEN,
        "closed_at": None,
        "url": f"https://github.com/acme/widgets/pull/{number}",
        "labels": ["bug"],
    }
    values.update(changes)
    return IssueInfo(**values)


def test_a_commit_document_says_who_when_what_and_which_files() -> None:
    document = commit_document(commit(body="The pool was never released."))

    assert (document.kind, document.path, document.title) == (
        ChunkKind.COMMIT,
        "commit:" + "a" * 40,
        "Fix timeouts (#7)",
    )
    assert document.text == (
        "Commit aaaaaaaaaaaa by Ada on 2024-12-06\n"
        "Fix timeouts (#7)\n\n"
        "The pool was never released.\n\n"
        "Files changed: pkg/f0.py, pkg/f1.py"
    )
    assert (document.start_line, document.end_line) == (0, 0)


def test_a_sweeping_commit_lists_only_some_of_its_files() -> None:
    document = commit_document(commit(files=40))

    assert document.text.endswith("pkg/f14.py and 25 more")


def test_a_pull_request_document_is_tied_to_the_commit_it_merged_as() -> None:
    document = issue_document(issue(), merged_as=commit())

    assert (document.kind, document.path) == (ChunkKind.PULL, "pull:7")
    assert document.text == (
        "Pull request #7: Fix timeouts\n"
        "Merged, opened 2024-12-06 by ada\n"
        "Labels: bug\n"
        "Merged as commit aaaaaaaaaaaa\n"
        "Files changed: pkg/f0.py, pkg/f1.py\n\n"
        "Details."
    )


def test_an_issue_document_and_a_long_body_is_cut() -> None:
    document = issue_document(issue(number=9, pull=False, body="x" * 10_000))

    assert (document.kind, document.path) == (ChunkKind.ISSUE, "issue:9")
    assert document.text.startswith("Issue #9: Fix timeouts\nOpen, opened 2024-12-06 by ada\n")
    assert len(document.text) == MAX_CHUNK_CHARS


def test_references_are_named_and_linked() -> None:
    source = "https://github.com/acme/widgets.git"

    assert describe_reference("commit:" + "a" * 40) == "commit aaaaaaaaaaaa"
    assert describe_reference("pull:7") == "pull request #7"
    assert describe_reference("issue:9") == "issue #9"
    assert reference_url(source, "pull:7") == "https://github.com/acme/widgets/pull/7"
    assert reference_url(source, "issue:9") == "https://github.com/acme/widgets/issues/9"
    assert reference_url("git@github.com:acme/widgets.git", "commit:abc") == (
        "https://github.com/acme/widgets/commit/abc"
    )
    assert reference_url("/home/me/widgets", "pull:7") is None
    assert parse_repository("https://github.com/acme/widgets") == ("acme", "widgets")
    assert parse_repository("https://gitlab.com/acme/widgets") is None


def test_a_history_source_is_located_by_its_reference_not_by_lines() -> None:
    history = Source(1, "pull:7", 0, 0, "pull", "Fix timeouts", "text")
    code = Source(2, "pkg/mod.py", 10, 20, "function", "pkg.mod.f", "code")

    assert history.location == "pull request #7"
    assert code.location == "pkg/mod.py:10-20"


# --- the GitHub API ------------------------------------------------------------------


def api_issue(number: int, **changes: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "number": number,
        "title": f"Title {number}",
        "body": f"Body {number}",
        "state": "closed",
        "user": {"login": "ada"},
        "created_at": "2024-01-02T03:04:05Z",
        "updated_at": "2024-02-03T04:05:06Z",
        "closed_at": "2024-02-03T04:05:06Z",
        "html_url": f"https://github.com/acme/widgets/issues/{number}",
        "labels": [{"name": "bug"}, {"name": "http2"}],
    }
    item.update(changes)
    return item


class _GitHub(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        server: Any = self.server
        server.requests.append((self.path, self.headers.get("Authorization")))
        status, pages = server.reply
        if status != 200:
            self.send_response(status)
            self.send_header("X-RateLimit-Remaining", "0")
            self.end_headers()
            self.wfile.write(b'{"message": "API rate limit exceeded"}')
            return
        page = 2 if "page=2" in self.path else 1
        self.send_response(200)
        if page < len(pages):
            base = f"http://127.0.0.1:{server.server_port}"
            self.send_header("Link", f'<{base}/repos/acme/widgets/issues?page=2>; rel="next"')
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(pages[page - 1]).encode())

    def log_message(self, *args: Any) -> None:
        pass


@pytest.fixture
def github() -> Iterator[Any]:
    server: Any = HTTPServer(("127.0.0.1", 0), _GitHub)
    server.requests = []
    server.reply = (200, [[]])
    thread = threading.Thread(
        target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True
    )
    thread.start()
    yield server
    server.shutdown()
    server.server_close()


def client_for(server: Any, token: str | None = None) -> GitHubClient:
    return GitHubClient(f"http://127.0.0.1:{server.server_port}", token, timeout=5)


def test_issues_are_read_page_by_page_and_told_apart_from_pull_requests(github: Any) -> None:
    merged = {"merged_at": "2024-02-03T04:05:06Z"}
    github.reply = (
        200,
        [
            [api_issue(1), api_issue(2, pull_request=merged, body=None)],
            [api_issue(3, pull_request={"merged_at": None}, state="open", closed_at=None)],
        ],
    )

    issues = list(client_for(github).issues("acme", "widgets"))

    assert [(i.number, i.is_pull_request, i.state) for i in issues] == [
        (1, False, "closed"),
        (2, True, "merged"),
        (3, True, "open"),
    ]
    first = issues[0]
    assert (first.title, first.body, first.author) == ("Title 1", "Body 1", "ada")
    assert first.labels == ["bug", "http2"]
    assert first.created_at == datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC)
    assert issues[1].body == ""  # GitHub sends null for an empty description
    assert issues[2].closed_at is None
    assert len(github.requests) == 2
    assert "state=all" in github.requests[0][0] and "per_page=100" in github.requests[0][0]


def test_since_and_token_are_sent_when_given(github: Any) -> None:
    since = datetime(2024, 5, 6, 7, 8, 9, tzinfo=UTC)

    list(client_for(github, token="secret").issues("acme", "widgets", since=since))

    path, authorization = github.requests[0]
    assert "since=2024-05-06T07:08:09Z" in path
    assert authorization == "Bearer secret"


def test_no_token_means_no_authorization_header(github: Any) -> None:
    list(client_for(github).issues("acme", "widgets"))

    assert github.requests[0][1] is None


def test_an_exhausted_rate_limit_is_explained(github: Any) -> None:
    github.reply = (403, [])

    with pytest.raises(GitHubError, match="rate limit is used up.*CODESEARCH_GITHUB_TOKEN"):
        list(client_for(github).issues("acme", "widgets"))


# --- routing questions -------------------------------------------------------------


@pytest.mark.parametrize(
    "question",
    [
        "Why was the app shortcut removed?",
        "When was HTTP/2 support added?",
        "Which commit changed the default timeout?",
        "Who introduced the Limits class?",
        "Is there an issue about proxy authentication?",
        "What changed in the handling of redirects?",
        "Which pull request added zstd decoding?",
        "Was verify deprecated in 0.28?",
    ],
)
def test_questions_about_the_past_are_recognised(question: str) -> None:
    assert is_about_history(question)


@pytest.mark.parametrize(
    "question",
    [
        "How is the access token validated?",
        "Why does send call _send_handling_auth?",
        "Where is the timeout configured?",
        "AsyncClient",
    ],
)
def test_questions_about_the_code_are_not(question: str) -> None:
    assert not is_about_history(question)


class FakeAnswers:
    def __init__(self) -> None:
        self.asked: list[str] = []
        self.answered_from: list[list[SearchResult]] = []

    def ask(self, session: Any, repo_id: int, question: str) -> Answer:
        self.asked.append(question)
        return Answer(question, "from code", [], [], [], abstained=False)

    def answer_from(self, question: str, results: list[SearchResult]) -> Answer:
        self.answered_from.append(list(results))
        return Answer(question, "from history", [], [], [], abstained=False)


class FakeSession:
    """`answer_about_dependents` looks the names up; none exist here."""

    def execute(self, statement: Any) -> list[Any]:
        return []


def router(answers: FakeAnswers, found: list[SearchResult]) -> QuestionRouter:
    return QuestionRouter(
        answers,  # type: ignore[arg-type]
        chat=None,  # type: ignore[arg-type]
        max_sources=4,
        max_context_chars=1000,
        history=lambda repo_id, question, limit: found,
    )


HIT = SearchResult("pull:7", 0, 0, "pull", "Fix timeouts", 1.0, "Pull request #7: Fix timeouts")


def test_a_history_question_is_answered_from_history() -> None:
    answers = FakeAnswers()

    answer = router(answers, [HIT]).ask(FakeSession(), 1, "why was the timeout changed?")  # type: ignore[arg-type]

    assert answer.text == "from history"
    assert answers.answered_from == [[HIT]] and answers.asked == []


def test_without_any_history_the_question_goes_to_the_code() -> None:
    answers = FakeAnswers()

    answer = router(answers, []).ask(FakeSession(), 1, "why was the timeout changed?")  # type: ignore[arg-type]

    assert answer.text == "from code"
    assert answers.asked == ["why was the timeout changed?"]


def test_a_code_question_never_searches_history() -> None:
    answers = FakeAnswers()

    answer = router(answers, [HIT]).ask(FakeSession(), 1, "how is the timeout applied?")  # type: ignore[arg-type]

    assert answer.text == "from code"
    assert answers.answered_from == []
