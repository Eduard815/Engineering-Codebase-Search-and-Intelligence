"""The optional API key: off unless set, then in front of all but health and the webhook."""

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from codesearch.api.app import create_app
from codesearch.api.auth import require_api_key
from codesearch.config import Settings, get_settings


def small_app(key: str | None) -> TestClient:
    """One protected route that needs no database, with the key the server is given."""
    router = APIRouter()

    @router.get("/work")
    def work() -> dict[str, bool]:
        return {"done": True}

    app = FastAPI()
    app.include_router(router, dependencies=[Depends(require_api_key)])
    app.dependency_overrides[get_settings] = lambda: Settings(api_key=key)
    return TestClient(app)


def test_without_a_key_set_nothing_is_asked() -> None:
    assert small_app(None).get("/work").status_code == 200
    # An empty value, as docker-compose passes when the variable is not set, is no key.
    assert small_app("").get("/work").status_code == 200


def test_with_a_key_set_a_request_without_it_is_refused() -> None:
    response = small_app("s3cret").get("/work")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json() == {"detail": "this server asks for an API key"}


@pytest.mark.parametrize(
    "sent", ["Bearer wrong", "Bearer s3cre", "Bearer s3cretx", "s3cret", "Basic s3cret"]
)
def test_a_wrong_or_misplaced_key_is_refused(sent: str) -> None:
    response = small_app("s3cret").get("/work", headers={"Authorization": sent})

    assert response.status_code == 401


def test_the_right_key_is_let_through() -> None:
    response = small_app("s3cret").get("/work", headers={"Authorization": "Bearer s3cret"})

    assert response.status_code == 200
    assert response.json() == {"done": True}


@pytest.fixture
def locked() -> TestClient:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(api_key="s3cret")
    return TestClient(app)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/repos"),
        ("GET", "/repos/1/symbols"),
        ("GET", "/repos/1/file?path=a.py"),
        ("POST", "/repos/1/sync"),
        ("GET", "/repos/1/runs"),
        ("GET", "/search?repo_id=1&q=x"),
        ("POST", "/ask"),
        ("GET", "/impact?repo_id=1&symbol=x"),
        ("GET", "/history/search?repo_id=1&q=x"),
        ("GET", "/history/symbol?repo_id=1&symbol=x"),
    ],
)
def test_every_route_that_reads_or_queues_work_is_behind_the_key(
    locked: TestClient, method: str, path: str
) -> None:
    # Refused before anything else happens: no database is there to answer in this test.
    assert locked.request(method, path).status_code == 401


def test_health_and_the_page_stay_open(locked: TestClient) -> None:
    assert locked.get("/health").status_code == 200
    assert locked.get("/").status_code == 200
    assert locked.get("/static/app.js").status_code == 200


def test_the_api_description_says_which_routes_want_the_key() -> None:
    paths = create_app().openapi()["paths"]

    wants_key = {
        path
        for path, operations in paths.items()
        if any("security" in o for o in operations.values())
    }
    assert {"/health", "/health/ready", "/webhooks/github"}.isdisjoint(wants_key)
    assert wants_key == set(paths) - {"/health", "/health/ready", "/webhooks/github"}
