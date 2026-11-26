"""Change-point detection via AR(1)-prewhitened optimal partitioning (non-clinical)."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

PIPELINE_VERSION = "changepoint-2.0"


@dataclass(slots=True)
class ChangePoint:
    index: int
    date: pd.Timestamp | None
    pre_mean: float
    post_mean: float
    delta: float
    ci_low: float
    ci_high: float
    effect_size: float | None  # Hedges' g (None when pooled variance is zero)
    shape: str  # step | ramp


def ar1_residualise(y: np.ndarray) -> tuple[np.ndarray, float]:
    y = np.asarray(y, dtype=float)
    if y.size < 4:
        return y, float(np.var(y)) if y.size else 0.0
    dy = np.diff(y)
    denom = float(np.dot(dy[:-1], dy[:-1]))
    phi = float(np.dot(dy[1:], dy[:-1]) / denom) if denom > 0 else 0.0
    phi = max(-0.95, min(0.95, phi))
    resid = y[1:] - phi * y[:-1]
    return resid, float(np.var(resid, ddof=1))


def _segment_costs(cum: np.ndarray, cum2: np.ndarray) -> np.ndarray:
    n = cum.size - 1
    idx = np.arange(n + 1)
    s_idx, t_idx = np.meshgrid(idx, idx, indexing="ij")
    mask = t_idx > s_idx
    length = np.where(mask, t_idx - s_idx, 1)
    total = cum[t_idx] - cum[s_idx]
    total2 = cum2[t_idx] - cum2[s_idx]
    cost = total2 - total * total / length
    return np.where(mask, np.maximum(cost, 0.0), np.inf)


def optimal_partition(
    y: np.ndarray, *, penalty_k: float = 2.0, min_segment: int | None = None
) -> list[int]:
    y = np.asarray(y, dtype=float)
    n = y.size
    if n < 8:
        return []
    min_seg = int(min_segment or max(7, math.floor(0.1 * n)))
    if 2 * min_seg > n:
        return []

    sigma2 = float(np.var(y, ddof=1)) or 1e-9
    beta = penalty_k * sigma2 * math.log(n)

    cum = np.concatenate([[0.0], np.cumsum(y)])
    cum2 = np.concatenate([[0.0], np.cumsum(y * y)])
    cost = _segment_costs(cum, cum2)

    f = np.full(n + 1, np.inf)
    back = np.zeros(n + 1, dtype=int)
    f[0] = -beta
    for t in range(min_seg, n + 1):
        starts = [0] + list(range(min_seg, t - min_seg + 1))
        starts = [s for s in starts if np.isfinite(f[s])]
        if not starts:
            continue
        arr = np.asarray(starts)
        total = f[arr] + cost[arr, t] + beta
        best = int(np.argmin(total))
        f[t] = float(total[best])
        back[t] = int(arr[best])

    bounds: list[int] = []
    t = n
    while t > 0 and back[t] != t:
        s = int(back[t])
        if s > 0:
            bounds.append(s)
        t = s
        if len(bounds) > 20:
            break
    return sorted(b for b in bounds if 0 < b < n)


def _hedges_g(a: np.ndarray, b: np.ndarray) -> float | None:
    na, nb = a.size, b.size
    if min(na, nb) < 2:
        return None
    va, vb = float(np.var(a, ddof=1)), float(np.var(b, ddof=1))
    pooled = math.sqrt(((na - 1) * va + (nb - 1) * vb) / (na + nb - 2))
    if pooled == 0 or not math.isfinite(pooled):
        return None
    j = 1.0 - 3.0 / (4.0 * (na + nb) - 9)
    val = float(j * (np.mean(b) - np.mean(a)) / pooled)
    return val if math.isfinite(val) else None


def _welch_ci(a: np.ndarray, b: np.ndarray, alpha: float = 0.05) -> tuple[float, float]:
    from scipy import stats

    na, nb = max(a.size, 1), max(b.size, 1)
    diff = float(np.mean(b) - np.mean(a))
    se = math.sqrt(np.var(a, ddof=1) / na + np.var(b, ddof=1) / nb) if min(na, nb) > 1 else 0.0
    if se == 0:
        return (diff, diff)
    dof = (np.var(a, ddof=1) / na + np.var(b, ddof=1) / nb) ** 2 / (
        (np.var(a, ddof=1) / na) ** 2 / max(na - 1, 1)
        + (np.var(b, ddof=1) / nb) ** 2 / max(nb - 1, 1)
    )
    crit = float(stats.t.ppf(1 - alpha / 2, max(dof, 1)))
    return (diff - crit * se, diff + crit * se)


def _classify_shape(pre: np.ndarray, post: np.ndarray) -> str:
    n = pre.size + post.size
    if min(pre.size, post.size) < 4 or n < 10:
        return "step"
    y = np.concatenate([pre, post])
    t = np.arange(n, dtype=float)
    rss_step = float(((pre - pre.mean()) ** 2).sum() + ((post - post.mean()) ** 2).sum())
    x = np.column_stack([np.ones(n), t, (t - pre.size) * (t >= pre.size)])
    try:
        beta_hat, *_ = np.linalg.lstsq(x, y, rcond=None)
        rss_lin = float(((y - x @ beta_hat) ** 2).sum())
    except np.linalg.LinAlgError:
        return "step"
    bic_step = n * math.log(max(rss_step / n, 1e-12)) + 3 * math.log(n)
    bic_lin = n * math.log(max(rss_lin / n, 1e-12)) + 4 * math.log(n)
    return "ramp" if bic_lin < bic_step - 2.0 else "step"


def detect_change_points(
    series: pd.DataFrame,
    metric_id: str = "",
    *,
    penalty_k: float = 2.0,
    min_segment: int | None = None,
    whiten: bool = True,
) -> list[ChangePoint]:
    if series is None or series.empty:
        return []
    df = series.copy()
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df = df.dropna(subset=["ts", "value"])
    df = df[np.isfinite(df["value"])]
    if df.empty:
        return []
    df = df.sort_values("ts").groupby(df["ts"].dt.normalize(), as_index=False)["value"].median()
    y = df["value"].to_numpy(dtype=float)
    days = list(df["ts"])
    if y.size < 21:
        return []

    work, _sigma2 = ar1_residualise(y) if whiten else (y, float(np.var(y)))
    offset = 1 if whiten else 0
    bounds = optimal_partition(work, penalty_k=penalty_k, min_segment=min_segment)

    out: list[ChangePoint] = []
    edges = [0] + [b + offset for b in bounds] + [y.size]
    for i in range(1, len(edges) - 1):
        lo, mid, hi = edges[i - 1], edges[i], edges[i + 1]
        pre, post = y[lo:mid], y[mid:hi]
        if min(pre.size, post.size) < 5:
            continue
        delta = float(post.mean() - pre.mean())
        ci_low, ci_high = _welch_ci(pre, post)
        out.append(
            ChangePoint(
                index=mid,
                date=days[mid] if mid < len(days) else None,
                pre_mean=float(pre.mean()),
                post_mean=float(post.mean()),
                delta=delta,
                ci_low=float(ci_low),
                ci_high=float(ci_high),
                effect_size=_hedges_g(pre, post),
                shape=_classify_shape(pre, post),
            )
        )
    return out


__all__ = ["PIPELINE_VERSION", "ChangePoint", "detect_change_points", "optimal_partition"]
