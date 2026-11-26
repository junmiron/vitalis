"""Descriptive trend estimation (strictly non-clinical, neutral statistical verdicts).

Fixes over v1:
- Regresses over elapsed calendar days `(day - day[0]).days` rather than ordinal row indices,
  preventing 2-3x slope inflation on gapped series.
- Implements Hamed & Rao (1998) autocorrelation-corrected Mann-Kendall variance inflation.
- Replaces clinical `improving_meaningful`/`declining_meaningful` verdicts and `direction_of_good`
  with purely descriptive `increasing_notable | decreasing_notable | stable | small_drift | insufficient_data`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy import stats

PIPELINE_VERSION = "trend-2.0"

VERDICTS = (
    "increasing_notable",
    "decreasing_notable",
    "stable",
    "small_drift",
    "insufficient_data",
)

MIN_COVERAGE = 0.40
ALPHA = 0.05


@dataclass(slots=True)
class TrendResult:
    metric_id: str
    window_days: int
    n_points: int
    coverage: float
    slope_per_30d: float | None
    ci_low: float | None
    ci_high: float | None
    mk_stat: float | None
    mk_pvalue: float | None
    mk_tau: float | None
    verdict: str
    pct_change: float | None = None
    fitted_start: float | None = None
    fitted_end: float | None = None
    disagreement: float | None = None
    flags: list[str] = field(default_factory=list)


def theil_sen_slope(y: np.ndarray, x: np.ndarray | None = None) -> float:
    """Median-of-pairwise-slopes estimator (29% breakdown point)."""
    y = np.asarray(y, dtype=float)
    if y.size < 3:
        return float("nan")
    x = np.arange(y.size, dtype=float) if x is None else np.asarray(x, dtype=float)
    dx = x[None, :] - x[:, None]
    dy = y[None, :] - y[:, None]
    with np.errstate(divide="ignore", invalid="ignore"):
        slopes = np.where(dx != 0, dy / dx, np.nan)
    iu = np.triu_indices(y.size, k=1)
    vals = slopes[iu]
    vals = vals[np.isfinite(vals)]
    if vals.size == 0:
        return float("nan")
    return float(np.median(vals))


def moving_block_bootstrap_ci(
    y: np.ndarray,
    x: np.ndarray | None = None,
    *,
    block: int = 7,
    n_boot: int = 400,
    alpha: float = ALPHA,
    seed: int = 1234,
) -> tuple[float, float]:
    """95% CI for Theil-Sen slope via moving-block bootstrap of residuals on calendar x."""
    y = np.asarray(y, dtype=float)
    n = y.size
    if n < max(8, 2 * block):
        return (float("nan"), float("nan"))
    rng = np.random.default_rng(seed)
    x_arr = np.arange(n, dtype=float) if x is None else np.asarray(x, dtype=float)
    slope = theil_sen_slope(y, x_arr)
    if not np.isfinite(slope):
        return (float("nan"), float("nan"))
    intercept = float(np.median(y) - slope * np.median(x_arr))
    fitted = intercept + slope * x_arr
    resid = y - fitted
    n_blocks = int(math.ceil(n / block))
    starts = rng.integers(0, max(1, n - block + 1), size=(n_boot, n_blocks))
    slopes = np.empty(n_boot, dtype=float)
    for b in range(n_boot):
        idx = (starts[b][:, None] + np.arange(block)[None, :]).ravel()[:n]
        y_star = fitted + resid[idx]
        slopes[b] = theil_sen_slope(y_star, x_arr)
    lo, hi = np.nanpercentile(slopes, [100 * alpha / 2, 100 * (1 - alpha / 2)])
    return (float(lo), float(hi))


def mann_kendall_hamed_rao(y: np.ndarray) -> tuple[float, float, float]:
    """Mann-Kendall S, Hamed-Rao (1998) autocorrelation-corrected p-value, and Kendall tau."""
    y = np.asarray(y, dtype=float)
    n = y.size
    if n < 4:
        return (0.0, 1.0, 0.0)
    diff = y[None, :] - y[:, None]
    iu = np.triu_indices(n, k=1)
    sgn = np.sign(diff[iu])
    s = float(sgn.sum())
    _, counts = np.unique(y, return_counts=True)
    ties = int(sum(t * (t - 1) * (2 * t + 5) for t in counts if t > 1))
    var_s = (n * (n - 1) * (2 * n + 5) - ties) / 18.0
    if var_s <= 0:
        return (s, 1.0, 0.0)

    # Hamed & Rao (1998) variance inflation factor over detrended ranks
    x = np.arange(n, dtype=float)
    slope = theil_sen_slope(y, x)
    detrended = y - (slope * x if np.isfinite(slope) else 0.0)
    ranks = stats.rankdata(detrended)
    r_centered = ranks - np.mean(ranks)
    denom = float(np.dot(r_centered, r_centered))
    n_ns_factor = 1.0
    if denom > 0 and n >= 8:
        max_lag = min(n - 3, max(1, int(n // 3)))
        acc = 0.0
        for lag in range(1, max_lag + 1):
            acf_lag = float(np.dot(r_centered[:-lag], r_centered[lag:]) / denom)
            # Include significant positive/negative serial correlation smoothly
            if abs(acf_lag) > 1.96 / math.sqrt(n):
                acc += (n - lag) * (n - lag - 1) * (n - lag - 2) * acf_lag
        n_ns_factor = max(1.0, 1.0 + (2.0 / (n * (n - 1) * (n - 2))) * acc)

    var_mod = var_s * n_ns_factor
    z = (s - 1) / math.sqrt(var_mod) if s > 0 else ((s + 1) / math.sqrt(var_mod) if s < 0 else 0.0)
    p = float(2 * stats.norm.sf(abs(z)))
    n_pairs = n * (n - 1) / 2
    tau = float(s / n_pairs) if n_pairs else 0.0
    return (s, min(p, 1.0), tau)


def classify_verdict(
    *,
    slope_per_30d: float,
    ci_low: float,
    ci_high: float,
    p_value: float,
    notable_delta_abs: float,
    coverage: float,
    window_days: int = 90,
) -> str:
    """Strictly neutral descriptive trend verdict."""
    if coverage < MIN_COVERAGE or not np.isfinite(slope_per_30d):
        return "insufficient_data"
    to_window = float(window_days) / 30.0
    win_lo = min(ci_low, ci_high) * to_window
    win_hi = max(ci_low, ci_high) * to_window
    threshold = abs(notable_delta_abs)

    if win_lo > threshold and p_value < ALPHA:
        return "increasing_notable"
    if win_hi < -threshold and p_value < ALPHA:
        return "decreasing_notable"
    if win_lo <= 0 <= win_hi:
        return "stable"
    return "small_drift"


def compute_trend(
    series: pd.DataFrame,
    metric_id: str,
    *,
    window_days: int = 90,
    expected_days_per_window: float | None = None,
    seed: int = 1234,
) -> TrendResult:
    df = _prepare(series, window_days)
    expected = int(expected_days_per_window or window_days)
    coverage = float(df.shape[0] / expected) if expected else 0.0
    y = df["value"].to_numpy(dtype=float)

    if df.shape[0] < max(7, int(0.25 * expected)) or coverage < MIN_COVERAGE:
        return TrendResult(
            metric_id=metric_id,
            window_days=window_days,
            n_points=int(df.shape[0]),
            coverage=min(coverage, 1.0),
            slope_per_30d=None,
            ci_low=None,
            ci_high=None,
            mk_stat=None,
            mk_pvalue=None,
            mk_tau=None,
            verdict="insufficient_data",
        )

    x = (df["day"] - df["day"].iloc[0]).dt.total_seconds().to_numpy(dtype=float) / 86400.0
    slope_day = theil_sen_slope(y, x)
    ci_lo_day, ci_hi_day = moving_block_bootstrap_ci(y, x, seed=seed)
    s, p, tau = mann_kendall_hamed_rao(y)

    intercept = float(np.median(y) - slope_day * np.median(x))
    span_days = float(x[-1] - x[0]) if x.size > 1 else 0.0
    fitted_start = intercept
    fitted_end = intercept + slope_day * span_days
    pct_change = None
    if abs(fitted_start) > 1e-9:
        pct_change = float((fitted_end - fitted_start) / abs(fitted_start) * 100.0)

    ols = stats.linregress(x, y) if np.ptp(x) > 0 else None
    disagreement = None
    flags: list[str] = []
    if ols is not None and slope_day != 0 and np.isfinite(ols.slope):
        disagreement = float(abs(ols.slope - slope_day) / max(abs(slope_day), 1e-9))
        if disagreement > 0.30:
            flags.append("unstable_fit")

    # Data-driven notable change threshold: 0.25 * IQR (keeps unit-scale proportional without clinical MCID)
    q75, q25 = np.nanpercentile(y, [75, 25])
    notable_delta = max(0.25 * float(q75 - q25), 1e-6)

    scale = 30.0
    verdict = classify_verdict(
        slope_per_30d=slope_day * scale,
        ci_low=ci_lo_day * scale,
        ci_high=ci_hi_day * scale,
        p_value=p,
        notable_delta_abs=notable_delta,
        coverage=coverage,
        window_days=window_days,
    )
    if "unstable_fit" in flags and verdict in {"increasing_notable", "decreasing_notable"}:
        verdict = "small_drift"

    return TrendResult(
        metric_id=metric_id,
        window_days=window_days,
        n_points=int(df.shape[0]),
        coverage=min(coverage, 1.0),
        slope_per_30d=float(slope_day * scale),
        ci_low=None if not np.isfinite(ci_lo_day) else float(ci_lo_day * scale),
        ci_high=None if not np.isfinite(ci_hi_day) else float(ci_hi_day * scale),
        mk_stat=s,
        mk_pvalue=p,
        mk_tau=tau,
        verdict=verdict,
        pct_change=pct_change,
        fitted_start=float(fitted_start),
        fitted_end=float(fitted_end),
        disagreement=disagreement,
        flags=flags,
    )


def _prepare(series: pd.DataFrame, window_days: int) -> pd.DataFrame:
    if series.empty:
        return series.assign(day=pd.Series(dtype="datetime64[ns, UTC]"))
    df = series.copy()
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df = df.dropna(subset=["ts", "value"])
    df = df[np.isfinite(df["value"])]
    if df.empty:
        return df.assign(day=pd.Series(dtype="datetime64[ns, UTC]"))
    df = df.sort_values("ts")
    cutoff = df["ts"].max() - pd.Timedelta(days=window_days - 1)
    df = df[df["ts"] >= cutoff]
    df["day"] = df["ts"].dt.normalize()
    df = df.groupby("day", as_index=False)["value"].median()
    return df.sort_values("day").reset_index(drop=True)


__all__ = [
    "PIPELINE_VERSION",
    "VERDICTS",
    "TrendResult",
    "classify_verdict",
    "compute_trend",
    "mann_kendall_hamed_rao",
    "moving_block_bootstrap_ci",
    "theil_sen_slope",
]
