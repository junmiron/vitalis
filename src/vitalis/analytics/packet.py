"""EvidencePacket v2.0 — analytics <-> language boundary (strictly non-medical, descriptive).

Contains zero clinical scores, zero health-age estimates, and zero triage alerts.
Every number permitted in AI prose comes strictly from `allowed_numbers()` + `structural_numbers()`.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from datetime import UTC, date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .changepoints import ChangePoint
from .correlations import CorrelationFinding
from .outliers import OutlierEvent
from .quality import MetricQuality
from .trends import TrendResult

PACKET_SCHEMA_VERSION = "2.0"
FindingType = Literal[
    "trend", "change_point", "outlier", "multivariate_shift", "correlation", "lab"
]


class Window(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    from_: date = Field(alias="from")
    to: date


class MetricStatSummary(BaseModel):
    metric_id: str
    n_days: int
    coverage: float
    median: float | None = None
    iqr: float | None = None
    min_val: float | None = None
    max_val: float | None = None
    latest: float | None = None


class Finding(BaseModel):
    id: str
    type: FindingType
    metric_id: str | None = None
    # trend
    slope_per_30d: float | None = None
    ci95: tuple[float, float] | None = None
    mk_pvalue: float | None = None
    mk_stat: float | None = None
    mk_tau: float | None = None
    n_points: int | None = None
    verdict: str | None = None
    pct_change: float | None = None
    coverage: float | None = None
    flags: list[str] = Field(default_factory=list)
    # change point
    cp_date: date | None = None
    pre_mean: float | None = None
    post_mean: float | None = None
    delta: float | None = None
    effect_size: float | None = None
    shape: str | None = None
    # outlier / multivariate shift
    day: date | None = None
    magnitude: str | None = None
    method: str | None = None
    z_or_score: float | None = None
    persisted_days: int | None = None
    direction: str | None = None
    value: float | None = None
    baseline_median: float | None = None
    # correlation (strictly observational)
    a: str | None = None
    b: str | None = None
    lag_days: int | None = None
    rho_partial: float | None = None
    q_value: float | None = None
    n_days: int | None = None
    stability: str | None = None
    confounders_adj: list[str] = Field(default_factory=list)
    # lab record metadata (report-printed bounds verbatim)
    unit: str | None = None
    ref_low: float | None = None
    ref_high: float | None = None
    reported_at: date | None = None


class EvidencePacket(BaseModel):
    """Versioned descriptive analytics packet consumed by the optional local LLM layer."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = PACKET_SCHEMA_VERSION
    packet_id: str
    created_at: datetime
    window: Window
    coverage: dict[str, float] = Field(default_factory=dict)
    summary_stats: list[MetricStatSummary] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    meta: dict[str, Any] = Field(default_factory=dict)

    def to_json(self, *, indent: int | None = 2) -> str:
        return self.model_dump_json(indent=indent, exclude_none=True, by_alias=True)

    @classmethod
    def from_json(cls, raw: str) -> EvidencePacket:
        return cls.model_validate(json.loads(raw))

    def allowed_numbers(self) -> set[float]:
        """Every finite number the summary/assistant may state from this packet."""
        numbers: set[float] = set()
        _collect_numbers(self.model_dump(mode="json", by_alias=True), numbers)
        derived: set[float] = set()
        for n in list(numbers):
            if not isinstance(n, (int, float)) or not math.isfinite(float(n)):
                continue
            val = float(n)
            derived.add(round(val, 1))
            derived.add(round(val))
            # Coverage and other fractions are reported as percentages in prose. Only
            # derive percentages for values in [0, 1] so negative measurements cannot
            # manufacture unrelated numbers.
            if 0.0 < val <= 1.0:
                derived.add(round(val * 100.0, 1))
        return {
            float(n)
            for n in (numbers | derived)
            if isinstance(n, (int, float)) and math.isfinite(float(n))
        }

    def structural_numbers(self) -> set[float]:
        days = (self.window.to - self.window.from_).days + 1
        return {float(days), float(self.window.from_.year), float(self.window.to.year)}


def _collect_numbers(obj: Any, out: set[float]) -> None:
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        if math.isfinite(float(obj)):
            out.add(float(obj))
    elif isinstance(obj, list):
        for item in obj:
            _collect_numbers(item, out)
    elif isinstance(obj, Mapping):
        for v in obj.values():
            _collect_numbers(v, out)


def _round(value: float | None, digits: int = 3) -> float | None:
    if value is None or not math.isfinite(float(value)):
        return None
    return round(float(value), digits)


def build_packet(
    *,
    subject_id: str,
    as_of_day: date,
    window_days: int = 90,
    coverage: dict[str, float] | None = None,
    summary_stats: list[MetricStatSummary] | None = None,
    trends: list[tuple[str, TrendResult]] | None = None,
    change_points: list[tuple[str, ChangePoint]] | None = None,
    outliers: list[OutlierEvent] | None = None,
    multivariate_shifts: list[dict[str, Any]] | None = None,
    correlations: list[CorrelationFinding] | None = None,
    lab_rows: list[dict[str, Any]] | None = None,
    quality_rows: list[MetricQuality] | None = None,
    pipeline_versions: dict[str, str] | None = None,
    inputs_hash: str = "",
    language: str = "en",
) -> EvidencePacket:
    from datetime import timedelta

    findings: list[Finding] = []
    counter = 0

    def next_id(prefix: str) -> str:
        nonlocal counter
        counter += 1
        return f"{prefix}{counter}"

    for metric_id, tr in trends or []:
        ci95: tuple[float, float] | None = None
        if tr.ci_low is not None and tr.ci_high is not None:
            r_lo, r_hi = _round(tr.ci_low), _round(tr.ci_high)
            if r_lo is not None and r_hi is not None:
                ci95 = (r_lo, r_hi)
        findings.append(
            Finding(
                id=next_id("f"),
                type="trend",
                metric_id=metric_id,
                slope_per_30d=_round(tr.slope_per_30d),
                ci95=ci95,
                mk_pvalue=_round(tr.mk_pvalue, 4),
                mk_stat=_round(tr.mk_stat, 4),
                mk_tau=_round(tr.mk_tau, 4),
                n_points=tr.n_points,
                verdict=tr.verdict,
                pct_change=_round(tr.pct_change, 1),
                coverage=_round(tr.coverage, 3),
                flags=list(tr.flags),
            )
        )

    for metric_id, cp in change_points or []:
        findings.append(
            Finding(
                id=next_id("f"),
                type="change_point",
                metric_id=metric_id,
                cp_date=None if cp.date is None else cp.date.date(),
                pre_mean=_round(cp.pre_mean),
                post_mean=_round(cp.post_mean),
                delta=_round(cp.delta),
                effect_size=_round(cp.effect_size),
                shape=cp.shape,
            )
        )

    for out in outliers or []:
        findings.append(
            Finding(
                id=next_id("f"),
                type="outlier",
                metric_id=out.metric_id,
                day=out.day.date(),
                magnitude=out.magnitude,
                method=out.method,
                z_or_score=_round(out.z_or_score, 2),
                persisted_days=out.persisted_days,
                direction=out.direction,
                value=_round(out.value),
                baseline_median=_round(out.baseline_median),
            )
        )

    for shift in multivariate_shifts or []:
        findings.append(
            Finding(
                id=next_id("f"),
                type="multivariate_shift",
                day=date.fromisoformat(str(shift["day"])),
                method="mahalanobis_ledoit_wolf",
                z_or_score=_round(float(shift["distance"]), 2),
                direction="multivariate_shift",
                confounders_adj=[str(m) for m in shift.get("metrics_included", [])],
            )
        )

    for corr in correlations or []:
        findings.append(
            Finding(
                id=next_id("f"),
                type="correlation",
                a=corr.a_metric,
                b=corr.b_metric,
                lag_days=corr.lag_days,
                rho_partial=_round(corr.rho_partial if corr.rho_partial is not None else corr.rho),
                q_value=_round(corr.q_value, 4),
                n_days=corr.n_days,
                stability=corr.stability,
                method=corr.method,
                confounders_adj=list(corr.confounders_adj),
            )
        )

    for lab in lab_rows or []:
        findings.append(
            Finding(
                id=next_id("f"),
                type="lab",
                metric_id=str(lab["metric_id"]),
                value=_round(float(lab["value"])),
                unit=str(lab["unit"]),
                ref_low=_round(lab.get("ref_low")),
                ref_high=_round(lab.get("ref_high")),
                reported_at=lab.get("reported_at"),
            )
        )

    return EvidencePacket(
        packet_id=f"ep_{as_of_day.isoformat()}_{subject_id}",
        created_at=datetime.now(UTC),
        window=Window(
            **{
                "from": as_of_day - timedelta(days=max(window_days - 1, 0)),
                "to": as_of_day,
            }
        ),
        coverage={k: round(float(v), 3) for k, v in (coverage or {}).items()},
        summary_stats=list(summary_stats or []),
        findings=findings,
        meta={
            "subject_id": subject_id,
            "language": language,
            "inputs_hash": inputs_hash,
            "pipeline_versions": pipeline_versions or {},
            "quality_count": len(quality_rows or []),
        },
    )


def narrative_input(packet: EvidencePacket, *, max_findings: int = 18) -> dict[str, Any]:
    """Build compact prompt payload + full numeric allow-list from `packet`."""
    raw = json.loads(packet.to_json(indent=None))
    findings = raw.get("findings") or []
    # Prioritize trends, changepoints, correlations, labs, and extreme/notable outliers
    if len(findings) > max_findings:
        priority = {
            "trend": 0,
            "change_point": 1,
            "correlation": 2,
            "lab": 3,
            "multivariate_shift": 4,
            "outlier": 5,
        }
        findings = sorted(
            findings, key=lambda f: (priority.get(f.get("type", ""), 9), f.get("id", ""))
        )[:max_findings]
    compact = {
        "packet_id": raw["packet_id"],
        "window": raw["window"],
        "coverage": raw.get("coverage", {}),
        "summary_stats": (raw.get("summary_stats") or [])[:16],
        "findings": findings,
    }
    evidence_ids = {str(f["id"]) for f in findings}
    return {
        "payload": compact,
        "allowed_numbers": packet.allowed_numbers(),
        "structural_numbers": packet.structural_numbers(),
        "evidence_ids": evidence_ids,
        "correlation_ids": {str(f["id"]) for f in findings if f.get("type") == "correlation"},
        "tentative_ids": {
            str(f["id"])
            for f in findings
            if f.get("stability") == "tentative"
            or "unstable_fit" in (f.get("flags") or [])
            or (isinstance(f.get("coverage"), (int, float)) and float(f["coverage"]) < 0.70)
        },
        "language": str(packet.meta.get("language") or "en"),
    }


__all__ = [
    "PACKET_SCHEMA_VERSION",
    "EvidencePacket",
    "Finding",
    "MetricStatSummary",
    "Window",
    "build_packet",
    "narrative_input",
]
