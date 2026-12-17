"""Deterministic HL7 FHIR R4 Bundle exporter (zero LLM, zero HTTP, zero device_id)."""

from __future__ import annotations

import json
import math
import re
from datetime import UTC, datetime
from typing import Any

from .catalog import Catalog
from .db import DuckDBStore

_SAFE_ID_RE = re.compile(r"[^A-Za-z0-9.-]+")


def _fhir_id(prefix: str, raw: str) -> str:
    slug = _SAFE_ID_RE.sub("-", raw).strip("-") or "item"
    return f"{prefix}-{slug}"[:64]


def _iso_utc(ts: object) -> str:
    if isinstance(ts, datetime):
        dt = ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)
        return dt.isoformat()
    return str(ts)


def export_fhir_bundle(store: DuckDBStore, catalog: Catalog) -> dict[str, Any]:
    """Export canonical preferred observations and confirmed labs as an HL7 FHIR R4 Bundle."""
    cur = store.cursor()
    try:
        obs_rows = cur.execute(
            "SELECT obs_id, metric_id, ts, value, unit "
            "FROM obs_numeric_preferred "
            "ORDER BY ts, metric_id, obs_id"
        ).fetchall()
        lab_rows = cur.execute(
            "SELECT lo.lab_id, lo.metric_id, lo.panel, lo.report_id, lo.value, lo.unit, "
            "lo.ref_low, lo.ref_high, lo.ref_text, lo.flag_raw, lo.reported_at, lp.panel_name "
            "FROM lab_observation AS lo "
            "LEFT JOIN lab_panel AS lp ON lp.report_id = lo.report_id "
            "ORDER BY lo.reported_at, lo.metric_id, lo.lab_id"
        ).fetchall()
    finally:
        cur.close()

    resources: list[dict[str, Any]] = []

    for obs_id, metric_id, ts, value, unit in obs_rows:
        mid = str(metric_id)
        if mid not in catalog:
            continue
        metric = catalog.get(mid)
        loinc = (metric.loinc_code or "").strip()
        if not loinc or loinc.startswith("X-"):
            continue
        val_f = float(value)
        if not math.isfinite(val_f):
            continue
        unit_str = str(unit or metric.ucum_unit)
        display = metric.label_en or mid
        resources.append(
            {
                "resourceType": "Observation",
                "id": _fhir_id("obs", str(obs_id)),
                "status": "final",
                "code": {
                    "coding": [
                        {
                            "system": "http://loinc.org",
                            "code": loinc,
                            "display": display,
                        }
                    ],
                    "text": display,
                },
                "effectiveDateTime": _iso_utc(ts),
                "valueQuantity": {
                    "value": round(val_f, 6),
                    "unit": unit_str,
                    "system": "http://unitsofmeasure.org",
                    "code": unit_str,
                },
            }
        )

    reports_meta: dict[str, dict[str, Any]] = {}
    for (
        lab_id,
        metric_id,
        panel,
        report_id,
        value,
        unit,
        ref_low,
        ref_high,
        ref_text,
        flag_raw,
        reported_at,
        panel_name,
    ) in lab_rows:
        mid = str(metric_id)
        if mid not in catalog:
            continue
        metric = catalog.get(mid)
        loinc = (metric.loinc_code or "").strip()
        if not loinc or loinc.startswith("X-"):
            continue
        val_f = float(value)
        if not math.isfinite(val_f):
            continue
        unit_str = str(unit or metric.ucum_unit)
        display = metric.label_en or mid
        fhir_obs_id = _fhir_id("lab", str(lab_id))
        iso_rep = _iso_utc(reported_at)

        obs_resource: dict[str, Any] = {
            "resourceType": "Observation",
            "id": fhir_obs_id,
            "status": "final",
            "category": [
                {
                    "coding": [
                        {
                            "system": "http://terminology.hl7.org/CodeSystem/observation-category",
                            "code": "laboratory",
                            "display": "Laboratory",
                        }
                    ]
                }
            ],
            "code": {
                "coding": [
                    {
                        "system": "http://loinc.org",
                        "code": loinc,
                        "display": display,
                    }
                ],
                "text": display,
            },
            "effectiveDateTime": iso_rep,
            "valueQuantity": {
                "value": round(val_f, 6),
                "unit": unit_str,
                "system": "http://unitsofmeasure.org",
                "code": unit_str,
            },
        }
        ref_range: dict[str, Any] = {}
        if ref_low is not None and math.isfinite(float(ref_low)):
            ref_range["low"] = {
                "value": round(float(ref_low), 6),
                "unit": unit_str,
                "system": "http://unitsofmeasure.org",
                "code": unit_str,
            }
        if ref_high is not None and math.isfinite(float(ref_high)):
            ref_range["high"] = {
                "value": round(float(ref_high), 6),
                "unit": unit_str,
                "system": "http://unitsofmeasure.org",
                "code": unit_str,
            }
        if ref_text:
            ref_range["text"] = str(ref_text)
        if ref_range:
            obs_resource["referenceRange"] = [ref_range]
        if flag_raw:
            obs_resource["interpretation"] = [
                {
                    "coding": [
                        {
                            "system": "http://terminology.hl7.org/CodeSystem/v3-ObservationInterpretation",
                            "code": str(flag_raw),
                        }
                    ]
                }
            ]
        resources.append(obs_resource)

        rep_key = str(report_id or "labs")
        bucket = reports_meta.setdefault(
            rep_key,
            {
                "panel": str(panel_name or panel or "labs"),
                "effectiveDateTime": iso_rep,
                "refs": [],
            },
        )
        bucket["refs"].append({"reference": f"Observation/{fhir_obs_id}"})

    for rep_key, meta in sorted(reports_meta.items()):
        resources.append(
            {
                "resourceType": "DiagnosticReport",
                "id": _fhir_id("dr", rep_key),
                "status": "final",
                "code": {"text": meta["panel"]},
                "effectiveDateTime": meta["effectiveDateTime"],
                "result": meta["refs"],
            }
        )

    return {
        "resourceType": "Bundle",
        "type": "collection",
        "timestamp": datetime.now(UTC).isoformat(),
        "entry": [{"resource": res} for res in resources],
    }


def export_fhir_json(store: DuckDBStore, catalog: Catalog) -> bytes:
    """Serialize the deterministic FHIR R4 Bundle as formatted UTF-8 JSON bytes."""
    bundle = export_fhir_bundle(store, catalog)
    return json.dumps(bundle, ensure_ascii=False, indent=2).encode("utf-8")


__all__ = ["export_fhir_bundle", "export_fhir_json"]
