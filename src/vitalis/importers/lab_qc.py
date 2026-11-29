"""Deterministic extraction quality-control checks (non-clinical, formatting & unit safety)."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field

from vitalis.canonical import Catalog

from .lab_pdf import LabCandidate, LabExtraction, LabQcIssue

# Broad physical/assay bounds in canonical UCUM units purely to catch OCR/decimal-separator typos.
_PLAUSIBLE: dict[str, tuple[float, float]] = {
    "lab.glucose_fasting": (0.5, 80.0),
    "glucose.blood": (0.5, 80.0),
    "lab.hba1c": (2.0, 30.0),
    "lab.tc": (0.5, 50.0),
    "lab.ldl": (0.1, 50.0),
    "lab.hdl": (0.1, 20.0),
    "lab.tg": (0.1, 100.0),
    "lab.apob": (0.1, 10.0),
    "lab.creatinine": (10.0, 2000.0),
    "lab.egfr": (0.0, 300.0),
    "lab.alt": (0.0, 10000.0),
    "lab.ast": (0.0, 10000.0),
    "lab.ggt": (0.0, 10000.0),
    "lab.hemoglobin": (1.0, 30.0),
    "lab.wbc": (0.01, 200.0),
    "lab.platelets": (1.0, 2000.0),
    "lab.potassium": (1.0, 12.0),
    "lab.sodium": (100.0, 200.0),
}

_DIFFERENTIAL_TOKENS: dict[str, tuple[str, ...]] = {
    "neutrophils": ("neutrophil", "neutrofil"),
    "lymphocytes": ("lymphocyte", "limfocit", "linfocit"),
    "monocytes": ("monocyte", "monocit"),
    "eosinophils": ("eosinophil", "eosinofil", "eosino"),
    "basophils": ("basophil", "basofil"),
}


@dataclass(slots=True)
class LabQcResult:
    issues: list[LabQcIssue] = field(default_factory=list)

    def as_warnings(self) -> list[str]:
        return [f"QC {issue.code}: {issue.message}" for issue in self.issues]


def _normalise(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _canonical_value(candidate: LabCandidate) -> float | None:
    if isinstance(candidate.value_canonical, int | float):
        return float(candidate.value_canonical)
    return None


def _differential_group(candidate: LabCandidate) -> str | None:
    text = _normalise(candidate.marker_raw)
    if "%" not in (candidate.unit_raw or "") and candidate.unit != "%":
        return None
    for group, tokens in _DIFFERENTIAL_TOKENS.items():
        if any(token in text for token in tokens):
            return group
    return None


def _flag(candidate: LabCandidate, message: str) -> None:
    candidate.needs_review = True
    if message not in candidate.reasons:
        candidate.reasons.append(message)


def _check_implausible(extraction: LabExtraction, catalog: Catalog, result: LabQcResult) -> None:
    for candidate in extraction.candidates:
        metric_id = candidate.metric_id
        if not metric_id or metric_id not in catalog:
            continue
        bounds = _PLAUSIBLE.get(metric_id)
        if bounds is None:
            continue
        value = _canonical_value(candidate)
        if value is None:
            # Skip canonical bounds when unit conversion has not succeeded.
            continue
        low, high = bounds
        if value < low or value > high:
            message = (
                f"value {value:g} outside expected extraction bounds {low:g}-{high:g} "
                f"for {metric_id} in canonical units"
            )
            result.issues.append(LabQcIssue("implausible-value", "error", message, metric_id))
            _flag(candidate, f"QC: {message}")


def _check_differential(extraction: LabExtraction, result: LabQcResult) -> None:
    groups: dict[str, list[LabCandidate]] = {}
    for candidate in extraction.candidates:
        group = _differential_group(candidate)
        val = _canonical_value(candidate)
        if group is None or val is None:
            continue
        groups.setdefault(group, []).append(candidate)
    if len(groups) < 2:
        return
    total = sum(
        _canonical_value(candidate) or 0.0 for group in groups.values() for candidate in group
    )
    if 95.0 <= total <= 105.0:
        return
    message = f"WBC differential sums to {total:g}% (expected 95-105%)"
    result.issues.append(LabQcIssue("differential-sum", "warning", message))
    for group in groups.values():
        for candidate in group:
            _flag(candidate, f"QC: {message}")


def apply_lab_qc(extraction: LabExtraction, catalog: Catalog) -> LabQcResult:
    result = LabQcResult()
    _check_implausible(extraction, catalog, result)
    _check_differential(extraction, result)
    extraction.qc_issues = result.issues
    if result.issues:
        extraction.warnings.append(f"{len(result.issues)} QC check(s) flagged rows for review")
    return result


__all__ = ["LabQcIssue", "LabQcResult", "apply_lab_qc"]
