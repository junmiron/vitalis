"""Observational association screening (lagged Spearman + partial + BH-FDR).

Fixes over v1:
- `_p_from_rho` returns 1.0 (never 0.0!) when `n_eff < 4` or non-finite `rho`.
- Correct Bartlett/Quenouille effective-N formula: `n_eff = n / ((1 + rho_a * rho_b) / (1 - rho_a * rho_b))`,
  capped at `n`.
- Reindexes daily pairs onto a complete calendar-day DatetimeIndex before lag shifting so a lag of
  `k` always equals `k` calendar days rather than `k` non-missing rows.
- Every output is strictly observational; never implies causation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy import stats

PIPELINE_VERSION = "corr-2.0"

DEFAULT_PAIRS: tuple[tuple[str, str], ...] = (
    ("sleep.duration_total", "hrv.rmssd"),
    ("sleep.duration_total", "hr.resting"),
    ("steps.total", "hrv.rmssd"),
    ("steps.total", "hr.resting"),
    ("steps.total", "sleep.duration_total"),
    ("mvpa.minutes", "hrv.rmssd"),
    ("energy.active.kcal", "sleep.duration_total"),
    ("weight.kg", "hr.resting"),
    ("body.fat.pct", "vo2max.est"),
    ("hr.resting", "hrv.rmssd"),
)

MIN_OVERLAP_DAYS = 21
MIN_ABS_RHO = 0.25
MAX_Q_VALUE = 0.10


@dataclass(slots=True)
class CorrelationFinding:
    a_metric: str
    b_metric: str
    lag_days: int
    rho: float
    rho_partial: float | None
    p_value: float
    q_value: float | None = None
    n_days: int = 0
    stability: str = "tentative"
    method: str = "spearman"
    confounders_adj: list[str] = field(default_factory=list)


def align_calendar_grid(a: pd.DataFrame, b: pd.DataFrame) -> tuple[pd.Series, pd.Series] | None:
    """Align two daily frames onto one continuous calendar-day grid (missing days stay NaN)."""
    if a is None or b is None or a.empty or b.empty:
        return None
    sa = _daily(a).set_index("day")["value"]
    sb = _daily(b).set_index("day")["value"]
    start = max(sa.index.min(), sb.index.min())
    end = min(sa.index.max(), sb.index.max())
    if start > end:
        return None
    grid = pd.date_range(start, end, freq="D", tz="UTC")
    ga = sa.reindex(grid)
    gb = sb.reindex(grid)
    overlap = int((ga.notna() & gb.notna()).sum())
    if overlap < MIN_OVERLAP_DAYS:
        return None
    return ga, gb


def spearman(a: np.ndarray | pd.Series, b: np.ndarray | pd.Series) -> tuple[float, float]:
    av = np.asarray(a, dtype=float)
    bv = np.asarray(b, dtype=float)
    keep = np.isfinite(av) & np.isfinite(bv)
    av, bv = av[keep], bv[keep]
    if av.size < 4 or np.std(av) == 0 or np.std(bv) == 0:
        return (float("nan"), 1.0)
    rho, p = stats.spearmanr(av, bv)
    if not np.isfinite(rho):
        return (float("nan"), 1.0)
    return (float(rho), float(p))


def effective_n(n: int, rho_a: float, rho_b: float) -> float:
    """Bartlett / Quenouille correction for two AR(1)-correlated series, bounded to [3, n]."""
    if n < 4:
        return float(max(n, 1))
    prod = float(np.clip(rho_a * rho_b, -0.98, 0.98))
    denom = max(1e-6, (1.0 + prod) / (1.0 - prod))
    return float(min(float(n), max(3.0, n / denom)))


def acf1(x: np.ndarray) -> float:
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    if x.size < 4:
        return 0.0
    x = x - np.mean(x)
    denom = float(np.dot(x, x))
    if denom == 0:
        return 0.0
    return float(np.clip(np.dot(x[1:], x[:-1]) / denom, -0.99, 0.99))


def _p_from_rho(rho: float, n_eff: float) -> float:
    if not np.isfinite(rho) or n_eff < 4.0:
        return 1.0
    if abs(rho) >= 0.999999:
        return 0.0
    z = math.atanh(rho) * math.sqrt(max(n_eff - 3.0, 1.0))
    return float(2 * stats.norm.sf(abs(z)))


def best_lag(a: pd.Series, b: pd.Series, *, max_lag: int = 14) -> tuple[int, float]:
    """Calendar-day cross-correlation over +-max_lag days (positive lag => a leads b)."""
    best_lag_days, best_rho = 0, float("nan")
    for lag in range(-max_lag, max_lag + 1):
        shifted_b = b.shift(-lag)
        keep = a.notna() & shifted_b.notna()
        if int(keep.sum()) < MIN_OVERLAP_DAYS:
            continue
        rho, _ = spearman(a[keep], shifted_b[keep])
        if np.isfinite(rho) and (not np.isfinite(best_rho) or abs(rho) > abs(best_rho)):
            best_rho, best_lag_days = rho, lag
    return best_lag_days, float(best_rho)


def residualise(y: np.ndarray, z: np.ndarray | None) -> np.ndarray:
    y = np.asarray(y, dtype=float)
    if z is None or (hasattr(z, "size") and z.size == 0):
        return y - np.nanmean(y)
    z = np.atleast_2d(np.asarray(z, dtype=float))
    if z.shape[0] != y.size and z.shape[1] == y.size:
        z = z.T
    x = np.column_stack([np.ones(y.size), z])
    mask = np.isfinite(y) & np.isfinite(x).all(axis=1)
    if mask.sum() < x.shape[1] + 3:
        return y - np.nanmean(y)
    beta, *_ = np.linalg.lstsq(x[mask], y[mask], rcond=None)
    resid = y - x @ beta
    resid[~mask] = np.nan
    return resid


def partial_correlation(
    a: pd.Series, b: pd.Series, confounders: pd.DataFrame | None = None
) -> tuple[float, float]:
    zmat = None
    if confounders is not None and not confounders.empty:
        frame = pd.concat([a.to_frame("a"), b.to_frame("b"), confounders], axis=1).dropna()
        if frame.shape[0] >= MIN_OVERLAP_DAYS:
            a = frame["a"]
            b = frame["b"]
            zmat = frame.drop(columns=["a", "b"]).to_numpy(dtype=float)
    ra = residualise(a.to_numpy(dtype=float), zmat)
    rb = residualise(b.to_numpy(dtype=float), zmat)
    keep = np.isfinite(ra) & np.isfinite(rb)
    return spearman(ra[keep], rb[keep])


def benjamini_hochberg(p_values: list[float]) -> list[float]:
    n = len(p_values)
    if n == 0:
        return []
    order = np.argsort(np.asarray(p_values, dtype=float))
    q = np.empty(n, dtype=float)
    prev = 1.0
    for rank_from_end in range(n, 0, -1):
        idx = order[rank_from_end - 1]
        val = min(prev, p_values[idx] * n / rank_from_end)
        q[idx] = min(1.0, max(0.0, val))
        prev = val
    return list(q)


def split_half_stability(a: pd.Series, b: pd.Series, *, min_half: int = 12) -> bool:
    n = a.size
    if n < 2 * min_half:
        return False
    mid = n // 2
    r1, _ = spearman(a.iloc[:mid], b.iloc[:mid])
    r2, _ = spearman(a.iloc[mid:], b.iloc[mid:])
    return bool(
        np.isfinite(r1) and np.isfinite(r2) and (r1 * r2 > 0) and min(abs(r1), abs(r2)) >= 0.15
    )


def screen_pair(
    a_metric: str,
    b_metric: str,
    a: pd.DataFrame,
    b: pd.DataFrame,
    *,
    confounders: pd.DataFrame | None = None,
    max_lag: int = 14,
) -> CorrelationFinding | None:
    aligned = align_calendar_grid(a, b)
    if aligned is None:
        return None
    sa, sb = aligned
    lag, rho0 = best_lag(sa, sb, max_lag=max_lag)
    if not np.isfinite(rho0):
        return None

    shifted_b = sb.shift(-lag)
    frame = pd.DataFrame({"a": sa, "b": shifted_b})
    cov_cols: list[str] = []
    if confounders is not None and not confounders.empty:
        cov = confounders.reindex(sa.index).apply(pd.to_numeric, errors="coerce")
        cov_cols = [str(c) for c in cov.columns if c not in {a_metric, b_metric}]
        for col in cov_cols:
            frame[col] = cov[col]
    frame = frame.dropna()
    if frame.shape[0] < MIN_OVERLAP_DAYS:
        return None

    xa = frame["a"].to_numpy(dtype=float)
    xb = frame["b"].to_numpy(dtype=float)
    cov_df = frame[cov_cols] if cov_cols else None
    rho_partial, _ = partial_correlation(frame["a"], frame["b"], cov_df)
    n_eff = effective_n(int(frame.shape[0]), acf1(xa), acf1(xb))
    rho_report = rho_partial if np.isfinite(rho_partial) else rho0
    p_value = _p_from_rho(rho_report, n_eff)
    stability = "stable" if split_half_stability(frame["a"], frame["b"]) else "tentative"
    return CorrelationFinding(
        a_metric=a_metric,
        b_metric=b_metric,
        lag_days=int(lag),
        rho=float(rho_report),
        rho_partial=None if not np.isfinite(rho_partial) else float(rho_partial),
        p_value=float(p_value),
        n_days=int(frame.shape[0]),
        stability=stability,
        method="spearman_partial" if cov_cols else "spearman",
        confounders_adj=cov_cols,
    )


def screen_matrix(
    daily: dict[str, pd.DataFrame],
    pairs: list[tuple[str, str]],
    *,
    confounders_by_metric: dict[str, pd.DataFrame] | None = None,
    max_lag: int = 14,
    min_abs_rho: float = MIN_ABS_RHO,
    max_q: float = MAX_Q_VALUE,
) -> list[CorrelationFinding]:
    raw: list[CorrelationFinding] = []
    for a_metric, b_metric in pairs:
        if a_metric not in daily or b_metric not in daily:
            continue
        found = screen_pair(
            a_metric,
            b_metric,
            daily[a_metric],
            daily[b_metric],
            confounders=None
            if confounders_by_metric is None
            else confounders_by_metric.get(a_metric),
            max_lag=max_lag,
        )
        if found is not None:
            raw.append(found)
    if not raw:
        return []
    q_values = benjamini_hochberg([f.p_value for f in raw])
    for finding, q in zip(raw, q_values, strict=True):
        finding.q_value = q
    return [
        f for f in raw if f.q_value is not None and f.q_value < max_q and abs(f.rho) >= min_abs_rho
    ]


def _daily(series: pd.DataFrame) -> pd.DataFrame:
    df = series.copy()
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df = df.dropna(subset=["ts", "value"])
    df = df[np.isfinite(df["value"])]
    return (
        df.sort_values("ts")
        .groupby(df["ts"].dt.normalize(), as_index=False)["value"]
        .median()
        .rename(columns={"ts": "day"})
    )


__all__ = [
    "DEFAULT_PAIRS",
    "PIPELINE_VERSION",
    "CorrelationFinding",
    "acf1",
    "align_calendar_grid",
    "benjamini_hochberg",
    "best_lag",
    "effective_n",
    "partial_correlation",
    "screen_matrix",
    "screen_pair",
    "spearman",
    "split_half_stability",
]
