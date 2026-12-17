"""Export/import archives, statistical summary report, hash-chained audit log, and purge."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, File, HTTPException, Query, Request, Response, UploadFile

from vitalis.analytics import run_analysis
from vitalis.canonical import (
    MAX_ARCHIVE_UNCOMPRESSED_BYTES,
    PortabilityError,
    export_archive,
    export_fhir_json,
    import_archive,
)

from ..report import SummaryReportData, render_summary_html, render_summary_pdf
from ..schemas import PurgeRequest, PurgeResponse
from .health import state_of

router = APIRouter(tags=["admin"])

_CHUNK_SIZE = 1024 * 1024


@router.get("/export")
def export_data_archive(request: Request) -> Response:
    state = state_of(request)
    raw = export_archive(state.store)
    state.store.append_audit(
        "data_export", actor="user", entity="archive", detail={"bytes": len(raw)}
    )
    return Response(
        content=raw,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="vitalis-export.zip"'},
    )


@router.get("/export/fhir")
def export_fhir_r4_bundle(request: Request) -> Response:
    state = state_of(request)
    raw = export_fhir_json(state.store, state.catalog)
    state.store.append_audit(
        "fhir_export", actor="user", entity="fhir_bundle", detail={"bytes": len(raw)}
    )
    return Response(
        content=raw,
        media_type="application/fhir+json",
        headers={"Content-Disposition": 'attachment; filename="vitalis-fhir-r4.json"'},
    )


@router.post("/import", response_model=dict[str, object])
async def import_data_archive(request: Request, file: UploadFile = File(...)) -> dict[str, object]:
    state = state_of(request)
    chunks: list[bytes] = []
    total = 0
    while chunk := await file.read(_CHUNK_SIZE):
        total += len(chunk)
        if total > MAX_ARCHIVE_UNCOMPRESSED_BYTES:
            raise HTTPException(
                413, detail={"code": "file_too_large", "message": "archive exceeds size limit"}
            )
        chunks.append(chunk)
    try:
        res = import_archive(state.store, b"".join(chunks))
    except PortabilityError as exc:
        raise HTTPException(422, detail={"code": "invalid_archive", "message": str(exc)}) from exc
    state.store.append_audit(
        "data_import",
        actor="user",
        entity=str(file.filename or "archive.zip"),
        detail={"restored": res.get("restored", {})},
    )
    return res


@router.get("/report/summary")
def summary_report(
    request: Request,
    window_days: int = Query(90, ge=14, le=365),
    language: str = Query("en"),
    format: str = Query("pdf"),
) -> Response:
    state = state_of(request)
    res = run_analysis(
        state.store,
        state.catalog,
        subject_id=state.settings.subject_id,
        window_days=window_days,
        language=language,
    )
    labs_df = state.store.lab_series(as_of_day=res.packet.window.to)
    labs_rows = []
    if not labs_df.empty:
        for r in labs_df.tail(15).itertuples(index=False):
            labs_rows.append(
                {
                    "metric_id": str(r.metric_id),
                    "value": round(float(r.value), 3),
                    "unit": str(r.unit),
                    "ref_text": None
                    if not r.ref_text or str(r.ref_text) == "nan"
                    else str(r.ref_text),
                    "reported_at": str(r.reported_at)[:10],
                }
            )
    data = SummaryReportData(
        lang="es" if language == "es" else "en",
        window_start=res.packet.window.from_,
        window_end=res.packet.window.to,
        generated_at=datetime.now(UTC),
        trends=[
            {
                "metric_id": mid,
                "verdict": tr.verdict,
                "slope_per_30d": round(float(tr.slope_per_30d), 3)
                if tr.slope_per_30d is not None
                else "n/a",
                "coverage": tr.coverage,
            }
            for mid, tr in res.trends
        ],
        change_points=[
            {
                "metric_id": mid,
                "cp_date": cp.date.date().isoformat() if cp.date is not None else "",
                "pre_mean": round(float(cp.pre_mean), 3),
                "post_mean": round(float(cp.post_mean), 3),
                "delta": round(float(cp.delta), 3),
                "shape": cp.shape,
            }
            for mid, cp in res.change_points
        ],
        correlations=[
            {
                "a_metric": c.a_metric,
                "b_metric": c.b_metric,
                "rho": round(float(c.rho), 3),
                "lag_days": c.lag_days,
                "q_value": round(float(c.q_value), 4) if c.q_value is not None else "n/a",
                "stability": c.stability,
            }
            for c in res.correlations
        ],
        labs=labs_rows,
        metric_count=len(state.catalog),
    )
    if format.lower() == "html":
        return Response(content=render_summary_html(data), media_type="text/html; charset=utf-8")
    pdf_bytes = render_summary_pdf(data)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="vitalis-statistical-summary.pdf"'},
    )


@router.get("/audit/events", response_model=list[dict[str, object]])
def list_audit_events(
    request: Request,
    event_type: str | None = Query(None),
    limit: int = Query(200, ge=1, le=500),
) -> list[dict[str, object]]:
    return state_of(request).store.audit_events(event_type=event_type, limit=limit)


@router.get("/audit/verify", response_model=dict[str, object])
def verify_audit(request: Request) -> dict[str, object]:
    res = state_of(request).store.verify_audit_chain()
    return {
        "ok": res.ok,
        "checked": res.checked,
        "broken_seq": res.broken_seq,
        "reason": res.reason,
    }


@router.post("/data/purge", response_model=PurgeResponse)
def purge_all_data(request: Request, body: PurgeRequest) -> PurgeResponse:
    state = state_of(request)
    deleted = state.store.purge_all()
    state.store.append_audit("data_purged", actor="user", entity="all", detail=deleted)
    return PurgeResponse(status="ok", deleted=deleted)
