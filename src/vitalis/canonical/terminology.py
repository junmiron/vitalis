"""Three-stage offline laboratory terminology mapper (LOINC -> exact alias -> fuzzy hint)."""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from typing import Any

from .catalog import Catalog, normalise_marker_name


@dataclass(frozen=True, slots=True)
class TerminologyMatch:
    metric_id: str | None
    loinc_code: str | None
    confidence: float
    match_stage: str  # "loinc" | "exact_alias" | "fuzzy_suggestion" | "unmapped"
    suggested_mappings: list[dict[str, Any]] = field(default_factory=list)


def _token_jaccard(a: str, b: str) -> float:
    ta = set(a.split())
    tb = set(b.split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def map_marker(
    raw_name: str,
    catalog: Catalog,
    *,
    loinc_hint: str | None = None,
    aliases: dict[tuple[str, str], str] | None = None,
    min_fuzzy_score: float = 0.55,
    max_suggestions: int = 3,
) -> TerminologyMatch:
    """Map a printed lab marker across LOINC, normalized alias, and fuzzy candidate hints.

    Stage 3 NEVER auto-assigns `metric_id`: it populates `suggested_mappings` for human confirmation.
    """
    clean_hint = (loinc_hint or "").strip()
    loinc_map = catalog.loinc_index()
    if clean_hint and clean_hint in loinc_map:
        mid = loinc_map[clean_hint]
        return TerminologyMatch(
            metric_id=mid,
            loinc_code=clean_hint,
            confidence=1.0,
            match_stage="loinc",
        )

    norm_raw = normalise_marker_name(raw_name)
    alias_idx = aliases if aliases is not None else catalog.alias_index()
    if norm_raw and ("lab_pdf", norm_raw) in alias_idx:
        mid = alias_idx[("lab_pdf", norm_raw)]
        metric = catalog.get(mid)
        code = clean_hint or (
            metric.loinc_code
            if metric.loinc_code and not metric.loinc_code.startswith("X-")
            else None
        )
        return TerminologyMatch(
            metric_id=mid,
            loinc_code=code,
            confidence=1.0,
            match_stage="exact_alias",
        )

    if not norm_raw:
        return TerminologyMatch(
            metric_id=None,
            loinc_code=clean_hint or None,
            confidence=0.0,
            match_stage="unmapped",
        )

    best_by_metric: dict[str, tuple[float, str]] = {}

    def _consider(metric_id: str, candidate_norm: str, label: str) -> None:
        if not candidate_norm:
            return
        jacc = _token_jaccard(norm_raw, candidate_norm)
        seq = difflib.SequenceMatcher(None, norm_raw, candidate_norm).ratio()
        score = round(0.55 * seq + 0.45 * jacc, 3)
        if score < min_fuzzy_score:
            return
        prev = best_by_metric.get(metric_id)
        if prev is None or score > prev[0]:
            best_by_metric[metric_id] = (score, label)

    for (sys_name, alias_norm), mid in alias_idx.items():
        if sys_name != "lab_pdf":
            continue
        m = catalog.get(mid)
        _consider(mid, alias_norm, m.label_en or mid)

    for m in catalog.iter_rows():
        if m.category != "labs" and not m.metric_id.startswith("lab."):
            continue
        for lbl in (m.label_en, m.label_es):
            _consider(m.metric_id, normalise_marker_name(lbl), m.label_en or m.metric_id)

    ranked = sorted(
        (
            {"metric_id": mid, "label": label, "score": score}
            for mid, (score, label) in best_by_metric.items()
        ),
        key=lambda item: (-float(item["score"]), str(item["metric_id"])),
    )[:max_suggestions]

    return TerminologyMatch(
        metric_id=None,
        loinc_code=clean_hint or None,
        confidence=0.0,
        match_stage="fuzzy_suggestion" if ranked else "unmapped",
        suggested_mappings=ranked,
    )


__all__ = ["TerminologyMatch", "map_marker"]
