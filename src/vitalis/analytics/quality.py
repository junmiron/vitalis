"""Data coverage, missingness, and source-provenance quality diagnostics."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd


@dataclass(slots=True)
class MetricQuality:
    metric_id: str
    n_days: int
    window_days: int
    coverage: float
    longest_gap_days: int
    first_day: date | None
    last_day: date | None
    sources: list[str] = field(default_factory=list)


def compute_quality_summary(
    daily: dict[str, pd.DataFrame], *, as_of_day: date, window_days: int = 90
) -> list[MetricQuality]:
    out: list[MetricQuality] = []
    start_day = as_of_day - pd.Timedelta(days=max(window_days - 1, 0))
    for metric_id in sorted(daily):
        df = daily[metric_id]
        if df is None or df.empty:
            continue
        tmp = df.copy()
        tmp["ts"] = pd.to_datetime(tmp["ts"], utc=True)
        tmp["day"] = tmp["ts"].dt.tz_convert("UTC").dt.date
        tmp = tmp[(tmp["day"] >= start_day) & (tmp["day"] <= as_of_day)]
        if tmp.empty:
            continue
        days = sorted(set(tmp["day"]))
        longest_gap = 0
        if len(days) > 1:
            diffs = np.diff([pd.Timestamp(d) for d in days]).astype("timedelta64[D]").astype(int)
            longest_gap = max(0, int(diffs.max()) - 1)
        sources = (
            sorted({str(s) for s in tmp["source_system"].dropna()})
            if "source_system" in tmp
            else []
        )
        out.append(
            MetricQuality(
                metric_id=metric_id,
                n_days=len(days),
                window_days=window_days,
                coverage=round(min(1.0, len(days) / float(max(window_days, 1))), 4),
                longest_gap_days=longest_gap,
                first_day=days[0],
                last_day=days[-1],
                sources=sources,
            )
        )
    return out


__all__ = ["MetricQuality", "compute_quality_summary"]
