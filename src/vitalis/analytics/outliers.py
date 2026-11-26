"""Neutral statistical outlier and multivariate state-shift detection.

Replaces clinical `baselines.py`:
- Removes `CRITICALITY`, `adverse`/`favourable` polarity, `hard_low`/`hard_high` clinical alerts,
  and clinical `rate_of_change_flags`.
- Retains rolling median/MAD robust z-scores (`above_baseline` | `below_baseline`) with k-of-n
  persistence and Ledoit-Wolf shrinkage Mahalanobis multivariate state-shift detection.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

PIPELINE_VERSION = "outlier-2.0"
MAD_TO_SD = 1.4826
DEFAULT_PERSISTENCE = (2, 3)

PERSISTENCE_RULES: dict[str, tuple[int, int]] = {
    "hrv.rmssd": (3, 5),
    "hrv.sdnn": (3, 5),
    "hr.resting": (2, 3),
    "spo2.night_min": (1, 1),
    "bp.systolic": (2, 3),
    "weight.kg": (2, 3),
}

Z_MILD, Z_NOTABLE, Z_EXTREME = 2.5, 3.5, 5.0


@dataclass(slots=True)
class OutlierEvent:
    metric_id: str
    day: pd.Timestamp
    method: str  # robust_z | mahalanobis_drift
    magnitude: str  # mild | notable | extreme
    z_or_score: float
    persisted_days: int
    direction: str  # above_baseline | below_baseline | multivariate_shift
    value: float
    baseline_median: float


def robust_z(values: pd.Series, *, window: int = 28, min_periods: int = 14) -> pd.DataFrame:
    s = pd.to_numeric(values, errors="coerce")
    med = s.rolling(window, min_periods=min_periods, center=False).median()
    mad = (s - med).abs().rolling(window, min_periods=min_periods).median()
    scale = MAD_TO_SD * mad
    floor = np.maximum(med.abs() * 0.01, 1e-6)
    scale = scale.where(scale > floor, floor)
    z = (s - med) / scale
    return pd.DataFrame({"value": s, "baseline_median": med, "scale": scale, "z": z})


def _persistence_run(z_flag: np.ndarray, k: int, n: int) -> list[tuple[int, int]]:
    hits: list[tuple[int, int]] = []
    prev_satisfied = False
    for i in range(n - 1, z_flag.size):
        window = z_flag[i - n + 1 : i + 1]
        satisfied = bool(window.sum() >= k)
        if satisfied and not prev_satisfied:
            hits.append((i, int(window.sum())))
        prev_satisfied = satisfied
    return hits


def _magnitude_band(abs_z: float) -> str:
    if abs_z >= Z_EXTREME:
        return "extreme"
    if abs_z >= Z_NOTABLE:
        return "notable"
    return "mild"


def detect_outliers(
    series: pd.DataFrame,
    metric_id: str,
    *,
    z_threshold: float = Z_NOTABLE,
    baseline_window: int = 56,
    baseline_min_periods: int = 28,
    persistence: tuple[int, int] | None = None,
) -> list[OutlierEvent]:
    """Identify statistically notable deviations from a metric's own rolling median/MAD band."""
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
    if df.shape[0] < 21:
        return []

    scored = robust_z(df["value"], window=baseline_window, min_periods=baseline_min_periods)[
        ["baseline_median", "z"]
    ].reset_index(drop=True)
    df = pd.concat([df.reset_index(drop=True), scored], axis=1)
    k, n = persistence or PERSISTENCE_RULES.get(metric_id, DEFAULT_PERSISTENCE)

    z = df["z"].to_numpy(dtype=float)
    values = df["value"].to_numpy(dtype=float)
    events: list[OutlierEvent] = []
    for direction_label, sign in (("above_baseline", 1.0), ("below_baseline", -1.0)):
        over = (np.abs(np.nan_to_num(z)) >= z_threshold) & (np.sign(np.nan_to_num(z)) == sign)
        for idx, count in _persistence_run(over.astype(float), k, n):
            bm = float(df["baseline_median"].iloc[idx])
            if not np.isfinite(bm):
                bm = float(values[idx])
            z_val = float(z[idx]) if np.isfinite(z[idx]) else 0.0
            events.append(
                OutlierEvent(
                    metric_id=metric_id,
                    day=df["ts"].iloc[idx],
                    method="robust_z",
                    magnitude=_magnitude_band(abs(z_val)),
                    z_or_score=z_val,
                    persisted_days=count,
                    direction=direction_label,
                    value=float(values[idx]),
                    baseline_median=bm,
                )
            )
    return sorted(events, key=lambda e: (e.day, e.metric_id))


def ledoit_wolf_covariance(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    x = np.atleast_2d(np.asarray(x, dtype=float))
    n, p = x.shape
    mean = x.mean(axis=0)
    centered = x - mean
    if n < 3:
        return mean, np.eye(p) * (np.var(centered, ddof=1).mean() if n > 1 else 1.0)
    s = centered.T @ centered / n
    mu = float(np.trace(s)) / p
    delta = s - mu * np.eye(p)
    ds2 = float((delta * delta).sum())
    sigma2 = float(
        np.mean(
            [
                float(((centered[i][:, None] * centered[i][None, :] - s) ** 2).sum())
                for i in range(n)
            ]
        )
    ) / (n * n)
    shrinkage = 1.0 if ds2 == 0 else min(1.0, max(0.0, sigma2 / ds2))
    return mean, (1 - shrinkage) * s + shrinkage * mu * np.eye(p)


def mahalanobis_scores(features: pd.DataFrame, *, min_days: int = 30) -> pd.Series:
    """Daily multivariate distance across aligned metrics (drops partial-NaN rows safely)."""
    frame = features.dropna(how="any")
    if frame.shape[0] < min_days or frame.shape[1] < 2:
        return pd.Series(dtype=float, name="maha")
    x = frame.to_numpy(dtype=float)
    mean, cov = ledoit_wolf_covariance(x)
    try:
        inv = np.linalg.pinv(cov)
        d2 = np.einsum("ij,jk,ik->i", x - mean, inv, x - mean)
    except np.linalg.LinAlgError:
        return pd.Series(dtype=float, name="maha")
    return pd.Series(np.sqrt(np.maximum(d2, 0.0)), index=frame.index, name="maha")


def detect_multivariate_shifts(
    daily: dict[str, pd.DataFrame], *, min_days: int = 30, percentile: float = 97.5
) -> list[dict[str, object]]:
    """Identify days whose multi-metric vector lies in the top tail of Mahalanobis distances."""
    usable = {}
    for mid, df in sorted(daily.items()):
        if df is None or df.empty:
            continue
        tmp = df.copy()
        tmp["ts"] = pd.to_datetime(tmp["ts"], utc=True).dt.normalize()
        tmp["value"] = pd.to_numeric(tmp["value"], errors="coerce")
        tmp = tmp.dropna(subset=["ts", "value"])
        if tmp.shape[0] >= min_days:
            usable[mid] = tmp.groupby("ts")["value"].median()
    if len(usable) < 2:
        return []
    mat = pd.DataFrame(usable).sort_index()
    # Select top columns with best overlap if complete-case rows < min_days
    if mat.dropna(how="any").shape[0] < min_days:
        top_cols = mat.notna().sum().sort_values(ascending=False).head(4).index.tolist()
        mat = mat[top_cols]
    scores = mahalanobis_scores(mat, min_days=min_days)
    if scores.empty:
        return []
    cutoff = float(np.nanpercentile(scores.to_numpy(dtype=float), percentile))
    hits = scores[scores >= cutoff]
    return [
        {
            "day": pd.Timestamp(day).date().isoformat(),
            "distance": round(float(score), 3),
            "metrics_included": list(mat.dropna(how="any").columns),
        }
        for day, score in hits.items()
    ]


__all__ = [
    "PIPELINE_VERSION",
    "OutlierEvent",
    "detect_multivariate_shifts",
    "detect_outliers",
    "ledoit_wolf_covariance",
    "mahalanobis_scores",
    "robust_z",
]
