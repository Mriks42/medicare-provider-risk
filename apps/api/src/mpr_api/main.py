"""FastAPI app: `uvicorn mpr_api.main:app`.

The API reads only Postgres (brief): the serving tables the pipeline exports, plus the app's own
users and job queue. It keeps working when Snowflake is suspended or the trial has ended.
Every /api route except login needs a bearer token.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response

from mpr_api.routes import ai, auth, health, jobs, meta, model, peers, providers
from mpr_common.settings import get_settings

log = logging.getLogger("mpr_api")


def create_app() -> FastAPI:
    app = FastAPI(
        title="Medicare Provider Risk API",
        description="Prioritization for investigators, not a fraud verdict.",
        version="0.7.0",
        # off in AWS (API_DOCS=false): the schema is no secret, but there is no reason to publish it
        docs_url="/api/docs" if get_settings().api_docs else None,
        openapi_url="/api/openapi.json" if get_settings().api_docs else None,
        redoc_url=None,
    )
    for router in (
        health.router,
        auth.router,
        meta.router,
        providers.router,
        peers.router,
        model.router,
        jobs.router,
        ai.router,
    ):
        app.include_router(router)

    @app.middleware("http")
    async def timing(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        started = time.perf_counter()
        response = await call_next(request)
        ms = (time.perf_counter() - started) * 1000
        response.headers["Server-Timing"] = f"app;dur={ms:.0f}"
        # Path and status only: no query strings (they can hold search terms) and no bodies.
        log.info("%s %s %s %.0fms", request.method, request.url.path, response.status_code, ms)
        return response

    return app


app = create_app()
