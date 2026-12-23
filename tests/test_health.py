from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from codesearch.api import health
from codesearch.api.app import create_app


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def _passes() -> None:
    return None


def _fails() -> None:
    raise ConnectionError("postgresql://user:secret@host/db refused")


def _use_checks(monkeypatch: pytest.MonkeyPatch, checks: dict[str, Callable[[], None]]) -> None:
    monkeypatch.setattr(health, "CHECKS", checks)


def test_liveness_does_not_depend_on_services(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_checks(monkeypatch, {"postgres": _fails})

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_ok_when_every_service_answers(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_checks(monkeypatch, {"postgres": _passes, "qdrant": _passes, "redis": _passes})

    response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "services": {"postgres": "ok", "qdrant": "ok", "redis": "ok"},
    }


def test_readiness_names_the_failing_service(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_checks(monkeypatch, {"postgres": _fails, "qdrant": _passes, "redis": _passes})

    response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json() == {
        "status": "degraded",
        "services": {"postgres": "ConnectionError", "qdrant": "ok", "redis": "ok"},
    }


def test_readiness_does_not_leak_error_messages(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_checks(monkeypatch, {"postgres": _fails})

    response = client.get("/health/ready")

    assert "secret" not in response.text
