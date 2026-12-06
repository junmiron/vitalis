"""Offline local FHIR R4/R5 Bundle JSON / NDJSON file importer (zero server or OAuth calls)."""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vitalis.canonical import (
    Catalog,
    DuckDBStore,
    LabObservation,
    Observation,
    UnitError,
    to_canonical_value,
)

from .aggregation import Sample, agg_rule, group_daily
from .guards import sha256_file
from .protocol import ImportReport, QuarantineEntry, payload_hash

SOURCE_SYSTEM = "fhir_bundle"
MAX_FHIR_BYTES = 200 * 1024 * 1024  # 200 MiB
_SKIPPED_STATUSES = frozenset({"entered-in-error", "cancelled", "preliminary"})


class FhirBundleFileError(ValueError):
    """Raised when a local FHIR Bundle JSON/NDJSON file cannot be parsed."""


def _iter_resources(text: str, suffix: str) -> list[dict[str, Any]]:
    if suffix == ".ndjson":
        out: list[dict[str, Any]] = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if isinstance(obj, dict):
                out.append(obj)
        return out
    payload = json.loads(text)
    if isinstance(payload, dict) and payload.get("resourceType") == "Bundle":
        entries = payload.get("entry") or []
        return [
            e["resource"]
            for e in entries
            if isinstance(e, dict) and isinstance(e.get("resource"), dict)
        ]
    if isinstance(payload, list):
        return [r for r in payload if isinstance(r, dict)]
    if isinstance(payload, dict):
        return [payload]
    return []


def _index_diagnostic_reports(resources: list[dict[str, Any]]) -> dict[str, tuple[str, str]]:
    """Map Observation references (`Observation/<id>` or `<id>`) -> `(report_id, panel_name)`."""
    obs_to_panel: dict[str, tuple[str, str]] = {}
    for idx, res in enumerate(resources):
        if res.get("resourceType") != "DiagnosticReport":
            continue
        rid = str(res.get("id") or f"diag-{idx + 1}")
        code_obj = res.get("code") or {}
        codings = code_obj.get("coding") or []
        panel = (
            str(
                code_obj.get("text")
                or (codings[0].get("display") if codings and isinstance(codings[0], dict) else None)
                or "labs"
            ).strip()
            or "labs"
        )
        for ref in res.get("result") or []:
            if not isinstance(ref, dict):
                continue
            ref_str = str(ref.get("reference") or "").strip()
            if not ref_str:
                continue
            obs_to_panel[ref_str] = (rid, panel)
            if "/" in ref_str:
                obs_to_panel[ref_str.split("/")[-1]] = (rid, panel)
    return obs_to_panel


def _parse_obs_dt(res: dict[str, Any]) -> datetime | None:
    ts_raw = res.get("effectiveDateTime") or (res.get("effectivePeriod") or {}).get("start")
    if not ts_raw:
        return None
    try:
        dt = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt
    except ValueError:
        return None


def _parse_ref_bounds(
    res: dict[str, Any], metric_id: str, unit_src: str, canon_unit: str
) -> tuple[float | None, float | None, str | None]:
    ranges = res.get("referenceRange") or []
    if not ranges or not isinstance(ranges[0], dict):
        return None, None, None
    rr = ranges[0]
    ref_text = rr.get("text")
    ref_low: float | None = None
    ref_high: float | None = None
    for key, slot in (("low", "low"), ("high", "high")):
        bound_obj = rr.get(key)
        if not isinstance(bound_obj, dict) or bound_obj.get("value") is None:
            continue
        try:
            raw_b = float(bound_obj["value"])
        except (TypeError, ValueError):
            continue
        b_unit = str(bound_obj.get("unit") or bound_obj.get("code") or unit_src)
        try:
            c_val, _ = to_canonical_value(metric_id, raw_b, b_unit, canon_unit)
            if slot == "low":
                ref_low = c_val
            else:
                ref_high = c_val
        except UnitError:
            continue
    return ref_low, ref_high, str(ref_text) if ref_text else None


class FhirBundleFileImporter:
    source_id = SOURCE_SYSTEM
    accepted_extensions = (".json", ".ndjson")
    max_file_bytes = MAX_FHIR_BYTES

    def import_file(self, path: str | Path, store: DuckDBStore, catalog: Catalog) -> ImportReport:
        p = Path(path)
        sha = sha256_file(p, max_bytes=self.max_file_bytes)
        report = ImportReport(source_id=self.source_id, input_name=p.name, input_sha256=sha)

        prior = store.has_successful_import(self.source_id, sha)
        if prior is not None:
            report.skipped_duplicate_file = True
            report.skipped_existing = prior["daily_rows_written"]
            report.finished_at = datetime.now(UTC)
            return report

        try:
            resources = _iter_resources(p.read_text(encoding="utf-8-sig"), p.suffix.lower())
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise FhirBundleFileError(f"malformed FHIR file: {exc}") from exc

        loinc_map = catalog.loinc_index()
        diag_index = _index_diagnostic_reports(resources)
        samples_by_metric: dict[str, list[Sample]] = {}
        lab_observations: list[LabObservation] = []
        quarantine: dict[tuple[str, str], QuarantineEntry] = {}

        def flag(reason: str, code: str, res: dict[str, Any]) -> None:
            key = (reason, code or "unknown")
            entry = quarantine.get(key)
            if entry is None:
                quarantine[key] = QuarantineEntry(
                    reason=reason,
                    source_code=key[1],
                    count=1,
                    example_payload_hash=payload_hash(res),
                )
            else:
                entry.count += 1

        default_report_id = f"fhir-{sha[:12]}"

        for res in resources:
            if res.get("resourceType") != "Observation":
                continue
            status = str(res.get("status") or "").strip().lower()
            if status in _SKIPPED_STATUSES:
                continue
            report.records_total += 1

            obs_id = str(res.get("id") or "").strip()
            diag_report_id, diag_panel = diag_index.get(
                f"Observation/{obs_id}",
                diag_index.get(obs_id, (default_report_id, "labs")),
            )

            dt = _parse_obs_dt(res)
            components = res.get("component")
            sub_items: list[dict[str, Any]] = (
                [c for c in components if isinstance(c, dict)]
                if isinstance(components, list) and components and res.get("valueQuantity") is None
                else [res]
            )

            for item in sub_items:
                codings = (item.get("code") or {}).get("coding") or []
                loinc = next(
                    (
                        str(c.get("code"))
                        for c in codings
                        if isinstance(c, dict) and c.get("code") in loinc_map
                    ),
                    None,
                )
                if loinc is None:
                    first_code = str(
                        codings[0].get("code")
                        if codings and isinstance(codings[0], dict)
                        else "unknown"
                    )
                    flag("no_catalog_metric", first_code, item)
                    continue
                metric_id = loinc_map[loinc]
                vq = item.get("valueQuantity")
                if not isinstance(vq, dict) or vq.get("value") is None:
                    flag("missing_value", loinc, item)
                    continue
                try:
                    num = float(vq["value"])
                except (TypeError, ValueError):
                    flag("bad_value", loinc, item)
                    continue
                if not math.isfinite(num):
                    flag("bad_value", loinc, item)
                    continue
                if dt is None:
                    flag("bad_timestamp", loinc, item)
                    continue

                metric = catalog.get(metric_id)
                unit_src = str(vq.get("unit") or vq.get("code") or metric.ucum_unit)
                try:
                    canon_val, _ = to_canonical_value(metric_id, num, unit_src, metric.ucum_unit)
                except UnitError:
                    flag("unit_error", f"{loinc}:{unit_src}", item)
                    continue

                if metric.category == "labs":
                    ref_low, ref_high, ref_text = _parse_ref_bounds(
                        item, metric_id, unit_src, metric.ucum_unit
                    )
                    interp = res.get("interpretation") or []
                    flag_raw: str | None = None
                    if interp and isinstance(interp[0], dict):
                        icod = interp[0].get("coding") or []
                        if icod and isinstance(icod[0], dict):
                            flag_raw = str(icod[0].get("code") or "") or None
                    lab_observations.append(
                        LabObservation(
                            metric_id=metric_id,
                            panel=diag_panel,
                            report_id=diag_report_id,
                            value=canon_val,
                            unit=metric.ucum_unit,
                            ref_low=ref_low,
                            ref_high=ref_high,
                            ref_text=ref_text,
                            flag_raw=flag_raw,
                            mapping_confidence=1.0,
                            extract_confidence=1.0,
                            reported_at=dt.astimezone(UTC),
                            source_name=SOURCE_SYSTEM,
                        )
                    )
                else:
                    local_day = dt.astimezone(dt.tzinfo or UTC).date()
                    samples_by_metric.setdefault(metric_id, []).append(
                        Sample(ts_utc=dt.astimezone(UTC), local_day=local_day, value=canon_val)
                    )
                report.observations_written += 1

        observations: list[Observation] = []
        for metric_id, samples in sorted(samples_by_metric.items()):
            metric = catalog.get(metric_id)
            rule = agg_rule(metric_id, metric.category)
            for day, val in sorted(group_daily(samples, rule).items()):
                if not math.isfinite(val):
                    continue
                observations.append(
                    Observation(
                        metric_id=metric_id,
                        ts=datetime(day.year, day.month, day.day, tzinfo=UTC),
                        value=float(val),
                        unit=metric.ucum_unit,
                        granularity="day",
                        source_system=SOURCE_SYSTEM,
                    )
                )

        report.quarantined = list(quarantine.values())
        daily_written = (
            store.replace_source_days(SOURCE_SYSTEM, observations) if observations else 0
        )
        labs_written = store.insert_lab_observations(lab_observations) if lab_observations else 0
        report.daily_rows_written = daily_written + labs_written

        store.record_import_run(
            source_id=self.source_id,
            input_name=report.input_name,
            input_sha256=report.input_sha256,
            status="ok",
            records_total=report.records_total,
            observations_written=report.observations_written,
            daily_rows_written=report.daily_rows_written,
            skipped_existing=report.skipped_existing,
            quarantined=[q.as_dict() for q in report.quarantined],
        )
        store.append_audit(
            "import",
            actor=self.source_id,
            entity=report.input_name,
            detail={
                "records_total": report.records_total,
                "daily_rows_written": report.daily_rows_written,
                "quarantined_count": sum(q.count for q in report.quarantined),
            },
        )
        report.finished_at = datetime.now(UTC)
        return report


__all__ = ["FhirBundleFileError", "FhirBundleFileImporter", "SOURCE_SYSTEM"]
