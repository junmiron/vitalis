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
    Observation,
    UnitError,
    to_canonical_value,
)

from .aggregation import Sample, agg_rule, group_daily
from .guards import sha256_file
from .protocol import ImportReport, QuarantineEntry, payload_hash

SOURCE_SYSTEM = "fhir_bundle"
MAX_FHIR_BYTES = 200 * 1024 * 1024  # 200 MiB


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
        samples_by_metric: dict[str, list[Sample]] = {}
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

        for res in resources:
            if res.get("resourceType") != "Observation":
                continue
            report.records_total += 1
            codings = (res.get("code") or {}).get("coding") or []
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
                flag("no_catalog_metric", first_code, res)
                continue
            metric_id = loinc_map[loinc]
            vq = res.get("valueQuantity")
            if not isinstance(vq, dict) or vq.get("value") is None:
                flag("missing_value", loinc, res)
                continue
            try:
                num = float(vq["value"])
            except (TypeError, ValueError):
                flag("bad_value", loinc, res)
                continue
            if not math.isfinite(num):
                flag("bad_value", loinc, res)
                continue
            ts_raw = res.get("effectiveDateTime") or (res.get("effectivePeriod") or {}).get("start")
            if not ts_raw:
                flag("bad_timestamp", loinc, res)
                continue
            try:
                dt = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=UTC)
            except ValueError:
                flag("bad_timestamp", loinc, res)
                continue
            metric = catalog.get(metric_id)
            unit_src = str(vq.get("unit") or vq.get("code") or metric.ucum_unit)
            try:
                canon_val, _ = to_canonical_value(metric_id, num, unit_src, metric.ucum_unit)
            except UnitError:
                flag("unit_error", f"{loinc}:{unit_src}", res)
                continue
            local_day = dt.astimezone(dt.tzinfo).date()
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
        report.daily_rows_written = store.replace_source_days(SOURCE_SYSTEM, observations)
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
