"""Offline Garmin Connect export importer (CSV and JSON user exports only; zero network)."""

from __future__ import annotations

import csv
import json
import math
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vitalis.canonical import Catalog, DuckDBStore, Observation, to_canonical_value

from .guards import sha256_file
from .protocol import ImportReport, QuarantineEntry, payload_hash

SOURCE_SYSTEM = "garmin_export"
MAX_GARMIN_BYTES = 50 * 1024 * 1024  # 50 MiB

_DATE_KEYS = (
    "date",
    "calendarDate",
    "timestamp",
    "timestampGMT",
    "measurementDate",
    "Date",
    "Time",
)

# Normalized key -> (metric_id, default_raw_unit)
_FIELD_MAP: dict[str, tuple[str, str]] = {
    "weight": ("weight.kg", "kg"),
    "weight_kg": ("weight.kg", "kg"),
    "weight_lbs": ("weight.kg", "lb"),
    "weight_lb": ("weight.kg", "lb"),
    "bmi": ("bmi", "kg/m2"),
    "body_fat": ("body.fat.pct", "%"),
    "body_fat_pct": ("body.fat.pct", "%"),
    "bodyfat": ("body.fat.pct", "%"),
    "body_fat_percentage": ("body.fat.pct", "%"),
    "skeletal_muscle_mass": ("body.muscle.kg", "kg"),
    "skeletal_muscle_mass_kg": ("body.muscle.kg", "kg"),
    "skeletal_muscle_mass_lbs": ("body.muscle.kg", "lb"),
    "muscle_mass": ("body.muscle.kg", "kg"),
    "muscle_mass_kg": ("body.muscle.kg", "kg"),
    "muscle_mass_lbs": ("body.muscle.kg", "lb"),
    "skeletal_muscle_pct": ("body.skeletal_muscle.pct", "%"),
    "muscle_pct": ("body.skeletal_muscle.pct", "%"),
    "bone_mass": ("bone.mass.kg", "kg"),
    "bone_mass_kg": ("bone.mass.kg", "kg"),
    "bone_mass_lbs": ("bone.mass.kg", "lb"),
    "body_water": ("body.water.pct", "%"),
    "body_water_pct": ("body.water.pct", "%"),
    "hydration_pct": ("body.water.pct", "%"),
    "vo2_max": ("vo2max.est", "mL/min/kg"),
    "vo2max": ("vo2max.est", "mL/min/kg"),
    "intensity_minutes": ("mvpa.minutes", "min"),
    "moderate_intensity_minutes": ("mvpa.minutes", "min"),
    "mvpa_minutes": ("mvpa.minutes", "min"),
    "steps": ("steps.total", "{steps}"),
    "total_steps": ("steps.total", "{steps}"),
}


class GarminExportError(ValueError):
    """Raised when a Garmin export CSV/JSON cannot be parsed."""


def _norm_key(raw: str) -> str:
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", raw.strip())
    text = text.lower().replace("%", "_pct")
    text = re.sub(r"[^a-z0-9]+", "_", text).strip("_")
    return text


def _parse_number_and_unit(raw: Any, default_unit: str) -> tuple[float, str] | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return (val, default_unit) if math.isfinite(val) else None
    text = str(raw).strip()
    if not text or text in {"--", "-", "null", "None", "N/A"}:
        return None
    lower = text.lower()
    unit = default_unit
    if lower.endswith("lbs") or lower.endswith("lb"):
        unit = "lb"
        text = re.sub(r"\s*(lbs|lb)$", "", text, flags=re.IGNORECASE).strip()
    elif lower.endswith("kg"):
        unit = "kg"
        text = re.sub(r"\s*kg$", "", text, flags=re.IGNORECASE).strip()
    elif lower.endswith("%"):
        unit = "%"
        text = text[:-1].strip()
    try:
        val = float(text.replace(",", ""))
    except ValueError:
        return None
    return (val, unit) if math.isfinite(val) else None


def _parse_ts(row: dict[str, Any]) -> datetime | None:
    for key in _DATE_KEYS:
        raw = row.get(key)
        if not raw:
            continue
        text = str(raw).strip()
        if not text:
            continue
        # Epoch ms / s
        if text.isdigit() and len(text) >= 10:
            num = int(text)
            if num > 10_000_000_000:
                num = num // 1000
            return datetime.fromtimestamp(num, tz=UTC)
        clean = text.replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(clean)
            return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)
        except ValueError:
            pass
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y", "%b %d, %Y"):
            try:
                dt = datetime.strptime(text.split(" ")[0], fmt)
                return datetime(dt.year, dt.month, dt.day, tzinfo=UTC)
            except ValueError:
                continue
    return None


def _extract_json_rows(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [r for r in payload if isinstance(r, dict)]
    if isinstance(payload, dict):
        for key in ("dateWeightList", "bodyComposition", "entries", "records", "data"):
            val = payload.get(key)
            if isinstance(val, list):
                return [r for r in val if isinstance(r, dict)]
        if any(k in payload for k in _DATE_KEYS):
            return [payload]
    raise GarminExportError("unrecognized Garmin JSON export structure")


class GarminExportImporter:
    """Offline importer for user-exported Garmin Connect CSV and JSON files."""

    source_id = SOURCE_SYSTEM
    accepted_extensions = (".csv", ".json")
    max_file_bytes = MAX_GARMIN_BYTES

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

        raw = p.read_bytes()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise GarminExportError(f"cannot decode Garmin export: {exc}") from exc

        suffix = p.suffix.lower()
        if suffix == ".json":
            try:
                rows = _extract_json_rows(json.loads(text))
            except json.JSONDecodeError as exc:
                raise GarminExportError(f"invalid Garmin JSON: {exc}") from exc
        elif suffix == ".csv":
            rows = list(csv.DictReader(text.splitlines()))
        else:
            raise GarminExportError(f"unsupported Garmin export extension: {suffix!r}")

        quarantine: dict[tuple[str, str], QuarantineEntry] = {}

        def flag(reason: str, source_code: str, row: dict[str, Any]) -> None:
            key = (reason, source_code or "unknown")
            entry = quarantine.get(key)
            if entry is None:
                quarantine[key] = QuarantineEntry(
                    reason=reason,
                    source_code=key[1],
                    count=1,
                    example_payload_hash=payload_hash(row),
                )
            else:
                entry.count += 1

        observations: list[Observation] = []
        for row in rows:
            ts = _parse_ts(row)
            if ts is None:
                flag("bad_timestamp", "date", row)
                continue
            device_id = str(row.get("device") or row.get("sourceType") or "").strip() or None
            for raw_key, raw_val in row.items():
                if not raw_key:
                    continue
                nk = _norm_key(str(raw_key))
                if nk in {
                    "date",
                    "calendardate",
                    "timestamp",
                    "timestampgmt",
                    "measurementdate",
                    "time",
                    "device",
                    "sourcetype",
                }:
                    continue
                spec = _FIELD_MAP.get(nk)
                if spec is None:
                    continue
                metric_id, default_unit = spec
                if metric_id not in catalog:
                    flag("no_catalog_metric", str(raw_key), row)
                    continue
                parsed = _parse_number_and_unit(raw_val, default_unit)
                if parsed is None:
                    if str(raw_val or "").strip() not in {"", "--", "-", "null", "None", "N/A"}:
                        flag("bad_value", str(raw_key), row)
                    continue
                val, raw_unit = parsed
                # Garmin JSON weight is sometimes stored in grams (e.g., 78500 for 78.5 kg)
                if (
                    metric_id in {"weight.kg", "body.muscle.kg", "bone.mass.kg"}
                    and raw_unit == "kg"
                    and val > 400.0
                ):
                    raw_unit = "g"
                metric = catalog.get(metric_id)
                canon_val, _ = to_canonical_value(metric_id, val, raw_unit, metric.ucum_unit)
                observations.append(
                    Observation(
                        metric_id=metric_id,
                        ts=ts,
                        value=canon_val,
                        unit=metric.ucum_unit,
                        granularity="day",
                        source_system=SOURCE_SYSTEM,
                        device_id=device_id,
                    )
                )

        report.records_total = len(rows)
        report.observations_written = len(observations)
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


__all__ = ["GarminExportError", "GarminExportImporter", "SOURCE_SYSTEM"]
