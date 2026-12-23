"""Read issues and pull requests from the GitHub API.

Public repositories can be read without a token, at 60 requests an hour; one
request returns up to 100 issues. A token raises the limit and is optional.
"""

import json
import re
import urllib.error
import urllib.request
from collections.abc import Iterator
from datetime import datetime
from typing import Any

from codesearch.history.model import IssueInfo

_PER_PAGE = 100
_NEXT_LINK = re.compile(r'<([^>]+)>;\s*rel="next"')
_GITHUB_URL = re.compile(r"^(?:https?://|git@)github\.com[/:]([^/]+)/([^/]+?)(?:\.git)?/?$")


class GitHubError(RuntimeError):
    pass


def parse_repository(source: str) -> tuple[str, str] | None:
    """`https://github.com/owner/name(.git)` -> (owner, name); None for anything else."""
    match = _GITHUB_URL.match(source.strip())
    return (match.group(1), match.group(2)) if match else None


class GitHubClient:
    def __init__(
        self, api_url: str = "https://api.github.com", token: str | None = None, timeout: float = 30
    ) -> None:
        self._api_url = api_url.rstrip("/")
        self._token = token
        self._timeout = timeout

    def _get(self, url: str) -> tuple[Any, str | None]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "codesearch",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                next_link = _NEXT_LINK.search(response.headers.get("Link") or "")
                return json.load(response), next_link.group(1) if next_link else None
        except urllib.error.HTTPError as error:
            remaining = error.headers.get("X-RateLimit-Remaining")
            if error.code in (403, 429) and remaining == "0":
                raise GitHubError(
                    "GitHub's rate limit is used up; it resets within the hour. "
                    "A token (CODESEARCH_GITHUB_TOKEN) raises the limit."
                ) from error
            detail = error.read().decode("utf-8", errors="replace")[:200]
            raise GitHubError(f"GitHub answered {error.code} for {url}: {detail}") from error
        except (urllib.error.URLError, TimeoutError) as error:
            raise GitHubError(f"cannot reach GitHub at {url}: {error}") from error

    def issues(self, owner: str, name: str, since: datetime | None = None) -> Iterator[IssueInfo]:
        """Every issue and pull request, open or closed; with `since`, those updated after it."""
        first = (
            f"{self._api_url}/repos/{owner}/{name}/issues"
            f"?state=all&per_page={_PER_PAGE}&sort=updated&direction=asc"
        )
        if since is not None:
            first += f"&since={since.strftime('%Y-%m-%dT%H:%M:%SZ')}"
        url: str | None = first
        while url is not None:
            page, url = self._get(url)
            for item in page:
                yield _issue(item)


def _time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def _issue(item: dict[str, Any]) -> IssueInfo:
    created = _time(item["created_at"])
    updated = _time(item["updated_at"])
    assert created is not None and updated is not None
    pull = item.get("pull_request")
    state = item["state"]
    if pull and pull.get("merged_at"):
        state = "merged"
    return IssueInfo(
        number=item["number"],
        is_pull_request=pull is not None,
        title=item["title"] or "",
        body=item.get("body") or "",
        state=state,
        author=(item.get("user") or {}).get("login"),
        created_at=created,
        updated_at=updated,
        closed_at=_time(item.get("closed_at")),
        url=item["html_url"],
        labels=[label["name"] for label in item.get("labels", []) if isinstance(label, dict)],
    )
