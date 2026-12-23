"""Receive push notifications from GitHub and queue the re-indexing they call for."""

import hashlib
import hmac
import json
import re
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import select

from codesearch.api.deps import DeliveriesDep, JobQueueDep, SessionDep
from codesearch.config import get_settings
from codesearch.db.models import Repository

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


class WebhookOut(BaseModel):
    # "queued", "ignored", "duplicate" or "pong".
    status: str
    reason: str | None = None
    # One job per index of the repository; usually one.
    jobs: list[str] = []


async def raw_body(request: Request) -> bytes:
    # The signature is computed over the exact bytes sent, not over re-encoded JSON.
    return await request.body()


def signature_is_valid(secret: str, body: bytes, header: str | None) -> bool:
    if not header:
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header)


def normalise_repository_url(url: str) -> str:
    """One spelling for every way of writing a repository's address.

    `https://github.com/Owner/Name.git` and `git@github.com:owner/name` both
    become `github.com/owner/name`.
    """
    text = url.strip().lower()
    text = re.sub(r"^(https?|ssh|git)://", "", text)
    text = re.sub(r"^git@", "", text)
    text = text.replace(":", "/", 1) if "/" not in text.split(":", 1)[0] else text
    return text.removesuffix("/").removesuffix(".git")


@router.post("/github")
def github(
    response: Response,
    session: SessionDep,
    queue: JobQueueDep,
    deliveries: DeliveriesDep,
    body: Annotated[bytes, Depends(raw_body)],
    event: Annotated[str | None, Header(alias="X-GitHub-Event")] = None,
    signature: Annotated[str | None, Header(alias="X-Hub-Signature-256")] = None,
    delivery: Annotated[str | None, Header(alias="X-GitHub-Delivery")] = None,
) -> WebhookOut:
    """A push to the default branch of an indexed repository queues an incremental update."""
    secret = get_settings().github_webhook_secret
    if not secret:
        # Without a secret anyone could make the service fetch and index on demand.
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "webhooks are not configured: set CODESEARCH_GITHUB_WEBHOOK_SECRET",
        )
    if not signature_is_valid(secret, body, signature):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid signature")

    if event == "ping":
        return WebhookOut(status="pong")
    if event != "push":
        return WebhookOut(status="ignored", reason=f"event {event!r} is not handled")

    try:
        payload: dict[str, Any] = json.loads(body)
        ref = payload["ref"]
        commit = payload["after"]
        info = payload["repository"]
        default_branch = info["default_branch"]
        urls = [info[key] for key in ("clone_url", "html_url", "ssh_url") if info.get(key)]
    except (ValueError, KeyError, TypeError) as error:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "malformed push event") from error

    if ref != f"refs/heads/{default_branch}":
        return WebhookOut(status="ignored", reason=f"{ref} is not the default branch")
    if payload.get("deleted"):
        return WebhookOut(status="ignored", reason="the branch was deleted")

    wanted = {normalise_repository_url(url) for url in urls}
    matching = [
        candidate
        for candidate in session.scalars(select(Repository))
        if normalise_repository_url(candidate.source) in wanted
    ]
    if not matching:
        return WebhookOut(status="ignored", reason="this repository is not indexed here")

    if delivery and not deliveries.first_time(delivery):
        return WebhookOut(status="duplicate", reason=f"delivery {delivery} was already handled")

    response.status_code = status.HTTP_202_ACCEPTED
    # The same repository may be indexed more than once, under different names.
    jobs = [queue.enqueue_sync(repository.id, commit) for repository in matching]
    return WebhookOut(status="queued", jobs=jobs)
