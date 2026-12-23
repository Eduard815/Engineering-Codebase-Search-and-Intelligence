from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

from codesearch.api import ask, graph, health, history, repos, search, webhooks
from codesearch.api.auth import require_api_key
from codesearch.config import get_settings
from codesearch.telemetry import configure_tracing, server_timing, start_recording

WEB = Path(__file__).resolve().parent.parent / "web"

# "Ask me before using your copy." Without it a browser goes on using the script
# it has for a while after the file changed (it guesses a lifetime from the
# file's age), and an older page then talks to a newer API. The answer to the
# question is usually a short "not modified", so this costs little.
_REVALIDATE = {"Cache-Control": "no-cache"}


class _PageFiles(StaticFiles):
    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers.update(_REVALIDATE)
        return response


async def report_timings(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Say in `Server-Timing` which stages the request went through and how long each took.

    For the browser's network panel and for the demo page.
    """
    timings = start_recording()
    response = await call_next(request)
    if timings:
        response.headers["Server-Timing"] = server_timing(timings)
    return response


def create_app() -> FastAPI:
    app = FastAPI(
        title="Codebase Search",
        description="Search and question answering over source code repositories.",
        version="0.1.0",
    )
    app.middleware("http")(report_timings)

    # Open to anyone who can reach the server: whether it is up, and the webhook,
    # which checks GitHub's signature itself.
    app.include_router(health.router)
    app.include_router(webhooks.router)
    # Behind the key, when one is set.
    for router in (repos.router, search.router, ask.router, graph.router, history.router):
        app.include_router(router, dependencies=[Depends(require_api_key)])

    # The demo page: static files, no build step.
    app.mount("/static", _PageFiles(directory=WEB / "static"), name="static")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(WEB / "index.html", headers=_REVALIDATE)

    if configure_tracing(get_settings(), service="codesearch-api"):
        # One span per request, with its stages inside. Left out: the health checks
        # an orchestrator sends every few seconds, the page's own files, and the
        # spans for each piece of the response being sent, which say nothing.
        FastAPIInstrumentor.instrument_app(
            app, excluded_urls="/health,/static", exclude_spans=["send", "receive"]
        )
    return app


app = create_app()
