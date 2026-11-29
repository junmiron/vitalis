"""Exploratory analytics pipeline: DuckDB daily frames -> cached descriptive EvidencePacket."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from vitalis.canonical import Catalog, DuckDBStore

from .changepoints import PIPELINE_VERSION as CP_VERSION
from .changepoints import ChangePoint, detect_change_points
from .correlations import (
    DEFAULT_PAIRS,
    CorrelationFinding,
    screen_matrix,
)
from .correlations import (
    PIPELINE_VERSION as CORR_VERSION,
)
from .outliers import (
    PIPELINE_VERSION as OUTLIER_VERSION,
)
from .outliers import (
    OutlierEvent,
    detect_multivariate_shifts,
    detect_outliers,
)
from .packet import EvidencePacket, MetricStatSummary, build_packet
from .quality import MetricQuality, compute_quality_summary
from .trends import PIPELINE_VERSION as TREND_VERSION
from .trends import TrendResult, compute_trend


@dataclass(slots=True)
class AnalysisResult:
    packet: EvidencePacket
    trends: list[tuple[str, TrendResult]] = field(default_factory=list)
    change_points: list[tuple[str, ChangePoint]] = field(default_factory=list)
    outliers: list[OutlierEvent] = field(default_factory=list)
    multivariate_shifts: list[dict[str, object]] = field(default_factory=list)
    correlations: list[CorrelationFinding] = field(default_factory=list)
    quality: list[MetricQuality] = field(default_factory=list)
    from_cache: bool = False

    def summary(self) -> dict[str, int]:
        return {
            "metrics_analyzed": len(self.quality),
            "trends": len(self.trends),
            "change_points": len(self.change_points),
            "outliers": len(self.outliers),
            "multivariate_shifts": len(self.multivariate_shifts),
            "correlations": len(self.correlations),
        }


def _compute_inputs_hash(
    daily: dict[str, pd.DataFrame], labs: pd.DataFrame, as_of_day: date, window_days: int
) -> str:
    h = hashlib.sha256()
    h.update(f"{as_of_day.isoformat()}|{window_days}".encode())
    for mid in sorted(daily):
        df = daily[mid]
        h.update(mid.encode())
        for row in df[["ts", "value"]].itertuples(index=False):
            h.update(f"|{row.ts}|{repr(float(row.value))}".encode())
    if not labs.empty:
        for row in labs[["metric_id", "reported_at", "value"]].itertuples(index=False):
            h.update(f"|lab:{row.metric_id}:{row.reported_at}:{repr(float(row.value))}".encode())
    return h.hexdigest()[:24]


def run_analysis(
    store: DuckDBStore,
    catalog: Catalog,
    *,
    subject_id: str = "local",
    as_of_day: date | None = None,
    window_days: int = 90,
    language: str = "en",
    persist: bool = True,
    use_cache: bool = True,
) -> AnalysisResult:
    """Compute (or return cached) exploratory statistical analytics for `window_days`."""
    resolved_day = as_of_day or store.max_observation_day() or date.today()
    daily = store.daily_frames(as_of_day=resolved_day, window_days=window_days)
    labs = store.lab_series(as_of_day=resolved_day)
    inputs_hash = _compute_inputs_hash(daily, labs, resolved_day, window_days)

    if use_cache:
        snap = store.latest_analysis_snapshot(as_of_day=resolved_day, window_days=window_days)
        if snap is not None and snap["inputs_hash"] == inputs_hash:
            cached_packet = EvidencePacket.from_json(snap["packet_json"])
            return _hydrate_result_from_packet(cached_packet, daily, resolved_day, window_days)

    summary_stats: list[MetricStatSummary] = []
    trends: list[tuple[str, TrendResult]] = []
    change_points: list[tuple[str, ChangePoint]] = []
    outliers: list[OutlierEvent] = []

    for metric_id, df in sorted(daily.items()):
        if metric_id not in catalog or df.empty:
            continue
        vals = pd.to_numeric(df["value"], errors="coerce").dropna().to_numpy(dtype=float)
        vals = vals[np.isfinite(vals)]
        if vals.size == 0:
            continue
        q75, q25 = np.percentile(vals, [75, 25])
        cov = min(1.0, float(vals.size) / float(max(window_days, 1)))
        summary_stats.append(
            MetricStatSummary(
                metric_id=metric_id,
                n_days=int(vals.size),
                coverage=round(cov, 4),
                median=round(float(np.median(vals)), 3),
                iqr=round(float(q75 - q25), 3),
                min_val=round(float(np.min(vals)), 3),
                max_val=round(float(np.max(vals)), 3),
                latest=round(float(vals[-1]), 3),
            )
        )
        trends.append((metric_id, compute_trend(df, metric_id, window_days=window_days)))
        for cp in detect_change_points(df, metric_id):
            change_points.append((metric_id, cp))
        outliers.extend(detect_outliers(df, metric_id))

    mv_shifts = detect_multivariate_shifts(daily)
    correlations = screen_matrix(daily, list(DEFAULT_PAIRS))
    quality = compute_quality_summary(daily, as_of_day=resolved_day, window_days=window_days)
    coverage_map = {q.metric_id: q.coverage for q in quality}

    lab_rows: list[dict[str, object]] = []
    if not labs.empty:
        latest_labs = labs.sort_values("reported_at").groupby("metric_id", as_index=False).tail(1)
        for row in latest_labs.itertuples(index=False):
            lab_rows.append(
                {
                    "metric_id": row.metric_id,
                    "value": float(row.value),
                    "unit": row.unit,
                    "ref_low": None if pd.isna(row.ref_low) else float(row.ref_low),
                    "ref_high": None if pd.isna(row.ref_high) else float(row.ref_high),
                    "reported_at": pd.Timestamp(row.reported_at).date(),
                }
            )

    packet = build_packet(
        subject_id=subject_id,
        as_of_day=resolved_day,
        window_days=window_days,
        coverage=coverage_map,
        summary_stats=summary_stats,
        trends=trends,
        change_points=change_points,
        outliers=outliers,
        multivariate_shifts=mv_shifts,
        correlations=correlations,
        lab_rows=lab_rows,
        quality_rows=quality,
        pipeline_versions={
            "trend": TREND_VERSION,
            "changepoint": CP_VERSION,
            "outlier": OUTLIER_VERSION,
            "correlation": CORR_VERSION,
        },
        inputs_hash=inputs_hash,
        language=language,
    )
    if persist:
        store.save_analysis_snapshot(
            snapshot_id=f"{resolved_day.isoformat()}_{window_days}",
            as_of_day=resolved_day,
            window_days=window_days,
            inputs_hash=inputs_hash,
            packet_json=packet.to_json(indent=None),
        )
    return AnalysisResult(
        packet=packet,
        trends=trends,
        change_points=change_points,
        outliers=outliers,
        multivariate_shifts=mv_shifts,
        correlations=correlations,
        quality=quality,
        from_cache=False,
    )


def _hydrate_result_from_packet(
    packet: EvidencePacket,
    daily: dict[str, pd.DataFrame],
    as_of_day: date,
    window_days: int,
) -> AnalysisResult:
    trends: list[tuple[str, TrendResult]] = []
    change_points: list[tuple[str, ChangePoint]] = []
    outliers: list[OutlierEvent] = []
    mv_shifts: list[dict[str, object]] = []
    correlations: list[CorrelationFinding] = []
    for f in packet.findings:
        if f.type == "trend" and f.metric_id:
            trends.append(
                (
                    f.metric_id,
                    TrendResult(
                        metric_id=f.metric_id,
                        window_days=window_days,
                        n_points=int(f.n_points or 0),
                        coverage=float(f.coverage or 0.0),
                        slope_per_30d=f.slope_per_30d,
                        ci_low=f.ci95[0] if f.ci95 else None,
                        ci_high=f.ci95[1] if f.ci95 else None,
                        mk_stat=f.mk_stat,
                        mk_pvalue=f.mk_pvalue,
                        mk_tau=f.mk_tau,
                        verdict=f.verdict or "insufficient_data",
                        pct_change=f.pct_change,
                        flags=list(f.flags),
                    ),
                )
            )
        elif f.type == "change_point" and f.metric_id:
            change_points.append(
                (
                    f.metric_id,
                    ChangePoint(
                        index=0,
                        date=None if f.cp_date is None else pd.Timestamp(f.cp_date, tz="UTC"),
                        pre_mean=float(f.pre_mean or 0.0),
                        post_mean=float(f.post_mean or 0.0),
                        delta=float(f.delta or 0.0),
                        ci_low=float(f.delta or 0.0),
                        ci_high=float(f.delta or 0.0),
                        effect_size=f.effect_size,
                        shape=f.shape or "step",
                    ),
                )
            )
        elif f.type == "outlier" and f.metric_id and f.day:
            outliers.append(
                OutlierEvent(
                    metric_id=f.metric_id,
                    day=pd.Timestamp(f.day, tz="UTC"),
                    method=f.method or "robust_z",
                    magnitude=f.magnitude or "notable",
                    z_or_score=float(f.z_or_score or 0.0),
                    persisted_days=int(f.persisted_days or 1),
                    direction=f.direction or "above_baseline",
                    value=float(f.value or 0.0),
                    baseline_median=float(f.baseline_median or 0.0),
                )
            )
        elif f.type == "multivariate_shift" and f.day:
            mv_shifts.append(
                {
                    "day": f.day.isoformat(),
                    "distance": float(f.z_or_score or 0.0),
                    "metrics_included": list(f.confounders_adj),
                }
            )
        elif f.type == "correlation" and f.a and f.b:
            correlations.append(
                CorrelationFinding(
                    a_metric=f.a,
                    b_metric=f.b,
                    lag_days=int(f.lag_days or 0),
                    rho=float(f.rho_partial or 0.0),
                    rho_partial=f.rho_partial,
                    p_value=float(f.q_value or 1.0),
                    q_value=f.q_value,
                    n_days=int(f.n_days or 0),
                    stability=f.stability or "tentative",
                    method=f.method or "spearman",
                    confounders_adj=list(f.confounders_adj),
                )
            )
    quality = compute_quality_summary(daily, as_of_day=as_of_day, window_days=window_days)
    return AnalysisResult(
        packet=packet,
        trends=trends,
        change_points=change_points,
        outliers=outliers,
        multivariate_shifts=mv_shifts,
        correlations=correlations,
        quality=quality,
        from_cache=True,
    )


__all__ = ["AnalysisResult", "run_analysis"]
