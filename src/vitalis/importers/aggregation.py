"""Daily aggregation policy shared across offline file importers."""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import date, datetime

SUM_METRICS = frozenset(
    {
        "steps.total",
        "energy.active.kcal",
        "mvpa.minutes",
        "nutrition.energy.kcal",
        "nutrition.protein_g",
        "nutrition.water_ml",
    }
)
FIRST_METRICS = frozenset({"hr.resting"})
LAST_METRICS = frozenset({"vo2max.est"})
MIN_METRICS = frozenset({"spo2.night_min"})
MAX_METRICS = frozenset({"hr.max_exercise"})


@dataclass(frozen=True, slots=True)
class Sample:
    ts_utc: datetime
    local_day: date
    value: float


def agg_rule(metric_id: str, category: str) -> str:
    if metric_id in SUM_METRICS:
        return "sum"
    if metric_id in FIRST_METRICS:
        return "first"
    if metric_id in LAST_METRICS:
        return "last"
    if metric_id in MIN_METRICS:
        return "min"
    if metric_id in MAX_METRICS:
        return "max"
    if category == "body_composition":
        return "median"
    return "mean"


def group_daily(samples: list[Sample], rule: str) -> dict[date, float]:
    by_day: dict[date, list[float]] = {}
    for sample in sorted(samples, key=lambda s: s.ts_utc):
        by_day.setdefault(sample.local_day, []).append(sample.value)
    fn = {
        "sum": sum,
        "mean": statistics.fmean,
        "median": statistics.median,
        "min": min,
        "max": max,
        "first": lambda v: v[0],
        "last": lambda v: v[-1],
    }[rule]
    return {day: float(fn(values)) for day, values in by_day.items()}


__all__ = ["Sample", "agg_rule", "group_daily"]
