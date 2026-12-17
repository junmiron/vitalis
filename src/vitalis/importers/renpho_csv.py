"""Renpho composition-scale CSV importer (supports both English & Spanish headers).

Fixes over v1:
- Supports BOTH Spanish (`Fecha`, `Hora`, `Peso(kg)`, ...) and English (`Date`, `Time`, `Weight(kg)`, ...)
  Renpho CSV exports.
- Non-destructive per-day replacement (`replace_source_days`): uploading a partial CSV only
  updates the dates present in that file, never wiping older historical Renpho days.
- UTF-8-SIG with clean Latin-1 fallback and explicit upload size limit.
"""

from __future__ import annotations

import csv
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vitalis.canonical import Catalog, DuckDBStore, Observation

from .guards import sha256_file
from .protocol import ImportReport, QuarantineEntry, payload_hash

SOURCE_SYSTEM = "renpho_csv"
MAX_RENPHO_BYTES = 50 * 1024 * 1024  # 50 MiB

_METADATA_HEADERS = frozenset({"No.", "Fecha", "Hora", "Date", "Time", "Notes"})

_HEADER_TO_FIELD: dict[str, str] = {
    # Spanish
    "Peso(kg)": "weight",
    "IMC": "bmi",
    "Porcentaje de grasa corporal(%)": "bodyfat",
    "Masa grasa corporal(kg)": "fat_mass",
    "Porcentaje de músculo(%)": "muscle_pct",
    "Masa muscular(kg)": "muscle",
    "Porcentaje de músculo esquelético(%)": "skeletal_muscle_pct",
    "Masa muscular esquelética(kg)": "skeletal_muscle",
    "Porcentaje óseo(%)": "bone_pct",
    "Masa ósea(kg)": "bone_mass",
    "Porcentaje de proteína(%)": "protein_pct",
    "Masa proteica(kg)": "protein_mass",
    "Porcentaje de agua corporal(%)": "water",
    "Masa de agua corporal(kg)": "water_mass",
    "Peso corporal sin grasa(kg)": "lean_body_mass",
    "Grasa subcutánea(%)": "subcutaneous_fat",
    "Grasa visceral": "visceral_fat",
    "Tasa Metabólica Basal(kcal)": "bmr",
    "Edad metabólica": "metabolic_age",
    # English
    "Weight(kg)": "weight",
    "BMI": "bmi",
    "Body Fat(%)": "bodyfat",
    "Fat Mass(kg)": "fat_mass",
    "Muscle Percentage(%)": "muscle_pct",
    "Muscle Mass(kg)": "muscle",
    "Skeletal Muscle(%)": "skeletal_muscle_pct",
    "Skeletal Muscle Mass(kg)": "skeletal_muscle",
    "Bone Mass(%)": "bone_pct",
    "Bone Mass(kg)": "bone_mass",
    "Protein(%)": "protein_pct",
    "Protein Mass(kg)": "protein_mass",
    "Body Water(%)": "water",
    "Body Water Mass(kg)": "water_mass",
    "Fat-Free Body Weight(kg)": "lean_body_mass",
    "Subcutaneous Fat(%)": "subcutaneous_fat",
    "Visceral Fat": "visceral_fat",
    "BMR(kcal)": "bmr",
    "Metabolic Age": "metabolic_age",
}


class RenphoCsvError(ValueError):
    """Raised when a Renpho CSV cannot be decoded or read."""


class RenphoCsvImporter:
    source_id = SOURCE_SYSTEM
    accepted_extensions = (".csv",)
    max_file_bytes = MAX_RENPHO_BYTES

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
        except UnicodeDecodeError:
            try:
                text = raw.decode("latin-1")
            except UnicodeDecodeError as exc:
                raise RenphoCsvError(f"cannot decode Renpho CSV: {exc}") from exc

        rows = list(csv.DictReader(text.splitlines()))
        aliases = catalog.alias_index()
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
            ts = self._parse_ts(row)
            if ts is None:
                flag("bad_timestamp", "Fecha/Date", row)
                continue
            for header, raw_val in row.items():
                if not header or header in _METADATA_HEADERS or header in _HEADER_TO_FIELD:
                    continue
                if (raw_val or "").strip() not in ("", "--"):
                    flag("no_catalog_metric", header, row)
            for header, field_name in _HEADER_TO_FIELD.items():
                raw_value = (row.get(header) or "").strip()
                if not raw_value or raw_value == "--":
                    continue
                metric_id = aliases.get((SOURCE_SYSTEM, field_name))
                if metric_id is None:
                    flag("no_catalog_metric", header, row)
                    continue
                try:
                    value = float(raw_value.replace(",", "."))
                except ValueError:
                    flag("bad_value", header, row)
                    continue
                if not math.isfinite(value):
                    flag("bad_value", header, row)
                    continue
                metric = catalog.get(metric_id)
                observations.append(
                    Observation(
                        metric_id=metric_id,
                        ts=ts,
                        value=value,
                        unit=metric.ucum_unit,
                        granularity="day",
                        source_system=SOURCE_SYSTEM,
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

    @staticmethod
    def _parse_ts(row: dict[str, str]) -> datetime | None:
        date_raw = (row.get("Fecha") or row.get("Date") or "").strip()
        time_raw = (row.get("Hora") or row.get("Time") or "").strip()
        if not date_raw:
            return None
        clean_date = date_raw.split(" ")[0].strip()
        is_spanish_headers = bool(row.get("Fecha") and not row.get("Date"))
        formats = (
            ("%Y.%m.%d", "%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%m/%d/%Y")
            if is_spanish_headers
            else ("%Y.%m.%d", "%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y")
        )
        for fmt in formats:
            try:
                d = datetime.strptime(clean_date, fmt)
                if time_raw:
                    for tfmt in ("%H:%M:%S", "%H:%M"):
                        try:
                            t = datetime.strptime(time_raw, tfmt)
                            return datetime(
                                d.year, d.month, d.day, t.hour, t.minute, t.second, tzinfo=UTC
                            )
                        except ValueError:
                            continue
                return datetime(d.year, d.month, d.day, tzinfo=UTC)
            except ValueError:
                continue
        return None


__all__ = ["RenphoCsvError", "RenphoCsvImporter", "SOURCE_SYSTEM"]
