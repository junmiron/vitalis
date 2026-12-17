"""Vitalis v2 FastAPI application entrypoint (offline, loopback-first)."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import Settings, get_settings
from .routers import router as v1_router
from .schemas import API_VERSION
from .security import CSRF_COOKIE_NAME, verify_host_header
from .state import build_state

log = logging.getLogger(__name__)

DESCRIPTION = """
Educational & portfolio offline personal health data explorer.
100% offline file-export ingestion, single-file DuckDB analytics, and optional loopback local LLM.
"""


def _guard_loopback(settings: Settings) -> None:
    if settings.host not in {"127.0.0.1", "localhost", "::1"} and not settings.api_token:
        raise RuntimeError(
            f"refusing to bind {settings.host}:{settings.port} without VITALIS_API_TOKEN; "
            "use loopback 127.0.0.1 or set VITALIS_API_TOKEN."
        )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings
    state = build_state(settings)
    app.state.vitalis = state

    llm_ok, models = await state.probe_llm()
    if llm_ok:
        log.info("local LLM reachable at %s (%s model(s))", settings.lms_base_url, len(models))
    else:
        log.info(
            "local LLM not running at %s; core analytics and deterministic summaries remain active",
            settings.lms_base_url,
        )
    try:
        yield
    finally:
        await state.aclose()


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    _guard_loopback(settings)

    app = FastAPI(
        title="Vitalis Data Explorer",
        version=API_VERSION,
        description=DESCRIPTION,
        lifespan=lifespan,
        docs_url="/docs",
        openapi_url="/openapi.json",
    )
    app.state.settings = settings

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.cors_origins),
            allow_credentials=True,
            allow_methods=["GET", "POST", "PUT", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "X-Vitalis-CSRF", "Idempotency-Key"],
        )

    @app.exception_handler(ValueError)
    async def _value_error(request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse(
            status_code=422, content={"detail": {"code": "invalid_request", "message": str(exc)}}
        )

    app.include_router(v1_router)

    web_dist = settings.web_dist_dir
    if web_dist.is_dir():
        assets = web_dist / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")
        index_html = web_dist / "index.html"
        dist_root = web_dist.resolve()

        @app.get("/", include_in_schema=False)
        async def root(request: Request) -> FileResponse:
            verify_host_header(request)
            resp = FileResponse(index_html)
            resp.set_cookie(
                key=CSRF_COOKIE_NAME,
                value=request.app.state.vitalis.csrf_token,
                httponly=False,
                samesite="strict",
                path="/",
            )
            return resp

        @app.get("/{full_path:path}", include_in_schema=False, response_model=None)
        async def spa(request: Request, full_path: str) -> FileResponse | JSONResponse:
            verify_host_header(request)
            if full_path == "v1" or full_path.startswith("v1/"):
                return JSONResponse(
                    status_code=404,
                    content={
                        "detail": {"code": "not_found", "message": f"unknown API path /{full_path}"}
                    },
                )
            candidate = (web_dist / full_path).resolve()
            if full_path and candidate.is_file() and candidate.is_relative_to(dist_root):
                return FileResponse(candidate)
            resp = FileResponse(index_html)
            resp.set_cookie(
                key=CSRF_COOKIE_NAME,
                value=request.app.state.vitalis.csrf_token,
                httponly=False,
                samesite="strict",
                path="/",
            )
            return resp
    else:

        @app.get("/", include_in_schema=False)
        async def root(request: Request) -> JSONResponse:
            verify_host_header(request)
            resp = JSONResponse(
                {
                    "name": "vitalis-explorer",
                    "version": API_VERSION,
                    "docs": "/docs",
                    "health": "/v1/healthz",
                }
            )
            resp.set_cookie(
                key=CSRF_COOKIE_NAME,
                value=request.app.state.vitalis.csrf_token,
                httponly=False,
                samesite="strict",
                path="/",
            )
            return resp

    return app


app = create_app()


def main() -> None:
    settings = get_settings()
    logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))
    uvicorn.run(
        "vitalis.api.main:app",
        host=settings.host,
        port=settings.port,
        reload=False,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
