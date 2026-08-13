"""Application entrypoint."""

from __future__ import annotations

import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.db import init_db, session_scope
from app.logging_conf import configure_logging, get_logger

log = get_logger(__name__)

DESCRIPTION = """
**Foresight** turns a business decision into thousands of simulated futures.

The simulation engine is the only source of truth for every number this API
returns. The AI layer interprets natural language and explains results, but it
never invents a metric.

Typical flow:

1. `POST /api/demo/reset` - load the fictional demo business
2. `POST /api/ai/interpret` - turn "what if I open a warehouse in Gazipur?" into parameters
3. `POST /api/scenarios` - save the interpreted scenario
4. `POST /api/runs` - queue a Monte Carlo simulation
5. `GET /api/runs/{id}/status` - poll progress
6. `GET /api/runs/{id}/results` - read measured outcomes
7. `POST /api/ai/explain` - get an explanation grounded in those results
"""


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    init_db()

    from app.jobs.runner import recover_orphaned_runs, shutdown_executor
    from app.seed.demo import seed_demo

    recovered = recover_orphaned_runs()
    if recovered:
        log.warning("Marked %d interrupted run(s) as failed after restart", recovered)

    # Make the demo available on first boot so the product is usable instantly.
    try:
        with session_scope() as db:
            seed_demo(db, force=False)
    except Exception:  # pragma: no cover
        log.exception("Could not seed the demo business")

    log.info("Foresight API ready (LLM %s)", "enabled" if settings.llm_enabled else "disabled")
    yield
    shutdown_executor()


app = FastAPI(
    title="Foresight Simulation Platform",
    description=DESCRIPTION,
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs",
    openapi_url="/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Accept"],
)


@app.middleware("http")
async def limit_body_size(request: Request, call_next):
    """Reject oversized payloads before they are parsed."""
    if request.method in ("POST", "PATCH", "PUT"):
        declared = request.headers.get("content-length")
        limit = (
            settings.max_upload_bytes
            if "/import" in request.url.path
            else settings.max_body_bytes
        )
        if declared is not None:
            try:
                if int(declared) > limit:
                    return JSONResponse(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        content={"detail": f"Request body exceeds {limit} bytes."},
                    )
            except ValueError:
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content={"detail": "Invalid Content-Length header."},
                )
    return await call_next(request)


@app.middleware("http")
async def log_slow_requests(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    elapsed = time.perf_counter() - start
    if elapsed > 1.0:
        log.info("%s %s took %.2fs", request.method, request.url.path, elapsed)
    return response


@app.exception_handler(RequestValidationError)
async def validation_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={"detail": "Validation failed", "errors": exc.errors()[:20]},
    )


@app.exception_handler(ValueError)
async def value_error_handler(_request: Request, exc: ValueError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)[:500]})


@app.exception_handler(SQLAlchemyError)
async def db_error_handler(_request: Request, exc: SQLAlchemyError) -> JSONResponse:
    log.exception("Database error")
    return JSONResponse(status_code=500, content={"detail": "A database error occurred."})


@app.get("/api/health", tags=["system"])
def health() -> dict[str, Any]:
    """Liveness plus a truthful report of which optional features are active."""
    from app.jobs.runner import job_status

    return {
        "status": "ok",
        "version": app.version,
        "llm_configured": settings.llm_enabled,
        "llm_provider": settings.llm_provider if settings.llm_enabled else "none",
        "max_runs": settings.max_runs,
        "jobs": job_status(),
    }


from app.api import agents, ai, businesses, data, runs, decisions  # noqa: E402

app.include_router(businesses.router)
app.include_router(runs.router)
app.include_router(ai.router)
app.include_router(agents.router)
app.include_router(decisions.router)
app.include_router(data.router)
