"""Streaming Apple Health export importer (`export.zip` or `export.xml`).

Computes incremental daily aggregates on the fly per `(metric_id, local_day)` so peak memory
remains bounded even on multi-year exports, stores results atomically in DuckDB, and enforces
XXE, ZIP-bomb, and non-finite float guards.
"""

from __future__ import annotations

import logging
import math
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import BinaryIO

from vitalis.canonical import (
    Catalog,
    DuckDBStore,
    Observation,
    UnitError,
    to_canonical_value,
)

from ..aggregation import agg_rule
from ..guards import BoundedStream, sha256_file, validate_zip_archive
from ..protocol import ImportReport, QuarantineEntry
from .parser import ExportParseError, RawAppleRecord, iter_export_records
from .sleep import SLEEP_TYPE_ID, daily_sleep_metrics, reconstruct_sessions

log = logging.getLogger(__name__)

SOURCE_SYSTEM = "apple_export"
MAX_APPLE_UPLOAD_BYTES = 1024 * 1024 * 1024  # 1 GiB compressed
MAX_APPLE_XML_BYTES = 4 * 1024 * 1024 * 1024  # 4 GiB uncompressed XML


@dataclass(slots=True)
class _RunningBucket:
    rule: str
    total: float = 0.0
    count: int = 0
    extreme: float | None = None
    first_ts: datetime | None = None
    first_val: float | None = None
    last_ts: datetime | None = None
    last_val: float | None = None
    values: list[float] = field(default_factory=list)

    def add(self, ts: datetime, value: float) -> None:
        if self.rule == "sum" or self.rule == "mean":
            self.total += value
            self.count += 1
        elif self.rule == "min":
            self.extreme = value if self.extreme is None else min(self.extreme, value)
        elif self.rule == "max":
            self.extreme = value if self.extreme is None else max(self.extreme, value)
        elif self.rule == "first":
            if self.first_ts is None or ts < self.first_ts:
                self.first_ts = ts
                self.first_val = value
        elif self.rule == "last":
            if self.last_ts is None or ts >= self.last_ts:
                self.last_ts = ts
                self.last_val = value
        else:
            self.values.append(value)

    def result(self) -> float | None:
        if self.rule in {"sum"}:
            return self.total if self.count else None
        if self.rule == "mean":
            return (self.total / self.count) if self.count else None
        if self.rule in {"min", "max"}:
            return self.extreme
        if self.rule == "first":
            return self.first_val
        if self.rule == "last":
            return self.last_val
        if not self.values:
            return None
        ordered = sorted(self.values)
        mid = len(ordered) // 2
        if len(ordered) % 2 == 1:
            return ordered[mid]
        return (ordered[mid - 1] + ordered[mid]) / 2.0


class AppleExportImporter:
    source_id = SOURCE_SYSTEM
    accepted_extensions = (".zip", ".xml")
    max_file_bytes = MAX_APPLE_UPLOAD_BYTES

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

        if p.suffix.lower() == ".xml":
            with p.open("rb") as fh:
                self._ingest_xml_stream(fh, store, catalog, report)
        elif p.suffix.lower() == ".zip":
            try:
                zf = zipfile.ZipFile(p, "r")
            except zipfile.BadZipFile as exc:
                raise ExportParseError(f"invalid Apple Health ZIP: {exc}") from exc
            with zf:
                infos = validate_zip_archive(
                    zf, max_uncompressed_bytes=MAX_APPLE_XML_BYTES, max_compression_ratio=100.0
                )
                xml_infos = [
                    info
                    for info in infos
                    if not info.is_dir()
                    and info.filename.lower().endswith(".xml")
                    and not info.filename.lower().endswith("export_cda.xml")
                ]
                preferred = [
                    info for info in xml_infos if info.filename.lower().endswith("export.xml")
                ]
                candidates = preferred or xml_infos
                if not candidates:
                    raise ExportParseError("no export XML found inside Apple Health ZIP")
                target = max(candidates, key=lambda info: info.file_size)
                with zf.open(target, "r") as raw_xml:
                    bounded = BoundedStream(raw_xml, MAX_APPLE_XML_BYTES)
                    self._ingest_xml_stream(bounded, store, catalog, report)  # type: ignore[arg-type]
        else:
            raise ExportParseError(f"unsupported Apple Health file type: {p.suffix}")

        report.finished_at = datetime.now(UTC)
        return report

    def _ingest_xml_stream(
        self,
        xml_stream: BinaryIO,
        store: DuckDBStore,
        catalog: Catalog,
        report: ImportReport,
    ) -> None:
        aliases = catalog.alias_index()
        quarantine: dict[tuple[str, str], QuarantineEntry] = {}
        buckets: dict[tuple[str, date], _RunningBucket] = {}
        sleep_samples: list[RawAppleRecord] = []
        # Apple exports can repeat the same sample from multiple devices (phone + watch).
        # sourceName is deliberately excluded: it does not make a measurement distinct.
        seen: set[tuple[str | None, ...]] = set()

        def flag(reason: str, code: str, rec: RawAppleRecord) -> None:
            key = (reason, code or "unknown")
            entry = quarantine.get(key)
            if entry is None:
                quarantine[key] = QuarantineEntry(
                    reason=reason,
                    source_code=key[1],
                    count=1,
                    example_payload_hash=rec.payload_hash,
                )
            else:
                entry.count += 1

        for rec in iter_export_records(xml_stream):
            key = (
                rec.type_id,
                rec.start_dt.isoformat() if rec.start_dt else None,
                rec.end_dt.isoformat() if rec.end_dt else None,
                rec.value_raw or "",
                rec.unit or "",
            )
            if key in seen:
                report.skipped_existing += 1
                continue
            seen.add(key)
            report.records_total += 1
            if rec.type_id == SLEEP_TYPE_ID:
                sleep_samples.append(rec)
                continue
            if rec.start_dt is None:
                flag("bad_timestamp", rec.type_id, rec)
                continue
            metric_id = aliases.get((SOURCE_SYSTEM, rec.type_id.lower()))
            if metric_id is None:
                if rec.type_id:
                    flag("no_catalog_metric", rec.type_id, rec)
                continue
            if rec.value_raw is None:
                flag("missing_value", rec.type_id, rec)
                continue
            try:
                raw_val = float(rec.value_raw)
            except ValueError:
                flag("bad_value", rec.type_id, rec)
                continue
            if not math.isfinite(raw_val):
                flag("bad_value", rec.type_id, rec)
                continue
            metric = catalog.get(metric_id)
            unit_src = rec.unit or metric.ucum_unit
            try:
                canon_val, _ = to_canonical_value(metric_id, raw_val, unit_src, metric.ucum_unit)
            except UnitError:
                flag("unit_error", f"{rec.type_id}:{unit_src}", rec)
                continue

            local_day = rec.start_dt.astimezone(rec.start_dt.tzinfo).date()
            ts_utc = rec.start_dt.astimezone(UTC)
            rule = agg_rule(metric_id, metric.category)
            bucket = buckets.get((metric_id, local_day))
            if bucket is None:
                bucket = _RunningBucket(rule=rule)
                buckets[(metric_id, local_day)] = bucket
            bucket.add(ts_utc, canon_val)
            report.observations_written += 1

        observations: list[Observation] = []
        for (metric_id, day), bucket in sorted(buckets.items()):
            val = bucket.result()
            if val is None or not math.isfinite(val):
                continue
            metric = catalog.get(metric_id)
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

        if sleep_samples:
            sessions, skipped = reconstruct_sessions(sleep_samples)
            if skipped:
                quarantine[("bad_sleep_sample", SLEEP_TYPE_ID)] = QuarantineEntry(
                    reason="bad_sleep_sample", source_code=SLEEP_TYPE_ID, count=skipped
                )
            sleep_daily = daily_sleep_metrics(sessions)
            for day_iso, metrics_map in sleep_daily.items():
                day = date.fromisoformat(day_iso)
                for sleep_mid, sleep_val in metrics_map.items():
                    if sleep_mid not in catalog or not math.isfinite(sleep_val):
                        continue
                    metric = catalog.get(sleep_mid)
                    observations.append(
                        Observation(
                            metric_id=sleep_mid,
                            ts=datetime(day.year, day.month, day.day, tzinfo=UTC),
                            value=float(sleep_val),
                            unit=metric.ucum_unit,
                            granularity="day",
                            source_system=SOURCE_SYSTEM,
                        )
                    )
            report.observations_written += len(sleep_samples) - skipped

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


__all__ = ["AppleExportImporter", "SOURCE_SYSTEM"]
