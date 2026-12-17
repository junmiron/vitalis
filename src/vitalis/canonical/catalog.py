"""Canonical metric catalogue loader: reads data/metrics-catalog.csv without clinical labels."""

from __future__ import annotations

import csv
import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

SOURCE_COLUMNS = {
    "src_apple_healthkit_type": "apple_export",
    "src_google_export_type": "google_export",
    "src_renpho_field": "renpho_csv",
}

_REQUIRED = ("metric_id", "ucum_unit")


class CatalogError(ValueError):
    """Raised when the metrics catalogue is malformed."""


@dataclass(frozen=True)
class Metric:
    metric_id: str
    label_en: str = ""
    label_es: str = ""
    category: str = ""
    loinc_code: str = ""
    ucum_unit: str = ""
    baseline_window_days: int = 60
    src_apple_healthkit_type: str = ""
    src_google_export_type: str = ""
    src_renpho_field: str = ""
    src_lab_marker_names: str = ""
    notes: str = ""

    def label(self, language: str = "en") -> str:
        if language == "es" and self.label_es:
            return self.label_es
        return self.label_en or self.metric_id

    @classmethod
    def from_row(cls, row: dict[str, str]) -> Metric:
        missing = [c for c in _REQUIRED if not (row.get(c) or "").strip()]
        if missing:
            raise CatalogError(f"row {row.get('metric_id')!r} missing required columns: {missing}")
        raw_window = (row.get("baseline_window_days") or "").strip()
        try:
            window_days = int(float(raw_window)) if raw_window else 60
        except ValueError as exc:
            raise CatalogError(
                f"{row['metric_id']}: invalid baseline_window_days {raw_window!r}"
            ) from exc
        return cls(
            metric_id=row["metric_id"].strip(),
            label_en=(row.get("label_en") or "").strip(),
            label_es=(row.get("label_es") or "").strip(),
            category=(row.get("category") or "").strip(),
            loinc_code=(row.get("loinc_code") or "").strip(),
            ucum_unit=row["ucum_unit"].strip(),
            baseline_window_days=window_days,
            src_apple_healthkit_type=(row.get("src_apple_healthkit_type") or "").strip(),
            src_google_export_type=(row.get("src_google_export_type") or "").strip(),
            src_renpho_field=(row.get("src_renpho_field") or "").strip(),
            src_lab_marker_names=(row.get("src_lab_marker_names") or "").strip(),
            notes=(row.get("notes") or "").strip(),
        )


@dataclass
class Catalog:
    metrics: dict[str, Metric] = field(default_factory=dict)
    seed_aliases: list[tuple[str, str, str]] = field(
        default_factory=list
    )  # (marker_name, loinc, metric_id)

    def __len__(self) -> int:
        return len(self.metrics)

    def __contains__(self, metric_id: object) -> bool:
        return metric_id in self.metrics

    def get(self, metric_id: str) -> Metric:
        try:
            return self.metrics[metric_id]
        except KeyError as exc:
            raise CatalogError(f"unknown metric_id {metric_id!r}") from exc

    def by_category(self, category: str) -> list[Metric]:
        return [m for m in self.metrics.values() if m.category == category]

    def alias_index(self) -> dict[tuple[str, str], str]:
        """(source_system, source_code) -> metric_id, used by offline file importers."""
        index: dict[tuple[str, str], str] = {}
        for metric in self.metrics.values():
            for column, system in SOURCE_COLUMNS.items():
                raw = getattr(metric, column)
                for code in _split_codes(raw):
                    if code.startswith("["):
                        continue
                    index[(system, code.lower())] = metric.metric_id
            for name in _split_codes(metric.src_lab_marker_names):
                index[("lab_pdf", _normalise_marker_name(name))] = metric.metric_id
        for marker_name, _loinc, metric_id in self.seed_aliases:
            norm = _normalise_marker_name(marker_name)
            if norm and metric_id in self.metrics:
                index.setdefault(("lab_pdf", norm), metric_id)
        return index

    def loinc_index(self) -> dict[str, str]:
        """loinc_code -> metric_id for offline FHIR Bundle file imports."""
        out: dict[str, str] = {}
        ambiguous: set[str] = set()
        for metric in self.metrics.values():
            code = metric.loinc_code.strip()
            if not code or code.startswith("X-"):
                continue
            if code in out and out[code] != metric.metric_id:
                ambiguous.add(code)
            else:
                out[code] = metric.metric_id
        # Ambiguous LOINC codes are omitted: a FHIR record must never be silently
        # assigned to one of two possible metrics.
        for code in ambiguous:
            out.pop(code, None)
        for _marker_name, loinc, metric_id in self.seed_aliases:
            clean_code = loinc.strip()
            if clean_code and not clean_code.startswith("X-") and metric_id in self.metrics:
                out.setdefault(clean_code, metric_id)
        return out

    def iter_rows(self) -> Iterator[Metric]:
        yield from self.metrics.values()


def _split_codes(raw: str | None) -> list[str]:
    if not raw:
        return []
    parts = re.split(r"[;,]", raw)
    return [p.strip() for p in parts if p.strip()]


def _normalise_marker_name(name: str) -> str:
    """Lowercase, fold diacritics, and strip bracketed qualifiers/punctuation."""
    decomposed = unicodedata.normalize("NFKD", name.lower())
    text = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    text = re.sub(r"[\(\[]\s*[^\)\]]*[\)\]]", " ", text)
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def normalise_marker_name(name: str) -> str:
    return _normalise_marker_name(name)


def load_catalog(path: str | Path, loinc_seed_path: str | Path | None = None) -> Catalog:
    """Load and validate the sanitized metrics catalogue CSV + optional LOINC seed."""
    path = Path(path)
    if not path.exists():
        raise CatalogError(f"catalogue not found: {path}")
    catalog = Catalog()
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for line_no, row in enumerate(reader, start=2):
            if not (row.get("metric_id") or "").strip():
                continue
            metric = Metric.from_row(row)
            if metric.metric_id in catalog.metrics:
                raise CatalogError(f"duplicate metric_id {metric.metric_id!r} at line {line_no}")
            catalog.metrics[metric.metric_id] = metric
    if not catalog.metrics:
        raise CatalogError("catalogue is empty")

    seed_candidate = Path(loinc_seed_path) if loinc_seed_path else path.with_name("loinc-seed.csv")
    if seed_candidate.exists():
        with seed_candidate.open(newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                marker_name = (row.get("marker_name") or "").strip()
                loinc_code = (row.get("loinc_code") or "").strip()
                metric_id = (row.get("metric_id") or "").strip()
                if marker_name and metric_id in catalog.metrics:
                    catalog.seed_aliases.append((marker_name, loinc_code, metric_id))
    return catalog


__all__ = ["Catalog", "CatalogError", "Metric", "load_catalog", "normalise_marker_name"]
