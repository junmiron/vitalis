"""Digital Twin v2 endpoints: solve, timeline, canonical Base GLB, and Int16 delta buffers."""

from __future__ import annotations

import re
from datetime import date
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse

from vitalis.twin import TwinEngineService

from ..schemas import TwinSolveRequest, TwinTimelineResponse
from .health import state_of

router = APIRouter(prefix="/twins", tags=["twins"])

_DELTA_KEY_RE = re.compile(r"^[a-f0-9_-]{8,96}$")


def _twin_service_of(request: Request) -> TwinEngineService:
    state = state_of(request)
    if state.twin_service is None:
        raise HTTPException(
            503,
            detail={
                "code": "twin_service_unavailable",
                "message": "Digital Twin v2 service is not initialized",
            },
        )
    return state.twin_service


@router.post("/solve", response_model=TwinTimelineResponse)
def solve_twins(
    request: Request, response: Response, body: TwinSolveRequest
) -> TwinTimelineResponse:
    service = _twin_service_of(request)
    try:
        payload = service.solve_timeline(
            presentation=body.presentation,
            sex=body.sex,
            window_days=body.window_days,
            max_points=body.max_points,
            date_from=body.date_from,
            date_to=body.date_to,
            engine=body.engine,
            use_filtered=body.use_filtered,
            height_cm=body.height_cm,
            age_years=body.age_years,
            waist_cm=body.waist_cm,
            hip_cm=body.hip_cm,
            chest_cm=body.chest_cm,
            calibration_date=body.calibration_date,
        )
    except (RuntimeError, FileNotFoundError) as exc:
        raise HTTPException(
            503, detail={"code": "twin_engine_unavailable", "message": str(exc)}
        ) from exc
    response.headers["ETag"] = f'"{payload["etag"]}"'
    return TwinTimelineResponse(**payload)


@router.get("/timeline", response_model=TwinTimelineResponse)
def get_twin_timeline(
    request: Request,
    response: Response,
    presentation: Literal["masculine", "feminine"] = Query("masculine"),
    sex: Literal["masculine", "feminine"] | None = Query(None),
    window_days: int = Query(3650, ge=14, le=3650),
    max_points: int = Query(200, ge=2, le=2000),
    as_of: date | None = Query(None),
    engine: Literal["auto", "anny", "studio_morph"] = Query("auto"),
    use_filtered: bool = Query(True),
    height_cm: float | None = Query(None, ge=80, le=250),
    age_years: float | None = Query(None, ge=1, le=120),
    waist_cm: float | None = Query(None, ge=40, le=220),
    hip_cm: float | None = Query(None, ge=40, le=220),
    chest_cm: float | None = Query(None, ge=40, le=220),
    calibration_date: date | None = Query(None),
) -> TwinTimelineResponse:
    service = _twin_service_of(request)
    try:
        payload = service.solve_timeline(
            presentation=presentation,
            sex=sex,
            window_days=window_days,
            max_points=max_points,
            as_of=as_of,
            engine=engine,
            use_filtered=use_filtered,
            height_cm=height_cm,
            age_years=age_years,
            waist_cm=waist_cm,
            hip_cm=hip_cm,
            chest_cm=chest_cm,
            calibration_date=calibration_date,
        )
    except (RuntimeError, FileNotFoundError) as exc:
        raise HTTPException(
            503, detail={"code": "twin_engine_unavailable", "message": str(exc)}
        ) from exc
    response.headers["ETag"] = f'"{payload["etag"]}"'
    return TwinTimelineResponse(**payload)


@router.get("/base-mesh", response_class=FileResponse)
def get_twin_base_mesh(
    request: Request,
    presentation: Literal["masculine", "feminine"] = Query("masculine"),
    engine: Literal["auto", "anny", "studio_morph"] = Query("auto"),
) -> FileResponse:
    service = _twin_service_of(request)
    try:
        manifest = service.ensure_base_mesh(presentation, engine=engine)
    except (RuntimeError, FileNotFoundError) as exc:
        raise HTTPException(
            503, detail={"code": "twin_engine_unavailable", "message": str(exc)}
        ) from exc
    return FileResponse(
        manifest.glb_path,
        media_type="model/gltf-binary",
        headers={
            "Cache-Control": "public, max-age=3600",
            "ETag": f'"{manifest.model_version}-{presentation}"',
        },
    )


@router.get("/deltas/{delta_key}")
def get_twin_delta(request: Request, delta_key: str) -> Response:
    if not _DELTA_KEY_RE.fullmatch(delta_key):
        raise HTTPException(
            422, detail={"code": "invalid_delta_key", "message": "invalid delta key format"}
        )
    service = _twin_service_of(request)
    raw = service.read_delta_bytes(delta_key)
    if raw is None:
        raise HTTPException(
            404, detail={"code": "delta_not_found", "message": f"delta {delta_key!r} not found"}
        )
    return Response(
        content=raw,
        media_type="application/octet-stream",
        headers={"Cache-Control": "public, max-age=86400", "ETag": f'"{delta_key}"'},
    )
