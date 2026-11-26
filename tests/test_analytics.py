"""Statistical analytics verification (calendar-day slopes, Hamed-Rao, PELT, correlations, caching)."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from vitalis.analytics import (
    compare_periods,
    compute_quality_summary,
    compute_trend,
    detect_change_points,
    detect_multivariate_shifts,
    detect_outliers,
    generate_synthetic_dataset,
    run_analysis,
    screen_pair,
    segment_comparisons,
    weekday_profile,
)
from vitalis.analytics.correlations import _p_from_rho, effective_n
from vitalis.canonical import DuckDBStore, load_catalog

CATALOG_PATH = Path(__file__).resolve().parents[1] / "data" / "metrics-catalog.csv"


def _make_series(days: list[date], values: list[float]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "ts": [datetime(d.year, d.month, d.day, 12, 0, tzinfo=UTC) for d in days],
            "value": values,
        }
    )


def test_calendar_day_slope_and_neutral_verdicts() -> None:
    start = date(2026, 1, 1)
    # Every 2nd calendar day -> 0.1 unit per calendar day == 3.0 per 30 days (coverage 0.50)
    days = [start + timedelta(days=2 * i) for i in range(40)]
    vals = [50.0 + 0.1 * (2 * i) for i in range(40)]
    df = _make_series(days, vals)

    tr = compute_trend(df, "hr.resting", window_days=80)
    assert tr.slope_per_30d is not None
    assert abs(tr.slope_per_30d - 3.0) < 0.25
    assert tr.verdict in {
        "increasing_notable",
        "decreasing_notable",
        "stable",
        "small_drift",
        "insufficient_data",
    }
    assert "improving" not in tr.verdict and "worsening" not in tr.verdict


def test_changepoints_nan_safe_and_zero_variance_effect_size() -> None:
    start = date(2026, 1, 1)
    days = [start + timedelta(days=i) for i in range(40)]
    vals = [60.0] * 20 + [75.0] * 20
    vals[5] = float("nan")
    df = _make_series(days, vals)

    cps = detect_change_points(df, min_segment=7)
    assert len(cps) >= 1
    assert any(cp.effect_size is None for cp in cps)


def test_outliers_and_multivariate_shifts() -> None:
    ds = generate_synthetic_dataset(seed=7, n_days=90)
    obs = ds.observations()
    hr_df = pd.DataFrame(
        [(o.ts, o.value) for o in obs if o.metric_id == "hr.resting"],
        columns=["ts", "value"],
    )
    events = detect_outliers(hr_df, "hr.resting")
    for ev in events:
        assert ev.direction in {"above_baseline", "below_baseline", "multivariate_shift"}

    frames = {}
    for mid in ("hr.resting", "hrv.rmssd", "sleep.duration_total"):
        frames[mid] = pd.DataFrame(
            [(o.ts, o.value) for o in obs if o.metric_id == mid],
            columns=["ts", "value"],
        )
    mv = detect_multivariate_shifts(frames)
    assert isinstance(mv, list)


def test_correlations_neff_guard_bartlett_and_calendar_lag() -> None:
    # Regression guard: n_eff < 4 must NEVER yield p_value == 0.0
    assert _p_from_rho(0.95, 2.5) == 1.0
    # Bartlett effective N formula
    assert abs(effective_n(100, 0.5, 0.5) - 60.0) < 0.2

    start = date(2026, 1, 1)
    rng = np.random.default_rng(123)
    x = rng.normal(0.0, 1.0, size=60)
    a = pd.DataFrame(
        {
            "ts": [
                datetime(start.year, start.month, start.day, tzinfo=UTC) + timedelta(days=i)
                for i in range(60)
            ],
            "value": x,
        }
    )
    b = pd.DataFrame(
        {
            "ts": [
                datetime(start.year, start.month, start.day, tzinfo=UTC) + timedelta(days=i + 2)
                for i in range(60)
            ],
            "value": 2.0 * x + 5.0,
        }
    )
    finding = screen_pair("steps.total", "hrv.rmssd", a, b, max_lag=5)
    assert finding is not None
    assert finding.lag_days == 2
    assert finding.rho > 0.8


def test_comparisons_quality_and_snapshot_caching() -> None:
    start = date(2026, 1, 1)
    days = [start + timedelta(days=i) for i in range(60)]
    vals = [60.0 if i < 30 else 65.0 for i in range(60)]
    df = _make_series(days, vals)

    comp = compare_periods(
        df,
        "hr.resting",
        period_a_start=days[0],
        period_a_end=days[29],
        period_b_start=days[30],
        period_b_end=days[59],
    )
    assert comp.hodges_lehmann_shift is not None
    assert abs(comp.hodges_lehmann_shift - 5.0) < 1e-6

    cps = detect_change_points(df, min_segment=10)
    segs = segment_comparisons(df, "hr.resting", cps)
    assert len(segs) == len(cps)
    assert len(weekday_profile(df)) == 7

    q = compute_quality_summary({"hr.resting": df}, window_days=60, as_of_day=days[-1])
    assert len(q) == 1 and math.isclose(q[0].coverage, 1.0, rel_tol=1e-4)

    catalog = load_catalog(CATALOG_PATH)
    ds = generate_synthetic_dataset(seed=11, n_days=60)
    with DuckDBStore(":memory:") as store:
        store.sync_catalog(catalog)
        store.insert_observations(ds.observations())
        res1 = run_analysis(store, catalog, window_days=60, persist=True, use_cache=True)
        res2 = run_analysis(store, catalog, window_days=60, persist=True, use_cache=True)
        assert res1.summary() == res2.summary()
        assert res2.from_cache is True
        assert len(res1.packet.findings) == len(res2.packet.findings)
