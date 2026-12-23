"""The demo page is served by the API itself and asks only for things the API has."""

import re

import pytest
from fastapi.testclient import TestClient

from codesearch.api.app import WEB, create_app


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def test_the_page_is_served_at_the_root(client: TestClient) -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "<title>Codebase Search</title>" in response.text


@pytest.mark.parametrize(
    ("path", "content_type"),
    [("/static/app.js", "text/javascript"), ("/static/styles.css", "text/css")],
)
def test_the_page_finds_its_files(client: TestClient, path: str, content_type: str) -> None:
    page = client.get("/").text
    assert path in page

    response = client.get(path)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith(content_type)


@pytest.mark.parametrize("path", ["/", "/static/app.js", "/static/styles.css"])
def test_the_browser_is_told_to_ask_before_reusing_its_copy(client: TestClient, path: str) -> None:
    first = client.get(path)

    assert first.headers["cache-control"] == "no-cache"
    if path != "/":
        # And asking is cheap: an unchanged file is answered with "not modified".
        # (The page itself, a few kilobytes, is simply sent again.)
        again = client.get(path, headers={"If-None-Match": first.headers["etag"]})
        assert again.status_code == 304


def test_the_page_is_left_out_of_the_api_description(client: TestClient) -> None:
    assert "/" not in client.get("/openapi.json").json()["paths"]


def test_every_element_the_script_looks_up_is_on_the_page() -> None:
    page = (WEB / "index.html").read_text(encoding="utf-8")
    script = (WEB / "static" / "app.js").read_text(encoding="utf-8")
    on_page = set(re.findall(r'\bid="([^"]+)"', page))

    # $("ask-form") and onSubmit("ask-form", "ask-output", ...): ids written out in
    # the script. Ids built at run time, such as the source cards, are not checked.
    looked_up = set(re.findall(r'\$\("([^"]+)"\)', script))
    for form, output in re.findall(r'onSubmit\("([^"]+)", "([^"]+)"', script):
        looked_up |= {form, output}

    assert looked_up, "the pattern no longer matches how the script looks elements up"
    assert looked_up <= on_page, f"not on the page: {sorted(looked_up - on_page)}"


def test_the_script_calls_only_routes_the_api_has(client: TestClient) -> None:
    script = (WEB / "static" / "app.js").read_text(encoding="utf-8")
    routes = client.get("/openapi.json").json()["paths"]
    # "/repos/{repo_id}/file" is written `/repos/${repoId()}/file` in the script.
    patterns = [re.compile(re.sub(r"\{[^}]+\}", r"[^/]+", route) + r"$") for route in routes]

    called = set(re.findall(r'api\(\s*[`"](/[^?`"]*)', script))
    called |= set(re.findall(r'fetch\("(/[^?"]*)"', script))

    assert called, "the pattern no longer matches how the script calls the API"
    for path in called:
        assert any(pattern.match(path) for pattern in patterns), f"{path} is not an API route"
