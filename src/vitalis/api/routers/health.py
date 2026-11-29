"""Healthcheck & runtime status endpoint."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Request, Response

from ..schemas import API_VERSION, HealthResponse
from ..security import CSRF_COOKIE_NAME
from ..state import AppState

router = APIRouter(tags=["health"])


def state_of(request: Request) -> AppState:
    return request.app.state.vitalis


@router.get("/healthz", response_model=HealthResponse)
async def healthz(request: Request, response: Response) -> HealthResponse:
    state = state_of(request)
    llm_ok, models = await state.probe_llm()
    counts = state.store.source_counts()
    labs = state.store.lab_series()
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=state.csrf_token,
        httponly=False,
        samesite="strict",
        path="/",
    )
    return HealthResponse(
        status="ok",
        api_version=API_VERSION,
        time_utc=datetime.now(UTC),
        records_total=sum(counts.values()),
        labs_total=int(labs.shape[0]),
        metrics_catalog=len(state.catalog),
        llm_reachable=llm_ok,
        llm_models=models,
        research_preview_enabled=state.research_preview_enabled,
        csrf_token=state.csrf_token,
    )
