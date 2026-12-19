"""Exploratory statistics, period comparison, association lab, and data quality endpoints."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from math import sqrt
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request

from vitalis.analytics import (
    TwinInput,
    anchor_fat_mass,
    build_point,
    compare_periods,
    detect_change_points,
    downsample_points,
    propagate_calibrated_circumferences,
    run_analysis,
    screen_pair,
    select_calibration_anchor_index,
    weekday_profile,
)
from vitalis.canonical import SOURCE_PRECEDENCE

from ..schemas import (
    BodyModelResponse,
    ChangePointRow,
    CorrelationRow,
    MetricBrief,
    MultivariateShiftRow,
    OutlierRow,
    OverviewResponse,
    PeriodComparisonResponse,
    QualityRow,
    SeriesPointRow,
    SeriesResponse,
    TrendRow,
    TwinCoverage,
    TwinPointRow,
    TwinReferenceOut,
)
from .health import state_of

router = APIRouter(tags=["analytics"])


@router.get("/catalog/metrics", response_model=list[MetricBrief])
def list_catalog_metrics(request: Request) -> list[MetricBrief]:
    catalog = state_of(request).catalog
    return [
        MetricBrief(
            metric_id=m.metric_id,
            label_en=m.label_en,
            label_es=m.label_es,
            category=m.category,
            loinc_code=m.loinc_code,
            ucum_unit=m.ucum_unit,
        )
        for m in sorted(catalog.iter_rows(), key=lambda x: x.metric_id)
    ]


@router.post("/analytics/refresh", response_model=OverviewResponse)
def refresh_analysis(
    request: Request,
    window_days: int = Query(90, ge=14, le=365),
    as_of: date | None = Query(None),
) -> OverviewResponse:
    state = state_of(request)
    res = run_analysis(
        state.store,
        state.catalog,
        subject_id=state.settings.subject_id,
        as_of_day=as_of,
        window_days=window_days,
        language=state.settings.language,
        persist=True,
        use_cache=False,
    )
    return _overview_from_result(res)


@router.get("/analytics/overview", response_model=OverviewResponse)
def get_overview(
    request: Request,
    window_days: int = Query(90, ge=14, le=365),
    as_of: date | None = Query(None),
) -> OverviewResponse:
    state = state_of(request)
    res = run_analysis(
        state.store,
        state.catalog,
        subject_id=state.settings.subject_id,
        as_of_day=as_of,
        window_days=window_days,
        language=state.settings.language,
        persist=True,
        use_cache=True,
    )
    return _overview_from_result(res)


@router.get("/analytics/series/{metric_id}", response_model=SeriesResponse)
def get_series(
    request: Request,
    metric_id: str,
    window_days: int = Query(90, ge=7, le=365),
    as_of: date | None = Query(None),
) -> SeriesResponse:
    state = state_of(request)
    if metric_id not in state.catalog:
        raise HTTPException(404, detail={"code": "unknown_metric", "message": metric_id})
    end_day = as_of or state.store.max_observation_day() or date.today()
    frames = state.store.daily_frames([metric_id], as_of_day=end_day, window_days=window_days)
    df = frames.get(metric_id)
    metric = state.catalog.get(metric_id)
    points: list[SeriesPointRow] = []
    if df is not None and not df.empty:
        for row in df.itertuples(index=False):
            points.append(
                SeriesPointRow(
                    date=row.ts.date(),
                    value=round(float(row.value), 4),
                    unit=str(row.unit),
                    source_system=str(row.source_system),
                )
            )
    return SeriesResponse(
        metric_id=metric_id, unit=metric.ucum_unit, window_days=window_days, points=points
    )


@router.get("/analytics/trends/{metric_id}", response_model=TrendRow)
def get_metric_trend(
    request: Request,
    metric_id: str,
    window_days: int = Query(90, ge=14, le=365),
) -> TrendRow:
    state = state_of(request)
    if metric_id not in state.catalog:
        raise HTTPException(404, detail={"code": "unknown_metric", "message": metric_id})
    res = run_analysis(
        state.store, state.catalog, subject_id=state.settings.subject_id, window_days=window_days
    )
    for mid, tr in res.trends:
        if mid == metric_id:
            return _trend_row(mid, tr)
    return TrendRow(
        metric_id=metric_id,
        window_days=window_days,
        n_points=0,
        coverage=0.0,
        verdict="insufficient_data",
    )


@router.get("/analytics/change-points", response_model=list[ChangePointRow])
def list_change_points(
    request: Request,
    metric_id: str | None = Query(None),
    window_days: int = Query(180, ge=21, le=365),
) -> list[ChangePointRow]:
    state = state_of(request)
    if metric_id:
        if metric_id not in state.catalog:
            raise HTTPException(404, detail={"code": "unknown_metric", "message": metric_id})
        end_day = state.store.max_observation_day() or date.today()
        frames = state.store.daily_frames([metric_id], as_of_day=end_day, window_days=window_days)
        df = frames.get(metric_id)
        cps = detect_change_points(df, metric_id) if df is not None else []
        return [_cp_row(metric_id, cp) for cp in cps]
    res = run_analysis(state.store, state.catalog, window_days=window_days)
    return [_cp_row(mid, cp) for mid, cp in res.change_points]


@router.get("/analytics/outliers", response_model=list[OutlierRow])
def list_outliers(
    request: Request, window_days: int = Query(90, ge=14, le=365)
) -> list[OutlierRow]:
    state = state_of(request)
    res = run_analysis(state.store, state.catalog, window_days=window_days)
    return [
        OutlierRow(
            metric_id=o.metric_id,
            day=o.day.date(),
            method=o.method,
            magnitude=o.magnitude,
            z_or_score=round(float(o.z_or_score), 3),
            persisted_days=o.persisted_days,
            direction=o.direction,
            value=round(float(o.value), 3),
            baseline_median=round(float(o.baseline_median), 3),
        )
        for o in res.outliers
    ]


@router.get("/analytics/correlations", response_model=list[CorrelationRow])
def list_correlations(
    request: Request, window_days: int = Query(90, ge=21, le=365)
) -> list[CorrelationRow]:
    state = state_of(request)
    res = run_analysis(state.store, state.catalog, window_days=window_days)
    return [_corr_row(c) for c in sorted(res.correlations, key=lambda x: abs(x.rho), reverse=True)]


@router.get("/analytics/correlations/pair", response_model=CorrelationRow | None)
def inspect_correlation_pair(
    request: Request,
    a_metric: str = Query(...),
    b_metric: str = Query(...),
    confounder: str | None = Query(None),
    window_days: int = Query(180, ge=21, le=365),
) -> CorrelationRow | None:
    state = state_of(request)
    for m in (a_metric, b_metric):
        if m not in state.catalog:
            raise HTTPException(404, detail={"code": "unknown_metric", "message": m})
    mids = [a_metric, b_metric] + (
        [confounder] if confounder and confounder in state.catalog else []
    )
    end_day = state.store.max_observation_day() or date.today()
    frames = state.store.daily_frames(mids, as_of_day=end_day, window_days=window_days)
    if a_metric not in frames or b_metric not in frames:
        return None
    conf_df = None
    if confounder and confounder in frames and confounder not in {a_metric, b_metric}:
        cdf = frames[confounder].copy()
        cdf["day"] = cdf["ts"].dt.normalize()
        conf_df = cdf.groupby("day")["value"].median().to_frame(confounder)
    found = screen_pair(a_metric, b_metric, frames[a_metric], frames[b_metric], confounders=conf_df)
    if found is None:
        return None
    found.q_value = found.p_value
    return _corr_row(found)


@router.get("/analytics/compare", response_model=PeriodComparisonResponse)
def compare_metric_periods(
    request: Request,
    metric_id: str = Query(...),
    days: int = Query(30, ge=7, le=180),
    as_of: date | None = Query(None),
) -> PeriodComparisonResponse:
    state = state_of(request)
    if metric_id not in state.catalog:
        raise HTTPException(404, detail={"code": "unknown_metric", "message": metric_id})
    end_day = as_of or state.store.max_observation_day() or date.today()
    b_end = end_day
    b_start = b_end - timedelta(days=days - 1)
    a_end = b_start - timedelta(days=1)
    a_start = a_end - timedelta(days=days - 1)
    frames = state.store.daily_frames([metric_id], as_of_day=end_day, window_days=days * 2 + 14)
    df = frames.get(metric_id)
    if df is None:
        return PeriodComparisonResponse(
            metric_id=metric_id,
            period_a_start=a_start,
            period_a_end=a_end,
            period_b_start=b_start,
            period_b_end=b_end,
            n_a=0,
            n_b=0,
        )
    comp = compare_periods(
        df,
        metric_id,
        period_a_start=a_start,
        period_a_end=a_end,
        period_b_start=b_start,
        period_b_end=b_end,
    )
    series_a: list[SeriesPointRow] = []
    series_b: list[SeriesPointRow] = []
    for row in df.sort_values("ts").itertuples(index=False):
        d = row.ts.date()
        pt = SeriesPointRow(
            date=d,
            value=round(float(row.value), 4),
            unit=str(row.unit),
            source_system=str(row.source_system),
        )
        if a_start <= d <= a_end:
            series_a.append(pt)
        elif b_start <= d <= b_end:
            series_b.append(pt)

    return PeriodComparisonResponse(
        metric_id=comp.metric_id,
        period_a_start=comp.period_a_start,
        period_a_end=comp.period_a_end,
        period_b_start=comp.period_b_start,
        period_b_end=comp.period_b_end,
        n_a=comp.n_a,
        n_b=comp.n_b,
        median_a=None if comp.median_a is None else round(comp.median_a, 3),
        median_b=None if comp.median_b is None else round(comp.median_b, 3),
        iqr_a=None if comp.iqr_a is None else round(comp.iqr_a, 3),
        iqr_b=None if comp.iqr_b is None else round(comp.iqr_b, 3),
        mean_a=None if comp.mean_a is None else round(comp.mean_a, 3),
        mean_b=None if comp.mean_b is None else round(comp.mean_b, 3),
        hodges_lehmann_shift=None
        if comp.hodges_lehmann_shift is None
        else round(comp.hodges_lehmann_shift, 3),
        mann_whitney_p=None if comp.mann_whitney_p is None else round(comp.mann_whitney_p, 5),
        cliffs_delta=None if comp.cliffs_delta is None else round(comp.cliffs_delta, 4),
        weekday_profile=weekday_profile(df),
        series_a=series_a,
        series_b=series_b,
    )


@router.get("/analytics/quality", response_model=list[QualityRow])
def list_quality(request: Request, window_days: int = Query(90, ge=14, le=365)) -> list[QualityRow]:
    state = state_of(request)
    res = run_analysis(state.store, state.catalog, window_days=window_days)
    return [
        QualityRow(
            metric_id=q.metric_id,
            n_days=q.n_days,
            window_days=q.window_days,
            coverage=q.coverage,
            longest_gap_days=q.longest_gap_days,
            first_day=q.first_day,
            last_day=q.last_day,
            sources=q.sources,
        )
        for q in res.quality
    ]


def _trend_row(mid: str, tr) -> TrendRow:
    return TrendRow(
        metric_id=mid,
        window_days=tr.window_days,
        n_points=tr.n_points,
        coverage=round(float(tr.coverage), 4),
        slope_per_30d=None if tr.slope_per_30d is None else round(float(tr.slope_per_30d), 4),
        ci_low=None if tr.ci_low is None else round(float(tr.ci_low), 4),
        ci_high=None if tr.ci_high is None else round(float(tr.ci_high), 4),
        mk_pvalue=None if tr.mk_pvalue is None else round(float(tr.mk_pvalue), 5),
        mk_tau=None if tr.mk_tau is None else round(float(tr.mk_tau), 4),
        verdict=tr.verdict,
        pct_change=None if tr.pct_change is None else round(float(tr.pct_change), 2),
        flags=list(tr.flags),
    )


def _cp_row(mid: str, cp) -> ChangePointRow:
    return ChangePointRow(
        metric_id=mid,
        cp_date=None if cp.date is None else cp.date.date(),
        pre_mean=round(float(cp.pre_mean), 3),
        post_mean=round(float(cp.post_mean), 3),
        delta=round(float(cp.delta), 3),
        effect_size=None if cp.effect_size is None else round(float(cp.effect_size), 3),
        shape=cp.shape,
    )


def _corr_row(c) -> CorrelationRow:
    return CorrelationRow(
        a_metric=c.a_metric,
        b_metric=c.b_metric,
        lag_days=int(c.lag_days),
        rho=round(float(c.rho), 4),
        rho_partial=None if c.rho_partial is None else round(float(c.rho_partial), 4),
        q_value=None if c.q_value is None else round(float(c.q_value), 5),
        n_days=int(c.n_days),
        stability=c.stability,
        method=c.method,
        confounders=list(c.confounders_adj),
    )


def _overview_from_result(res) -> OverviewResponse:
    return OverviewResponse(
        packet_id=res.packet.packet_id,
        as_of_day=res.packet.window.to,
        window_days=(res.packet.window.to - res.packet.window.from_).days + 1,
        from_cache=res.from_cache,
        summary=res.summary(),
        trends=[_trend_row(mid, tr) for mid, tr in res.trends],
        change_points=[_cp_row(mid, cp) for mid, cp in res.change_points],
        outliers=[
            OutlierRow(
                metric_id=o.metric_id,
                day=o.day.date(),
                method=o.method,
                magnitude=o.magnitude,
                z_or_score=round(float(o.z_or_score), 3),
                persisted_days=o.persisted_days,
                direction=o.direction,
                value=round(float(o.value), 3),
                baseline_median=round(float(o.baseline_median), 3),
            )
            for o in res.outliers
        ],
        multivariate_shifts=[
            MultivariateShiftRow(
                day=date.fromisoformat(str(m["day"])),
                distance=float(m["distance"]),
                metrics_included=[str(x) for x in m.get("metrics_included", [])],
            )
            for m in res.multivariate_shifts
        ],
        correlations=[
            _corr_row(c) for c in sorted(res.correlations, key=lambda x: abs(x.rho), reverse=True)
        ],
        quality=[
            QualityRow(
                metric_id=q.metric_id,
                n_days=q.n_days,
                window_days=q.window_days,
                coverage=q.coverage,
                longest_gap_days=q.longest_gap_days,
                first_day=q.first_day,
                last_day=q.last_day,
                sources=q.sources,
            )
            for q in res.quality
        ],
    )


_TWIN_METRICS = (
    "weight.kg",
    "height.cm",
    "bmi",
    "body.fat.pct",
    "body.fat_mass.kg",
    "body.lean.kg",
    "body.muscle.kg",
    "body.skeletal_muscle.pct",
    "body.total_muscle.kg",
    "body.muscle.pct",
    "body.visceral.fat",
    "waist.circumference",
)


@router.get("/analytics/body-model", response_model=BodyModelResponse)
def get_body_model(
    request: Request,
    window_days: int = Query(3650, ge=14, le=3650),
    max_points: int = Query(400, ge=2, le=2000),
    as_of: date | None = Query(None),
    preset: Literal["study", "studio"] = Query("study"),
    presentation: Literal["masculine", "feminine"] = Query("masculine"),
    height_cm: float | None = Query(None, ge=80, le=250),
    sex: Literal["masculine", "feminine"] | None = Query(None),
    age_years: float | None = Query(None, ge=1, le=120),
    hip_cm: float | None = Query(None, ge=40, le=220),
    waist_cm: float | None = Query(None, ge=40, le=220),
    chest_cm: float | None = Query(None, ge=40, le=220),
    calibration_date: date | None = Query(None),
) -> BodyModelResponse:
    """Illustrative body shape from recorded composition. Deliberately allows 10-year windows."""
    state = state_of(request)
    calibration = state.twin_calibrations.get(f"{preset}:{presentation}") or (
        state.twin_calibration if preset == "study" and presentation == "masculine" else None
    )
    if calibration is None:
        raise HTTPException(
            503,
            detail={
                "code": "twin_calibration_unavailable",
                "message": f"Digital Twin {preset}/{presentation} calibration file is not available",
                "preset": preset,
                "presentation": presentation,
            },
        )
    end_day = as_of or state.store.max_observation_day() or date.today()
    frames = state.store.daily_frames(
        _TWIN_METRICS, as_of_day=end_day, window_days=window_days, preferred_only=False
    )
    by_day: dict[date, dict[str, tuple[float, str]]] = defaultdict(dict)
    for metric_id, frame in frames.items():
        for row in frame.itertuples(index=False):
            by_day[row.ts.date()][metric_id] = (float(row.value), str(row.source_system))
    # Metabolic age is a vendor proxy. Fetch it separately so it never influences
    # source-family selection, mixed-source flags or coverage counts.
    age_frame = state.store.daily_frames(
        ("metabolic.age.years",), as_of_day=end_day, window_days=window_days, preferred_only=False
    )
    metabolic_age_by_day = {
        row.ts.date(): float(row.value)
        for frame in age_frame.values()
        for row in frame.itertuples(index=False)
    }

    raw_rows: list[dict[str, object]] = []
    for day in sorted(by_day):
        row = by_day[day]
        counts: dict[str, int] = defaultdict(int)
        for _, source in row.values():
            counts[source] += 1
        family = min(counts, key=lambda s: (-counts[s], SOURCE_PRECEDENCE.get(s, 99), s))
        mixed = False

        def value(
            metric_id: str, _row: dict[str, tuple[float, str]] = row, _family: str = family
        ) -> float | None:
            nonlocal mixed
            entry = _row.get(metric_id)
            if entry is None:
                return None
            if entry[1] != _family:
                mixed = True
            return entry[0]

        estimated: list[str] = []
        weight = value("weight.kg")
        if weight is None:
            continue
        height = height_cm if height_cm is not None else value("height.cm")
        if height is None:
            recorded_bmi = value("bmi")
            height = (
                100.0 * sqrt(weight / recorded_bmi)
                if recorded_bmi and recorded_bmi > 0
                else calibration.reference.height_cm
            )
            estimated.append("height_cm")
        fat_pct = value("body.fat.pct")
        if fat_pct is not None and 0 < fat_pct < 1:
            fat_pct *= 100
            estimated.append("body_fat_pct")
        fat_mass = value("body.fat_mass.kg")
        if fat_mass is None:
            fat_mass = anchor_fat_mass(
                weight_kg=weight,
                body_fat_pct=fat_pct,
                lean_mass_kg=value("body.lean.kg"),
                fallback_kg=weight - calibration.reference.fat_mass_kg,
            )
            estimated.append("fat_mass_kg")
        body_fat = fat_pct if fat_pct is not None else fat_mass / weight * 100.0
        if fat_pct is None:
            estimated.append("body_fat_pct")
        muscle = value("body.muscle.kg")
        lean_est = value("body.lean.kg")
        lean_ref = (
            lean_est if lean_est is not None and lean_est > 0 else max(10.0, weight - fat_mass)
        )
        if muscle is None:
            skeletal_pct = value("body.skeletal_muscle.pct")
            total_muscle = value("body.total_muscle.kg")
            muscle_pct = value("body.muscle.pct")
            if skeletal_pct is not None:
                muscle = skeletal_pct / 100.0 * weight
            elif total_muscle is not None:
                muscle = 0.62 * total_muscle
            elif muscle_pct is not None:
                muscle = muscle_pct / 100.0 * weight
            else:
                muscle = 0.53 * lean_ref
            estimated.append("muscle_kg")
        elif muscle > 0.78 * lean_ref:
            muscle = min(0.60 * lean_ref, 0.62 * muscle)
            estimated.append("muscle_kg")
        bmi = value("bmi")
        if bmi is None:
            bmi = weight / (height / 100.0) ** 2
            estimated.append("bmi")
        resolved_age = age_years
        if resolved_age is None and day in metabolic_age_by_day:
            resolved_age = metabolic_age_by_day[day]
            estimated.append("age_years")
        raw_rows.append(
            {
                "day": day,
                "height_cm": height,
                "weight_kg": weight,
                "fat_mass_kg": fat_mass,
                "muscle_kg": muscle,
                "bmi": bmi,
                "body_fat_pct": body_fat,
                "visceral_fat": value("body.visceral.fat"),
                "imported_waist_cm": value("waist.circumference"),
                "source_system": family,
                "mixed_source": mixed,
                "age_years": resolved_age,
                "estimated": estimated,
            }
        )

    profile_circs: dict[str, float] = {}
    if waist_cm is not None:
        profile_circs["waist"] = float(waist_cm)
    if hip_cm is not None:
        profile_circs["hip"] = float(hip_cm)
    if chest_cm is not None:
        profile_circs["chest"] = float(chest_cm)

    anchor_idx = (
        select_calibration_anchor_index([r["day"] for r in raw_rows], calibration_date)  # type: ignore[misc]
        if profile_circs and raw_rows
        else None
    )

    points = []
    for idx, row_data in enumerate(raw_rows):
        row_estimated = list(row_data["estimated"])  # type: ignore[arg-type]
        if profile_circs and anchor_idx is not None:
            anchor_row = raw_rows[anchor_idx]
            resolved_circs, prop_keys = propagate_calibrated_circumferences(
                profile_circs=profile_circs,
                anchor_weight_kg=float(anchor_row["weight_kg"]),  # type: ignore[arg-type]
                anchor_fat_kg=float(anchor_row["fat_mass_kg"]),  # type: ignore[arg-type]
                anchor_imported_waist_cm=anchor_row["imported_waist_cm"],  # type: ignore[arg-type]
                day_weight_kg=float(row_data["weight_kg"]),  # type: ignore[arg-type]
                day_fat_kg=float(row_data["fat_mass_kg"]),  # type: ignore[arg-type]
                day_height_cm=float(row_data["height_cm"]),  # type: ignore[arg-type]
                day_imported_waist_cm=row_data["imported_waist_cm"],  # type: ignore[arg-type]
                is_anchor=(idx == anchor_idx),
            )
            eff_waist = resolved_circs["waist"]
            eff_hip = resolved_circs["hip"]
            eff_chest = resolved_circs["chest"]
            row_estimated.extend(prop_keys)
        else:
            eff_waist = row_data["imported_waist_cm"]  # type: ignore[assignment]
            eff_hip = hip_cm
            eff_chest = chest_cm

        subject = TwinInput(
            day=row_data["day"],  # type: ignore[arg-type]
            height_cm=float(row_data["height_cm"]),  # type: ignore[arg-type]
            weight_kg=float(row_data["weight_kg"]),  # type: ignore[arg-type]
            fat_mass_kg=float(row_data["fat_mass_kg"]),  # type: ignore[arg-type]
            muscle_kg=float(row_data["muscle_kg"]),  # type: ignore[arg-type]
            bmi=float(row_data["bmi"]),  # type: ignore[arg-type]
            body_fat_pct=float(row_data["body_fat_pct"]),  # type: ignore[arg-type]
            visceral_fat=row_data["visceral_fat"],  # type: ignore[arg-type]
            waist_cm=eff_waist,  # type: ignore[arg-type]
            chest_cm=eff_chest,
            sex=sex,
            age_years=row_data["age_years"],  # type: ignore[arg-type]
            hip_cm=eff_hip,
            source_system=str(row_data["source_system"]),
            mixed_source=bool(row_data["mixed_source"]),
            estimated=tuple(dict.fromkeys(row_estimated)),
        )
        points.append(build_point(subject, calibration, state.twin_shape_regression))

    reduced = downsample_points(points, max_points)
    denominator = max(len(points), 1)
    coverage = TwinCoverage(
        dates=len(points),
        weight=round(
            sum(1 for point in points if "weight_kg" not in point.estimated) / denominator, 4
        ),
        body_fat=round(
            sum(1 for point in points if "body_fat_pct" not in point.estimated) / denominator, 4
        ),
    )
    reference = calibration.reference
    return BodyModelResponse(
        window_days=window_days,
        preset=preset,
        presentation=presentation,
        fixture=calibration.fixture,
        reference=TwinReferenceOut(
            height_cm=reference.height_cm,
            weight_kg=reference.weight_kg,
            fat_mass_kg=reference.fat_mass_kg,
            lean_mass_kg=reference.lean_mass_kg,
            muscle_kg=reference.muscle_kg,
            waist_cm=reference.waist_cm,
        ),
        coverage=coverage,
        points=[
            TwinPointRow(
                date=point.day,
                inputs=point.inputs,
                morphs=point.morphs,
                estimated=point.estimated,
                model_approximate=point.model_approximate,
            )
            for point in reduced
        ],
    )
