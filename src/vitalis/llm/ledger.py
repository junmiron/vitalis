"""Scoped evidence ledger helpers and assistant turn result dataclasses."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from vitalis.canonical import Catalog

from .structured import (
    ComplianceAuditSummary,
    DataQueryAnswer,
    PhaStageTrace,
    ResearchPreviewAnswer,
)

_ISO_DATE_STR_RE = re.compile(r"^\d{4}-\d{2}(?:-\d{2})?$")


@dataclass(slots=True)
class ToolTrace:
    tool_id: str
    name: str
    arguments: dict[str, Any]
    summary: str


@dataclass(slots=True)
class AssistantResult:
    answer: DataQueryAnswer
    tool_traces: list[ToolTrace] = field(default_factory=list)
    stage_traces: list[PhaStageTrace] = field(default_factory=list)
    references: list[dict[str, object]] = field(default_factory=list)
    charts: list[dict[str, Any]] = field(default_factory=list)
    research_preview: ResearchPreviewAnswer | None = None
    compliance_audit: ComplianceAuditSummary | None = None
    model_id: str = "deterministic"
    repaired: bool = False
    regenerated: int = 0


def _register_numbers(obj: Any, allowed: set[float]) -> None:
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        val = float(obj)
        if math.isfinite(val):
            allowed.add(val)
            allowed.add(round(val, 1))
            allowed.add(float(round(val)))
    elif isinstance(obj, str):
        if _ISO_DATE_STR_RE.match(obj.strip()):
            return
    elif isinstance(obj, list):
        for item in obj:
            _register_numbers(item, allowed)
    elif isinstance(obj, Mapping):
        for v in obj.values():
            _register_numbers(v, allowed)


def _safe_int(raw: Any, default: int, *, lo: int = 7, hi: int = 365) -> int:
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, val))


def _metric_display_label(catalog: Catalog, metric_id: str, language: str) -> str:
    if metric_id not in catalog:
        return metric_id
    m = catalog.get(metric_id)
    return (m.label_es if language == "es" else m.label_en) or metric_id


__all__ = [
    "_ISO_DATE_STR_RE",
    "AssistantResult",
    "ToolTrace",
    "_metric_display_label",
    "_register_numbers",
    "_safe_int",
]
