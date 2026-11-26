"""Period-over-period comparisons, weekday/monthly distributions, and change-point segment stats.

Strictly descriptive non-parametric summaries (Hodges-Lehmann shift, Mann-Whitney U, Cliff's delta).
Fixes v1 `experiments.py` bugs: no `adverse` sign flipping and slices adjacent change-point bounds.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd
from scipy import stats

from .changepoints import ChangePoint
from .trends import theil_sen_slope


@dataclass(slots=True)
class PeriodComparison:
    metric_id: str
    period_a_start: date
    period_a_end: date
    period_b_start: date
    period_b_end: date
    n_a: int
    n_b: int
    median_a: float | None
    median_b: float | None
    iqr_a: float | None
    iqr_b: float | None
    mean_a: float | None
    mean_b: float | None
    hodges_lehmann_shift: float | None  # median(B_j - A_i)
    mann_whitney_p: float | None
    cliffs_delta: float | None


@dataclass(slots=True)
class SegmentComparison:
    metric_id: str
    change_point_date: date
    pre_days: int
    post_days: int
    pre_mean: float
    post_mean: float
    delta: float
    pre_slope_30d: float
    post_slope_30d: float
    slope_shift_30d: float
    effect_size: float | None


def _daily_df(series: pd.DataFrame) -> pd.DataFrame:
    if series is None or series.empty:
        return pd.DataFrame(columns=["day", "value"])
    df = series.copy()
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df = df.dropna(subset=["ts", "value"])
    df = df[np.isfinite(df["value"])]
    if df.empty:
        return pd.DataFrame(columns=["day", "value"])
    df["day"] = df["ts"].dt.normalize()
    return (
        df.groupby("day", as_index=False)["value"]
        .median()
        .sort_values("day")
        .reset_index(drop=True)
    )


def compare_periods(
    series: pd.DataFrame,
    metric_id: str,
    *,
    period_a_start: date,
    period_a_end: date,
    period_b_start: date,
    period_b_end: date,
) -> PeriodComparison:
    df = _daily_df(series)
    if df.empty:
        return PeriodComparison(
            metric_id,
            period_a_start,
            period_a_end,
            period_b_start,
            period_b_end,
            0,
            0,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
        )
    days = df["day"].dt.date
    a = df.loc[(days >= period_a_start) & (days <= period_a_end), "value"].to_numpy(dtype=float)
    b = df.loc[(days >= period_b_start) & (days <= period_b_end), "value"].to_numpy(dtype=float)

    def _stats(arr: np.ndarray) -> tuple[float | None, float | None, float | None]:
        if arr.size == 0:
            return None, None, None
        q75, q25 = np.percentile(arr, [75, 25])
        return float(np.median(arr)), float(q75 - q25), float(np.mean(arr))

    med_a, iqr_a, mean_a = _stats(a)
    med_b, iqr_b, mean_b = _stats(b)

    hl_shift: float | None = None
    mw_p: float | None = None
    cliff: float | None = None
    if a.size >= 3 and b.size >= 3:
        # Hodges-Lehmann two-sample location shift: median(b_j - a_i)
        diffs = (b[:, None] - a[None, :]).ravel()
        hl_shift = float(np.median(diffs))
        gt = float((b[:, None] > a[None, :]).sum())
        lt = float((b[:, None] < a[None, :]).sum())
        cliff = (gt - lt) / float(a.size * b.size)
        try:
            _, p_val = stats.mannwhitneyu(b, a, alternative="two-sided")
            if math.isfinite(float(p_val)):
                mw_p = float(p_val)
        except ValueError:
            mw_p = None

    return PeriodComparison(
        metric_id=metric_id,
        period_a_start=period_a_start,
        period_a_end=period_a_end,
        period_b_start=period_b_start,
        period_b_end=period_b_end,
        n_a=int(a.size),
        n_b=int(b.size),
        median_a=med_a,
        median_b=med_b,
        iqr_a=iqr_a,
        iqr_b=iqr_b,
        mean_a=mean_a,
        mean_b=mean_b,
        hodges_lehmann_shift=hl_shift,
        mann_whitney_p=mw_p,
        cliffs_delta=cliff,
    )


def weekday_profile(series: pd.DataFrame) -> list[dict[str, object]]:
    df = _daily_df(series)
    if df.empty:
        return []
    names = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    df["dow"] = df["day"].dt.dayofweek
    rows: list[dict[str, object]] = []
    for dow in range(7):
        vals = df.loc[df["dow"] == dow, "value"].to_numpy(dtype=float)
        if vals.size == 0:
            continue
        q75, q25 = np.percentile(vals, [75, 25])
        rows.append(
            {
                "weekday_index": dow,
                "weekday": names[dow],
                "count": int(vals.size),
                "median": round(float(np.median(vals)), 3),
                "iqr": round(float(q75 - q25), 3),
                "mean": round(float(np.mean(vals)), 3),
            }
        )
    return rows


def segment_comparisons(
    series: pd.DataFrame, metric_id: str, change_points: list[ChangePoint]
) -> list[SegmentComparison]:
    """Compare adjacent pre/post segments around each detected change point."""
    df = _daily_df(series)
    if df.empty or not change_points:
        return []
    ordered_cps = sorted((cp for cp in change_points if cp.date is not None), key=lambda c: c.date)  # type: ignore[arg-type]
    if not ordered_cps:
        return []

    out: list[SegmentComparison] = []
    for idx, cp in enumerate(ordered_cps):
        cp_day = cp.date.normalize()  # type: ignore[union-attr]
        prev_bound = ordered_cps[idx - 1].date.normalize() if idx > 0 else df["day"].min()  # type: ignore[union-attr]
        next_bound = (
            ordered_cps[idx + 1].date.normalize()
            if idx + 1 < len(ordered_cps)
            else df["day"].max() + pd.Timedelta(days=1)  # type: ignore[union-attr]
        )
        pre_df = df[(df["day"] >= prev_bound) & (df["day"] < cp_day)]
        post_df = df[(df["day"] >= cp_day) & (df["day"] < next_bound)]
        if pre_df.shape[0] < 5 or post_df.shape[0] < 5:
            continue

        def _slope30(sub: pd.DataFrame) -> float:
            x = (sub["day"] - sub["day"].iloc[0]).dt.total_seconds().to_numpy(dtype=float) / 86400.0
            y = sub["value"].to_numpy(dtype=float)
            s = theil_sen_slope(y, x)
            return float(s * 30.0) if np.isfinite(s) else 0.0

        pre_s = _slope30(pre_df)
        post_s = _slope30(post_df)
        out.append(
            SegmentComparison(
                metric_id=metric_id,
                change_point_date=cp_day.date(),
                pre_days=int(pre_df.shape[0]),
                post_days=int(post_df.shape[0]),
                pre_mean=float(pre_df["value"].mean()),
                post_mean=float(post_df["value"].mean()),
                delta=float(post_df["value"].mean() - pre_df["value"].mean()),
                pre_slope_30d=pre_s,
                post_slope_30d=post_s,
                slope_shift_30d=post_s - pre_s,
                effect_size=cp.effect_size,
            )
        )
    return out


__all__ = [
    "PeriodComparison",
    "SegmentComparison",
    "compare_periods",
    "segment_comparisons",
    "weekday_profile",
]
