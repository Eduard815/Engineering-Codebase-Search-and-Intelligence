from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel
from sqlalchemy import text

from codesearch.clients import get_qdrant_probe, get_redis
from codesearch.db.session import get_engine

router = APIRouter(tags=["health"])


class Liveness(BaseModel):
    status: Literal["ok"] = "ok"


class Readiness(BaseModel):
    status: Literal["ok", "degraded"]
    # Per service: "ok", or the exception class name when the check failed.
    services: dict[str, str]


def _check_postgres() -> None:
    with get_engine().connect() as connection:
        connection.execute(text("SELECT 1"))


def _check_qdrant() -> None:
    get_qdrant_probe().get_collections()


def _check_redis() -> None:
    get_redis().ping()


CHECKS: dict[str, Callable[[], None]] = {
    "postgres": _check_postgres,
    "qdrant": _check_qdrant,
    "redis": _check_redis,
}


@router.get("/health")
def liveness() -> Liveness:
    """The process is up. Does not touch any backing service."""
    return Liveness()


@router.get("/health/ready")
def readiness(response: Response) -> Readiness:
    """Every backing service answers. Returns 503 if any of them does not."""
    services: dict[str, str] = {}
    for name, check in CHECKS.items():
        try:
            check()
        except Exception as exc:
            # Only the class name: messages can contain connection strings.
            services[name] = type(exc).__name__
        else:
            services[name] = "ok"

    healthy = all(result == "ok" for result in services.values())
    if not healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return Readiness(status="ok" if healthy else "degraded", services=services)
