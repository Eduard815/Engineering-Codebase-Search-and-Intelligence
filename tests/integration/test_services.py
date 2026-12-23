from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text

from codesearch.api.app import create_app
from codesearch.db.session import get_engine

pytestmark = pytest.mark.integration

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_readiness_against_real_services() -> None:
    response = TestClient(create_app()).get("/health/ready")

    assert response.json() == {
        "status": "ok",
        "services": {"postgres": "ok", "qdrant": "ok", "redis": "ok"},
    }
    assert response.status_code == 200


def test_migrations_apply_to_head() -> None:
    command.upgrade(Config(PROJECT_ROOT / "alembic.ini"), "head")

    with get_engine().connect() as connection:
        tables = connection.execute(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        ).scalars()
        assert "alembic_version" in set(tables)
