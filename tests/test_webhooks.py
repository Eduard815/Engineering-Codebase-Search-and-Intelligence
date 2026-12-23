import hashlib
import hmac
import json
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient

from codesearch.api import webhooks
from codesearch.api.app import create_app
from codesearch.api.deps import get_deliveries, get_job_queue, get_session
from codesearch.api.webhooks import normalise_repository_url, signature_is_valid
from codesearch.config import Settings

SECRET = "test-secret"
COMMIT = "a" * 40


@dataclass
class StoredRepository:
    id: int
    source: str


class FakeSession:
    """Stands in for the database: the webhook only lists the repositories."""

    def __init__(self, repositories: list[StoredRepository]) -> None:
        self.repositories = repositories

    def scalars(self, statement: Any) -> Iterator[StoredRepository]:
        return iter(self.repositories)


class FakeQueue:
    def __init__(self) -> None:
        self.jobs: list[tuple[int, str | None, bool]] = []

    def enqueue_sync(self, repo_id: int, ref: str | None = None, *, full: bool = False) -> str:
        self.jobs.append((repo_id, ref, full))
        return f"job-{len(self.jobs)}"


class FakeDeliveries:
    def __init__(self) -> None:
        self.seen: set[str] = set()

    def first_time(self, delivery_id: str) -> bool:
        new = delivery_id not in self.seen
        self.seen.add(delivery_id)
        return new


@pytest.fixture
def queue() -> FakeQueue:
    return FakeQueue()


@pytest.fixture
def client(queue: FakeQueue, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(webhooks, "get_settings", lambda: Settings(github_webhook_secret=SECRET))
    app = create_app()
    stored = [StoredRepository(7, "https://github.com/acme/widgets")]
    app.dependency_overrides[get_session] = lambda: FakeSession(stored)
    app.dependency_overrides[get_job_queue] = lambda: queue
    deliveries = FakeDeliveries()
    app.dependency_overrides[get_deliveries] = lambda: deliveries
    return TestClient(app)


def push_event(**overrides: Any) -> dict[str, Any]:
    event = {
        "ref": "refs/heads/main",
        "after": COMMIT,
        "repository": {
            "full_name": "acme/widgets",
            "default_branch": "main",
            "clone_url": "https://github.com/acme/widgets.git",
            "html_url": "https://github.com/acme/widgets",
            "ssh_url": "git@github.com:acme/widgets.git",
        },
    }
    event.update(overrides)
    return event


def send(
    client: TestClient,
    payload: Any,
    *,
    event: str = "push",
    secret: str | None = SECRET,
    delivery: str | None = "delivery-1",
) -> Any:
    body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    headers = {"X-GitHub-Event": event, "Content-Type": "application/json"}
    if secret is not None:
        digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        headers["X-Hub-Signature-256"] = f"sha256={digest}"
    if delivery is not None:
        headers["X-GitHub-Delivery"] = delivery
    return client.post("/webhooks/github", content=body, headers=headers)


def test_a_signed_push_to_the_default_branch_queues_an_update(
    client: TestClient, queue: FakeQueue
) -> None:
    response = send(client, push_event())

    assert response.status_code == 202
    assert response.json() == {"status": "queued", "reason": None, "jobs": ["job-1"]}
    # The update is for the pushed commit, of the repository the event names.
    assert queue.jobs == [(7, COMMIT, False)]


@pytest.mark.parametrize("secret", [None, "wrong-secret"])
def test_an_unsigned_or_wrongly_signed_request_is_rejected(
    client: TestClient, queue: FakeQueue, secret: str | None
) -> None:
    response = send(client, push_event(), secret=secret)

    assert response.status_code == 401
    assert queue.jobs == []


def test_the_signature_covers_the_exact_bytes_sent(client: TestClient, queue: FakeQueue) -> None:
    signed = json.dumps(push_event()).encode()
    digest = hmac.new(SECRET.encode(), signed, hashlib.sha256).hexdigest()
    tampered = signed.replace(COMMIT.encode(), b"b" * 40)

    response = client.post(
        "/webhooks/github",
        content=tampered,
        headers={"X-GitHub-Event": "push", "X-Hub-Signature-256": f"sha256={digest}"},
    )

    assert response.status_code == 401
    assert queue.jobs == []


def test_without_a_configured_secret_nothing_is_accepted(
    queue: FakeQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(webhooks, "get_settings", lambda: Settings(github_webhook_secret=None))
    app = create_app()
    app.dependency_overrides[get_session] = lambda: FakeSession([])
    app.dependency_overrides[get_job_queue] = lambda: queue
    app.dependency_overrides[get_deliveries] = FakeDeliveries

    response = send(TestClient(app), push_event())

    assert response.status_code == 503
    assert "CODESEARCH_GITHUB_WEBHOOK_SECRET" in response.json()["detail"]
    assert queue.jobs == []


def test_a_repeated_delivery_is_not_queued_twice(client: TestClient, queue: FakeQueue) -> None:
    first = send(client, push_event(), delivery="same-id")
    second = send(client, push_event(), delivery="same-id")

    assert first.status_code == 202
    assert (second.status_code, second.json()["status"]) == (200, "duplicate")
    assert len(queue.jobs) == 1


@pytest.mark.parametrize(
    ("payload", "reason"),
    [
        (push_event(ref="refs/heads/feature"), "refs/heads/feature is not the default branch"),
        (push_event(ref="refs/tags/v1"), "refs/tags/v1 is not the default branch"),
        (push_event(deleted=True), "the branch was deleted"),
        (
            push_event(
                repository={
                    "default_branch": "main",
                    "clone_url": "https://github.com/acme/other.git",
                }
            ),
            "this repository is not indexed here",
        ),
    ],
)
def test_pushes_that_do_not_concern_an_indexed_default_branch_are_ignored(
    client: TestClient, queue: FakeQueue, payload: dict[str, Any], reason: str
) -> None:
    response = send(client, payload)

    assert response.status_code == 200
    assert response.json() == {"status": "ignored", "reason": reason, "jobs": []}
    assert queue.jobs == []


def test_ping_and_other_events(client: TestClient, queue: FakeQueue) -> None:
    assert send(client, {"zen": "Keep it logically awesome."}, event="ping").json()["status"] == (
        "pong"
    )
    assert send(client, {"action": "opened"}, event="issues").json()["status"] == "ignored"
    assert queue.jobs == []


@pytest.mark.parametrize("body", [b"not json", json.dumps({"ref": "refs/heads/main"}).encode()])
def test_a_malformed_push_is_a_bad_request(
    client: TestClient, queue: FakeQueue, body: bytes
) -> None:
    response = send(client, body)

    assert response.status_code == 400
    assert queue.jobs == []


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/Acme/Widgets.git",
        "https://github.com/acme/widgets/",
        "http://github.com/acme/widgets",
        "git@github.com:acme/widgets.git",
        "ssh://git@github.com/acme/widgets.git",
    ],
)
def test_every_spelling_of_a_repository_address_is_the_same_repository(url: str) -> None:
    assert normalise_repository_url(url) == "github.com/acme/widgets"


def test_signature_check() -> None:
    body = b'{"a": 1}'
    good = "sha256=" + hmac.new(b"key", body, hashlib.sha256).hexdigest()

    assert signature_is_valid("key", body, good)
    assert not signature_is_valid("other", body, good)
    assert not signature_is_valid("key", body + b" ", good)
    assert not signature_is_valid("key", body, None)
    assert not signature_is_valid("key", body, good.removeprefix("sha256="))


def test_every_index_of_the_pushed_repository_is_updated(
    queue: FakeQueue, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(webhooks, "get_settings", lambda: Settings(github_webhook_secret=SECRET))
    app = create_app()
    stored = [
        StoredRepository(7, "https://github.com/acme/widgets"),
        StoredRepository(8, "git@github.com:acme/widgets.git"),
        StoredRepository(9, "https://github.com/acme/other"),
    ]
    app.dependency_overrides[get_session] = lambda: FakeSession(stored)
    app.dependency_overrides[get_job_queue] = lambda: queue
    app.dependency_overrides[get_deliveries] = FakeDeliveries

    response = send(TestClient(app), push_event())

    assert response.json()["jobs"] == ["job-1", "job-2"]
    assert queue.jobs == [(7, COMMIT, False), (8, COMMIT, False)]
