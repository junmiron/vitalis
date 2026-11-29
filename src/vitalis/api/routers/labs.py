"""Offline Lab PDF upload, mandatory review queue, and timeline endpoints."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime

from fastapi import APIRouter, File, HTTPException, Request, UploadFile

from vitalis.analytics import run_analysis
from vitalis.canonical import Catalog, LabObservation
from vitalis.importers import LabPdfError, extract_lab_report

from ..schemas import LabResolveRequest, LabResolveResponse, LabUploadResponse
from .health import state_of

router = APIRouter(prefix="/labs", tags=["labs"])

_MAX_LAB_PDF_BYTES = 25 * 1024 * 1024  # 25 MiB
_CHUNK_SIZE = 512 * 1024


async def _read_bounded(upload: UploadFile, limit: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while chunk := await upload.read(_CHUNK_SIZE):
        total += len(chunk)
        if total > limit:
            raise HTTPException(
                413, detail={"code": "file_too_large", "message": "lab PDF exceeds 25 MiB limit"}
            )
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/upload", response_model=LabUploadResponse)
async def upload_lab_pdf(request: Request, file: UploadFile = File(...)) -> LabUploadResponse:
    state = state_of(request)
    raw = await _read_bounded(file, _MAX_LAB_PDF_BYTES)
    try:
        extraction = extract_lab_report(raw, state.catalog)
    except LabPdfError as exc:
        raise HTTPException(422, detail={"code": "invalid_pdf", "message": str(exc)}) from exc

    rows = [
        {
            "page": c.page,
            "panel": c.panel,
            "marker_raw": c.marker_raw,
            "value_raw": c.value_raw,
            "unit_raw": c.unit_raw,
            "source_line": c.source_line,
            "metric_id": c.metric_id,
            "value": c.value,
            "value_canonical": c.value_canonical,
            "unit": c.unit,
            "ref_low": c.ref_low,
            "ref_high": c.ref_high,
            "ref_text": c.ref_text,
            "flag_raw": c.flag_raw,
            "extract_confidence": c.extract_confidence,
            "mapping_confidence": c.mapping_confidence,
            "reasons": c.reasons,
            "reported_at": extraction.reported_at.isoformat() if extraction.reported_at else None,
        }
        for c in extraction.candidates
    ]
    if rows:
        state.store.add_lab_extractions(extraction.report_id, rows)
    state.store.append_audit(
        "lab_upload",
        actor="user",
        entity=extraction.report_id,
        detail={"page_count": extraction.page_count, "queued": len(rows)},
    )
    return LabUploadResponse(
        report_id=extraction.report_id,
        page_count=extraction.page_count,
        reported_at=extraction.reported_at,
        queued=len(rows),
        warnings=list(extraction.warnings),
    )


@router.get("/review", response_model=list[dict[str, object]])
def list_lab_review(request: Request, status: str = "pending") -> list[dict[str, object]]:
    return state_of(request).store.list_lab_extractions(status=status)


def _normalize_reported_at(value: object) -> tuple[datetime | None, str | None]:
    """Normalize a stored or patched timestamp once, in Python only."""
    if value is None:
        return None, "no reported date"
    if isinstance(value, datetime):
        return (
            value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC),
            None,
        )
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=UTC), None
    if not isinstance(value, str) or not value.strip():
        return None, "no reported date"
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None, "invalid reported date"
    return (
        parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC),
        None,
    )


def _build_confirmed_observation(
    row: dict[str, object], patch: LabResolveRequest, catalog: Catalog
) -> tuple[LabObservation | None, str | None]:
    metric_id = patch.metric_id or row.get("metric_id")
    if not isinstance(metric_id, str) or metric_id not in catalog:
        return None, "no catalogue metric"
    metric = catalog.get(metric_id)
    canonical = row.get("value_canonical")
    if patch.value is not None:
        if not math.isfinite(float(patch.value)):
            return None, "non-finite value"
        value = float(patch.value)
    elif isinstance(canonical, (int, float)) and math.isfinite(float(canonical)):
        value = float(canonical)
    else:
        # Refuse confirmation when unit conversion failed unless the user enters a canonical patch value
        return None, "unit conversion failed; supply canonical value in review"

    reported_at, problem = _normalize_reported_at(patch.reported_at or row.get("reported_at"))
    if problem is not None:
        return None, problem

    return (
        LabObservation(
            metric_id=metric_id,
            panel=str(row.get("panel") or "labs"),
            report_id=str(row.get("report_id") or ""),
            value=value,
            unit=metric.ucum_unit,
            ref_low=None if row.get("ref_low") is None else float(row["ref_low"]),  # type: ignore[arg-type]
            ref_high=None if row.get("ref_high") is None else float(row["ref_high"]),  # type: ignore[arg-type]
            ref_text=str(row["ref_text"]) if row.get("ref_text") else None,
            flag_raw=str(row["flag_raw"]) if row.get("flag_raw") else None,
            mapping_confidence=None
            if row.get("mapping_confidence") is None
            else float(row["mapping_confidence"]),  # type: ignore[arg-type]
            extract_confidence=float(row.get("extract_confidence") or 0.0),
            reported_at=reported_at,
        ),
        None,
    )


@router.post("/review/confirm", response_model=LabResolveResponse)
def confirm_lab_items(request: Request, payload: LabResolveRequest) -> LabResolveResponse:
    state = state_of(request)
    if len(payload.ids) != 1 and (
        payload.metric_id is not None or payload.value is not None or payload.reported_at
    ):
        raise HTTPException(
            400,
            detail={
                "code": "patch_requires_one_row",
                "message": "corrections apply to a single row; confirm the rest without them",
            },
        )
    pending = state.store.list_lab_extractions(status="pending", ids=payload.ids)
    observations: list[LabObservation] = []
    confirmed_ids: list[int] = []
    for row in pending:
        obs, problem = _build_confirmed_observation(row, payload, state.catalog)
        if obs is None:
            if len(pending) == 1:
                raise HTTPException(422, detail={"code": "cannot_confirm", "message": str(problem)})
            continue
        observations.append(obs)
        confirmed_ids.append(int(row["id"]))

    if observations:
        state.store.insert_lab_observations(observations)
        state.store.resolve_lab_extractions(confirmed_ids, "confirmed")
        state.store.append_audit(
            "lab_confirm",
            actor="user",
            entity=observations[0].report_id,
            detail={"confirmed": len(confirmed_ids)},
        )
        run_analysis(
            state.store,
            state.catalog,
            subject_id=state.settings.subject_id,
            persist=True,
            use_cache=False,
        )

    return LabResolveResponse(
        confirmed=len(confirmed_ids), skipped=len(payload.ids) - len(confirmed_ids)
    )


@router.post("/review/reject", response_model=LabResolveResponse)
def reject_lab_items(request: Request, payload: LabResolveRequest) -> LabResolveResponse:
    state = state_of(request)
    pending = state.store.list_lab_extractions(status="pending", ids=payload.ids)
    ids = [int(r["id"]) for r in pending]
    if ids:
        state.store.resolve_lab_extractions(ids, "rejected")
        state.store.append_audit(
            "lab_reject", actor="user", entity="review", detail={"rejected": len(ids)}
        )
    return LabResolveResponse(rejected=len(ids), skipped=len(payload.ids) - len(ids))


@router.get("/timeline", response_model=list[dict[str, object]])
def lab_timeline(request: Request, metric_id: str | None = None) -> list[dict[str, object]]:
    state = state_of(request)
    df = state.store.lab_series(metric_ids=[metric_id] if metric_id else None)
    if df.empty:
        return []
    out: list[dict[str, object]] = []
    for r in df.itertuples(index=False):
        mid = str(r.metric_id)
        metric = state.catalog.get(mid) if mid in state.catalog else None
        out.append(
            {
                "lab_id": str(r.lab_id),
                "metric_id": mid,
                "label_en": metric.label_en if metric else mid,
                "label_es": metric.label_es if metric else mid,
                "panel": str(r.panel),
                "report_id": str(r.report_id),
                "value": round(float(r.value), 4),
                "unit": str(r.unit),
                "ref_low": None
                if r.ref_low is None or str(r.ref_low) == "nan"
                else float(r.ref_low),
                "ref_high": None
                if r.ref_high is None or str(r.ref_high) == "nan"
                else float(r.ref_high),
                "ref_text": None if not r.ref_text or str(r.ref_text) == "nan" else str(r.ref_text),
                "reported_at": r.reported_at.isoformat(),
            }
        )
    return out
