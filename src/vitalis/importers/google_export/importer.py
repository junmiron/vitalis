"""Offline Google Takeout / Health Connect file-export importer (ZIP, JSON, CSV).

Zero online APIs or OAuth. Accepts:
- Google Fit / Takeout ZIP archives (JSON & CSV daily metrics inside the archive)
- Google Fit / Health Connect JSON files (list of records or {"records": [...]})
- Daily activity CSV exports (Date, Step count, Resting heart rate, Weight, Sleep duration, etc.)
"""

from __future__ import annotations

import csv
import io
import json
import math
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from vitalis.canonical import (
    Catalog,
    DuckDBStore,
    Observation,
    UnitError,
    to_canonical_value,
)

from ..aggregation import Sample, agg_rule, group_daily
from ..guards import read_zip_member_bounded, sha256_file, validate_zip_archive
from ..protocol import ImportReport, QuarantineEntry, payload_hash

SOURCE_SYSTEM = "google_export"
MAX_GOOGLE_FILE_BYTES = 512 * 1024 * 1024  # 512 MiB
MAX_GOOGLE_UNCOMPRESSED_BYTES = 1024 * 1024 * 1024  # 1 GiB

_GOOGLE_DATATYPE_ALIASES: dict[str, str] = {
    "com.google.step_count.delta": "steps.total",
    "com.google.heart_rate.resting": "hr.resting",
    "com.google.heart_rate.bpm": "hr.max_exercise",
    "com.google.weight": "weight.kg",
    "com.google.body.fat.percentage": "body.fat.pct",
    "com.google.calories.expended": "energy.active.kcal",
    "com.google.active_minutes": "mvpa.minutes",
    "com.google.sleep.segment": "sleep.duration_total",
    "com.google.oxygen_saturation": "spo2.night_min",
}

_CSV_COLUMN_MAP: dict[str, str] = {
    "steps": "steps.total",
    "step count": "steps.total",
    "step_count": "steps.total",
    "calories (kcal)": "energy.active.kcal",
    "active calories": "energy.active.kcal",
    "active_calories": "energy.active.kcal",
    "resting heart rate": "hr.resting",
    "resting_heart_rate": "hr.resting",
    "heart rate": "hr.max_exercise",
    "heart_rate": "hr.max_exercise",
    "hrv rmssd": "hrv.rmssd",
    "hrv_rmssd": "hrv.rmssd",
    "weight (kg)": "weight.kg",
    "weight": "weight.kg",
    "sleep duration (h)": "sleep.duration_total",
    "sleep_duration": "sleep.duration_total",
    "spo2": "spo2.night_min",
    "oxygen saturation": "spo2.night_min",
    "move minutes": "mvpa.minutes",
    "active_minutes": "mvpa.minutes",
}


class GoogleExportError(ValueError):
    """Raised when a Google export file cannot be parsed."""


def _parse_ts_any(raw: Any) -> datetime | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        num = float(raw)
        if not math.isfinite(num):
            return None
        if num > 1e15:  # nanoseconds
            return datetime.fromtimestamp(num / 1e9, tz=UTC)
        if num > 1e12:  # milliseconds
            return datetime.fromtimestamp(num / 1e3, tz=UTC)
        return datetime.fromtimestamp(num, tz=UTC)
    text = str(raw).strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


class GoogleExportImporter:
    source_id = SOURCE_SYSTEM
    accepted_extensions = (".zip", ".json", ".csv")
    max_file_bytes = MAX_GOOGLE_FILE_BYTES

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

        samples_by_metric: dict[str, list[Sample]] = {}
        quarantine: dict[tuple[str, str], QuarantineEntry] = {}

        def flag(reason: str, code: str, raw_obj: Any) -> None:
            key = (reason, code or "unknown")
            entry = quarantine.get(key)
            if entry is None:
                quarantine[key] = QuarantineEntry(
                    reason=reason,
                    source_code=key[1],
                    count=1,
                    example_payload_hash=payload_hash(raw_obj),
                )
            else:
                entry.count += 1

        suffix = p.suffix.lower()
        if suffix == ".json":
            raw_text = p.read_text(encoding="utf-8-sig")
            self._ingest_json_text(raw_text, catalog, samples_by_metric, flag, report)
        elif suffix == ".csv":
            raw_text = p.read_text(encoding="utf-8-sig")
            self._ingest_csv_text(raw_text, catalog, samples_by_metric, flag, report)
        elif suffix == ".zip":
            try:
                zf = zipfile.ZipFile(p, "r")
            except zipfile.BadZipFile as exc:
                raise GoogleExportError(f"invalid Google export ZIP: {exc}") from exc
            with zf:
                infos = validate_zip_archive(
                    zf, max_uncompressed_bytes=MAX_GOOGLE_UNCOMPRESSED_BYTES
                )
                for info in infos:
                    if info.is_dir():
                        continue
                    lower = info.filename.lower()
                    if lower.endswith(".json"):
                        text = read_zip_member_bounded(zf, info).decode(
                            "utf-8-sig", errors="replace"
                        )
                        self._ingest_json_text(text, catalog, samples_by_metric, flag, report)
                    elif lower.endswith(".csv"):
                        text = read_zip_member_bounded(zf, info).decode(
                            "utf-8-sig", errors="replace"
                        )
                        self._ingest_csv_text(text, catalog, samples_by_metric, flag, report)
        else:
            raise GoogleExportError(f"unsupported Google export extension: {p.suffix}")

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

    def _ingest_json_text(
        self,
        text: str,
        catalog: Catalog,
        samples_by_metric: dict[str, list[Sample]],
        flag: Any,
        report: ImportReport,
    ) -> None:
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise GoogleExportError(f"malformed Google JSON: {exc}") from exc

        if isinstance(payload, dict):
            records = (
                payload.get("records")
                or payload.get("Data Points")
                or payload.get("dataPoints")
                or []
            )
        elif isinstance(payload, list):
            records = payload
        else:
            records = []

        aliases = catalog.alias_index()
        for item in records:
            if not isinstance(item, dict):
                continue
            report.records_total += 1
            source_type = str(
                item.get("metric")
                or item.get("type")
                or item.get("dataTypeName")
                or item.get("dataType")
                or ""
            ).strip()
            metric_id = aliases.get(
                (SOURCE_SYSTEM, source_type.lower())
            ) or _GOOGLE_DATATYPE_ALIASES.get(source_type.lower())
            if metric_id is None and source_type in catalog:
                metric_id = source_type
            if metric_id is None:
                flag("no_catalog_metric", source_type or "unknown", item)
                continue
            ts = _parse_ts_any(
                item.get("timestamp")
                or item.get("startTime")
                or item.get("time")
                or item.get("startTimeNanos")
                or item.get("date")
            )
            if ts is None:
                flag("bad_timestamp", source_type, item)
                continue
            raw_val = item.get("value")
            if raw_val is None and isinstance(item.get("fitValue"), list) and item["fitValue"]:
                first_fv = item["fitValue"][0]
                if isinstance(first_fv, dict):
                    fv_map = first_fv.get("value", {})
                    raw_val = (
                        fv_map.get("fpVal")
                        if fv_map.get("fpVal") is not None
                        else fv_map.get("intVal")
                    )
            try:
                num = float(raw_val)
            except (TypeError, ValueError):
                flag("bad_value", source_type, item)
                continue
            if not math.isfinite(num):
                flag("bad_value", source_type, item)
                continue
            metric = catalog.get(metric_id)
            unit_src = str(item.get("unit") or metric.ucum_unit)
            try:
                canon_val, _ = to_canonical_value(metric_id, num, unit_src, metric.ucum_unit)
            except UnitError:
                flag("unit_error", f"{source_type}:{unit_src}", item)
                continue
            local_day: date = ts.astimezone(ts.tzinfo or UTC).date()
            samples_by_metric.setdefault(metric_id, []).append(
                Sample(ts_utc=ts.astimezone(UTC), local_day=local_day, value=canon_val)
            )
            report.observations_written += 1

    def _ingest_csv_text(
        self,
        text: str,
        catalog: Catalog,
        samples_by_metric: dict[str, list[Sample]],
        flag: Any,
        report: ImportReport,
    ) -> None:
        reader = csv.DictReader(io.StringIO(text))
        aliases = catalog.alias_index()
        for row in reader:
            report.records_total += 1
            ts = _parse_ts_any(row.get("Date") or row.get("date") or row.get("Fecha"))
            if ts is None:
                flag("bad_timestamp", "Date", row)
                continue
            local_day = ts.date()
            # Support long-format rows (`date,metric,value,unit`) as well as wide daily columns.
            norm_keys = {k.strip().lower(): k for k in row if k}
            if "metric" in norm_keys and "value" in norm_keys:
                m_raw = (row[norm_keys["metric"]] or "").strip()
                v_raw = (row[norm_keys["value"]] or "").strip()
                u_raw = (row[norm_keys["unit"]] or "").strip() if "unit" in norm_keys else ""
                metric_id = aliases.get((SOURCE_SYSTEM, m_raw.lower())) or (
                    m_raw if m_raw in catalog else None
                )
                if metric_id is None or metric_id not in catalog:
                    flag("no_catalog_metric", m_raw or "unknown", row)
                    continue
                try:
                    num = float(v_raw.replace(",", "."))
                except ValueError:
                    flag("bad_value", m_raw, row)
                    continue
                if not math.isfinite(num):
                    flag("bad_value", m_raw, row)
                    continue
                metric = catalog.get(metric_id)
                if u_raw:
                    try:
                        num, _ = to_canonical_value(metric_id, num, u_raw, metric.ucum_unit)
                    except UnitError:
                        flag("unit_error", f"{m_raw}:{u_raw}", row)
                        continue
                samples_by_metric.setdefault(metric_id, []).append(
                    Sample(ts_utc=ts, local_day=local_day, value=num)
                )
                report.observations_written += 1
                continue

            for header, raw_val in row.items():
                if not header:
                    continue
                h_norm = header.strip().lower()
                if h_norm in {"date", "fecha", "time", "hora"}:
                    continue
                val_str = (raw_val or "").strip()
                if not val_str:
                    continue
                metric_id = _CSV_COLUMN_MAP.get(h_norm) or aliases.get((SOURCE_SYSTEM, h_norm))
                if metric_id is None or metric_id not in catalog:
                    flag("no_catalog_metric", header, row)
                    continue
                try:
                    num = float(val_str.replace(",", "."))
                except ValueError:
                    flag("bad_value", header, row)
                    continue
                if not math.isfinite(num):
                    flag("bad_value", header, row)
                    continue
                samples_by_metric.setdefault(metric_id, []).append(
                    Sample(ts_utc=ts, local_day=local_day, value=num)
                )
                report.observations_written += 1


__all__ = ["GoogleExportError", "GoogleExportImporter", "SOURCE_SYSTEM"]
