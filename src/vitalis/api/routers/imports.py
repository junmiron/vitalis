"""Offline file-export import endpoints (zero cloud/OAuth connectors)."""

from __future__ import annotations

import hashlib
import json
import math
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Body, File, HTTPException, Request, UploadFile

from vitalis.analytics import build_synthetic_export_pack, run_analysis
from vitalis.canonical import LabObservation, Observation, UnitError, to_canonical_value
from vitalis.importers import (
    IMPORTER_REGISTRY,
    ExportParseError,
    FhirBundleFileError,
    GarminExportError,
    GoogleExportError,
    IngestionSecurityError,
    RenphoCsvError,
    extract_lab_report,
)

from ..schemas import (
    ConnectorInfo,
    DemoLoadRequest,
    ImportResponse,
    ManualEntryRequest,
    ManualEntryResponse,
)
from ..state import AppState
from .health import state_of

router = APIRouter(prefix="/imports", tags=["imports"])

_CHUNK_SIZE = 1024 * 1024


async def _spool_upload(upload: UploadFile, dest: Path, max_bytes: int) -> None:
    total = 0
    with dest.open("wb") as fh:
        while chunk := await upload.read(_CHUNK_SIZE):
            total += len(chunk)
            if total > max_bytes:
                raise HTTPException(
                    413,
                    detail={
                        "code": "file_too_large",
                        "message": f"upload exceeds {max_bytes // (1024 * 1024)} MiB limit",
                    },
                )
            fh.write(chunk)


@router.get("/connectors", response_model=list[ConnectorInfo])
def list_connectors() -> list[ConnectorInfo]:
    return [
        ConnectorInfo(
            source_id=imp.source_id,
            accepted_extensions=list(imp.accepted_extensions),
            max_file_mb=max(1, imp.max_file_bytes // (1024 * 1024)),
        )
        for imp in IMPORTER_REGISTRY.values()
    ]


@router.post("/demo", response_model=dict[str, object])
def load_synthetic_demo(
    request: Request, body: DemoLoadRequest | None = Body(default=None)
) -> dict[str, object]:
    """Generate a fresh zero-PHI pack and load it through the real offline importers."""
    state = state_of(request)
    body = body or DemoLoadRequest()
    if body.reset and body.confirm != "DELETE ALL DATA":
        raise HTTPException(
            422,
            detail={
                "code": "demo_reset_invalid",
                "message": "reset requires confirmation: DELETE ALL DATA",
            },
        )

    explicit_key = request.headers.get("Idempotency-Key")
    key = explicit_key or "default"
    request_hash = hashlib.sha256(
        json.dumps({"key": key, **body.model_dump()}, sort_keys=True).encode()
    ).hexdigest()
    operation_id = uuid.uuid4().hex
    if body.reset:
        if explicit_key:
            prior = state.store.get_demo_idempotency(explicit_key)
            if prior is not None:
                if prior["request_hash"] != request_hash:
                    raise HTTPException(
                        422,
                        detail={
                            "code": "idempotency_key_reused",
                            "message": "key used for another request",
                        },
                    )
                return json.loads(prior["response_json"])
        if not state.operation_lock.acquire(blocking=False):
            raise HTTPException(
                409,
                detail={
                    "code": "demo_operation_in_progress",
                    "message": "another demo operation is running",
                },
            )
    else:
        state.operation_lock.acquire()

    try:
        result = _load_demo_pack(state, body.reset)
        if body.reset and explicit_key:
            state.store.save_demo_idempotency(explicit_key, request_hash, result, operation_id)
        return result
    finally:
        state.operation_lock.release()


def _load_demo_pack(state: AppState, reset: bool) -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="vitalis-demo-") as tmp_dir:
        files = build_synthetic_export_pack(Path(tmp_dir), catalog=state.catalog)
        if reset:
            state.store.purge_all()
        apple = IMPORTER_REGISTRY["apple_export"].import_file(
            files["apple_export"], state.store, state.catalog
        )
        google = IMPORTER_REGISTRY["google_export"].import_file(
            files["google_export"], state.store, state.catalog
        )
        renpho = IMPORTER_REGISTRY["renpho_csv"].import_file(
            files["renpho_csv"], state.store, state.catalog
        )

        lab_rows_written = 0
        lab_pdf_path = files.get("lab_pdf")
        if lab_pdf_path and lab_pdf_path.is_file():
            extraction = extract_lab_report(lab_pdf_path.read_bytes(), state.catalog)
            confirmed = [
                LabObservation(
                    metric_id=c.metric_id,
                    panel=c.panel,
                    report_id=extraction.report_id,
                    value=float(c.value_canonical),
                    unit=str(c.unit),
                    ref_low=c.ref_low,
                    ref_high=c.ref_high,
                    ref_text=c.ref_text,
                    reported_at=extraction.reported_at,
                )
                for c in extraction.candidates
                if c.metric_id and c.value_canonical is not None and c.unit
            ]
            lab_rows_written = state.store.insert_lab_observations(confirmed)

    analysis = run_analysis(
        state.store,
        state.catalog,
        subject_id=state.settings.subject_id,
        language=state.settings.language,
        persist=True,
        use_cache=False,
    )
    state.store.append_audit(
        "demo_loaded", actor="user", entity="synthetic-exports", detail=analysis.summary()
    )
    return {
        "status": "ok",
        "apple_daily_rows": apple.daily_rows_written,
        "google_daily_rows": google.daily_rows_written,
        "renpho_daily_rows": renpho.daily_rows_written,
        "lab_rows": lab_rows_written,
        "analysis": analysis.summary(),
    }


@router.post("/manual", response_model=ManualEntryResponse)
def import_manual_entry(request: Request, body: ManualEntryRequest) -> ManualEntryResponse:
    state = state_of(request)
    if body.metric_id not in state.catalog:
        raise HTTPException(
            422,
            detail={"code": "unknown_metric", "message": f"unknown metric_id {body.metric_id!r}"},
        )
    if not math.isfinite(body.value):
        raise HTTPException(
            422, detail={"code": "invalid_value", "message": "value must be finite"}
        )

    metric = state.catalog.get(body.metric_id)
    raw_unit = body.unit or metric.ucum_unit
    try:
        canon_val, _ = to_canonical_value(
            body.metric_id, float(body.value), raw_unit, metric.ucum_unit
        )
    except UnitError as exc:
        raise HTTPException(422, detail={"code": "unit_error", "message": str(exc)}) from exc

    try:
        tz = ZoneInfo(state.settings.timezone)
    except ZoneInfoNotFoundError:
        tz = UTC
    aware = (
        body.observed_at
        if body.observed_at.tzinfo is not None
        else body.observed_at.replace(tzinfo=tz)
    )
    local_day = aware.astimezone(tz).date()
    day_ts = datetime(local_day.year, local_day.month, local_day.day, tzinfo=UTC)

    state.store.insert_observations(
        [
            Observation(
                metric_id=body.metric_id,
                ts=day_ts,
                value=canon_val,
                unit=metric.ucum_unit,
                granularity="day",
                source_system="manual",
            )
        ]
    )
    # Audit metadata only — never log raw measurements into audit_log
    state.store.append_audit(
        "manual_entry", actor="user", entity=body.metric_id, detail={"day": local_day.isoformat()}
    )
    run_analysis(
        state.store,
        state.catalog,
        subject_id=state.settings.subject_id,
        persist=True,
        use_cache=False,
    )
    return ManualEntryResponse(
        metric_id=body.metric_id,
        value=round(canon_val, 4),
        unit=metric.ucum_unit,
        day=local_day,
    )


@router.get("/history", response_model=list[dict[str, object]])
def import_history(request: Request) -> list[dict[str, object]]:
    return state_of(request).store.list_import_runs(limit=100)


@router.get("/quarantine", response_model=list[dict[str, object]])
def quarantine_items(request: Request) -> list[dict[str, object]]:
    return state_of(request).store.list_quarantine(limit=250)


@router.post("/{source_id}", response_model=ImportResponse)
async def import_file_endpoint(
    request: Request,
    source_id: str,
    file: UploadFile = File(...),
) -> ImportResponse:
    importer = IMPORTER_REGISTRY.get(source_id)
    if importer is None:
        raise HTTPException(
            404,
            detail={
                "code": "unknown_connector",
                "message": f"unknown offline importer {source_id!r}",
            },
        )

    filename = Path(file.filename or f"upload{importer.accepted_extensions[0]}").name
    suffix = Path(filename).suffix.lower()
    if suffix not in importer.accepted_extensions:
        raise HTTPException(
            422,
            detail={
                "code": "unsupported_extension",
                "message": f"expected one of {importer.accepted_extensions}, got {suffix!r}",
            },
        )

    state = state_of(request)
    with tempfile.TemporaryDirectory() as tmpdir:
        dest = Path(tmpdir) / filename
        await _spool_upload(file, dest, importer.max_file_bytes)
        try:
            report = importer.import_file(dest, state.store, state.catalog)
        except (
            IngestionSecurityError,
            ExportParseError,
            GarminExportError,
            GoogleExportError,
            RenphoCsvError,
            FhirBundleFileError,
            ValueError,
        ) as exc:
            raise HTTPException(422, detail={"code": "import_failed", "message": str(exc)}) from exc

    if not report.skipped_duplicate_file and report.daily_rows_written > 0:
        run_analysis(
            state.store,
            state.catalog,
            subject_id=state.settings.subject_id,
            persist=True,
            use_cache=False,
        )

    summary = report.summary()
    return ImportResponse(**summary)
