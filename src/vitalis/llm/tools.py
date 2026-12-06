"""Read-only DuckDB & analytics tool executors for the Vitalis Data Assistant."""

from __future__ import annotations

import math
import statistics
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

from vitalis.analytics import EvidencePacket, compare_periods
from vitalis.canonical import Catalog, DuckDBStore
from vitalis.references import ReferenceCatalog

from .ledger import ToolTrace, _metric_display_label, _safe_int
from .structured import AnalyticsPlan, ToolCallSpec


def _build_series_chart(
    store: DuckDBStore,
    catalog: Catalog,
    metric_id: str,
    *,
    as_of: date,
    window_days: int,
    language: str,
) -> dict[str, Any] | None:
    if metric_id not in catalog:
        return None
    frames = store.daily_frames([metric_id], as_of_day=as_of, window_days=window_days)
    df = frames.get(metric_id)
    if df is None or df.empty:
        return None
    df_sorted = df.sort_values("ts")
    x_labels = [r.ts.strftime("%Y-%m-%d") for r in df_sorted.itertuples(index=False)]
    vals = [
        None if r.value is None or not math.isfinite(float(r.value)) else round(float(r.value), 3)
        for r in df_sorted.itertuples(index=False)
    ]
    unit = catalog.get(metric_id).ucum_unit
    label = _metric_display_label(catalog, metric_id, language)
    return {
        "title": f"{label} ({window_days}d)",
        "chart_type": "line",
        "x_labels": x_labels,
        "series": [{"name": label, "unit": unit, "data": vals}],
        "subtitle": f"{len(x_labels)} pts" if language == "en" else f"{len(x_labels)} puntos",
    }


def _build_peak_month_snapshot(
    *,
    tool_id: str,
    store: DuckDBStore,
    catalog: Catalog,
    as_of: date,
    target_metric: str = "vo2max.est",
    context_metrics: Sequence[str] = (
        "weight.kg",
        "body.fat.pct",
        "body.muscle.kg",
        "body.lean.kg",
    ),
    lab_metric: str = "lab.hdl",
    language: str = "en",
) -> tuple[dict[str, Any], str, list[dict[str, Any]]]:
    lang = "es" if language == "es" else "en"
    valid_target = target_metric if target_metric in catalog else "vo2max.est"
    valid_context = [m for m in context_metrics if m in catalog]
    frames = store.daily_frames([valid_target, *valid_context], as_of_day=as_of, window_days=3650)

    target_df = frames.get(valid_target)
    if target_df is None or target_df.empty:
        return (
            {
                "tool_id": tool_id,
                "target_metric": valid_target,
                "found": False,
                "reason": "no_target_observations",
            },
            f"{valid_target}: 0 observations",
            [],
        )

    tdf = target_df.copy()
    tdf["month"] = tdf["ts"].dt.strftime("%Y-%m")
    monthly = (
        tdf.groupby("month", sort=True)["value"]
        .agg(["mean", "max", "count"])
        .reset_index()
        .sort_values("month")
    )
    if monthly.empty:
        return (
            {"tool_id": tool_id, "target_metric": valid_target, "found": False},
            f"{valid_target}: no monthly aggregates",
            [],
        )

    peak_row = monthly.sort_values(["mean", "max", "month"], ascending=[False, False, False]).iloc[
        0
    ]
    peak_month = str(peak_row["month"])
    peak_mean = round(float(peak_row["mean"]), 2)
    peak_max = round(float(peak_row["max"]), 2)
    peak_n = int(peak_row["count"])
    target_unit = catalog.get(valid_target).ucum_unit
    target_label = _metric_display_label(catalog, valid_target, lang)

    year_s, month_s = peak_month.split("-")
    peak_mid = date(int(year_s), int(month_s), 15)

    body_comp: list[dict[str, Any]] = []
    for cm in valid_context:
        cdf = frames.get(cm)
        if cdf is None or cdf.empty:
            continue
        sub = cdf[cdf["ts"].dt.strftime("%Y-%m") == peak_month]
        if sub.empty:
            continue
        vals = [
            float(v) for v in sub["value"].tolist() if v is not None and math.isfinite(float(v))
        ]
        if not vals:
            continue
        body_comp.append(
            {
                "metric_id": cm,
                "label": _metric_display_label(catalog, cm, lang),
                "unit": catalog.get(cm).ucum_unit,
                "mean": round(sum(vals) / len(vals), 2),
                "min": round(min(vals), 2),
                "max": round(max(vals), 2),
                "n_days": len(vals),
            }
        )

    closest_lab: dict[str, Any] | None = None
    lab_history: list[dict[str, Any]] = []
    if lab_metric in catalog:
        labs_df = store.lab_series([lab_metric])
        if not labs_df.empty:
            best_dist: int | None = None
            for row in labs_df.sort_values("reported_at").itertuples(index=False):
                rep_date = row.reported_at.date()
                val = round(float(row.value), 3)
                lab_history.append(
                    {"date": rep_date.isoformat(), "value": val, "unit": str(row.unit)}
                )
                dist = abs((rep_date - peak_mid).days)
                if best_dist is None or dist < best_dist:
                    best_dist = dist
                    closest_lab = {
                        "metric_id": lab_metric,
                        "label": _metric_display_label(catalog, lab_metric, lang),
                        "value": val,
                        "unit": str(row.unit),
                        "reported_at": rep_date.isoformat(),
                        "days_from_peak_month": dist,
                    }

    charts: list[dict[str, Any]] = [
        {
            "title": (
                f"{target_label} — promedio mensual"
                if lang == "es"
                else f"{target_label} — monthly average"
            ),
            "chart_type": "line",
            "x_labels": [str(r.month) for r in monthly.itertuples(index=False)],
            "series": [
                {
                    "name": target_label,
                    "unit": target_unit,
                    "data": [round(float(r.mean), 2) for r in monthly.itertuples(index=False)],
                }
            ],
            "subtitle": (
                f"Mes máximo: {peak_month} ({peak_mean} {target_unit})"
                if lang == "es"
                else f"Peak month: {peak_month} ({peak_mean} {target_unit})"
            ),
        }
    ]
    if body_comp:
        charts.append(
            {
                "title": (
                    f"Composición corporal en {peak_month}"
                    if lang == "es"
                    else f"Body composition in {peak_month}"
                ),
                "chart_type": "bar",
                "x_labels": [f"{item['label']} ({item['unit']})" for item in body_comp],
                "series": [
                    {
                        "name": peak_month,
                        "unit": "",
                        "data": [float(item["mean"]) for item in body_comp],
                    }
                ],
                "subtitle": (
                    "Promedios mensuales registrados"
                    if lang == "es"
                    else "Recorded monthly averages"
                ),
            }
        )
    if lab_history:
        lab_label = _metric_display_label(catalog, lab_metric, lang)
        lab_unit = lab_history[0]["unit"]
        charts.append(
            {
                "title": (
                    f"{lab_label} — analíticas registradas"
                    if lang == "es"
                    else f"{lab_label} — recorded lab results"
                ),
                "chart_type": "bar",
                "x_labels": [item["date"] for item in lab_history],
                "series": [
                    {
                        "name": lab_label,
                        "unit": lab_unit,
                        "data": [float(item["value"]) for item in lab_history],
                    }
                ],
                "subtitle": (
                    f"Más cercana a {peak_month}: {closest_lab['reported_at']} ({closest_lab['value']} {lab_unit})"
                    if closest_lab and lang == "es"
                    else (
                        f"Closest to {peak_month}: {closest_lab['reported_at']} ({closest_lab['value']} {lab_unit})"
                        if closest_lab
                        else None
                    )
                ),
            }
        )

    out = {
        "tool_id": tool_id,
        "found": True,
        "target_metric": valid_target,
        "target_unit": target_unit,
        "peak_month": peak_month,
        "peak_monthly_mean": peak_mean,
        "peak_monthly_max": peak_max,
        "peak_n_days": peak_n,
        "body_composition": body_comp,
        "closest_lab": closest_lab,
    }
    summary = f"{valid_target} peak={peak_month} ({peak_mean} {target_unit}), {len(body_comp)} body metrics"
    return out, summary, charts


def _format_peak_month_answer(snapshot: dict[str, Any], language: str) -> str:
    lang = "es" if language == "es" else "en"
    if not snapshot.get("found"):
        return (
            "No se encontraron mediciones registradas de VO2 max para identificar un mes máximo."
            if lang == "es"
            else "No recorded VO2 max observations were found to identify a peak month."
        )
    pm, p_mean, p_max, unit = (
        snapshot["peak_month"],
        snapshot["peak_monthly_mean"],
        snapshot["peak_monthly_max"],
        snapshot["target_unit"],
    )
    body_comp = snapshot.get("body_composition") or []
    lab = snapshot.get("closest_lab")
    bc_txt = ", ".join(
        f"{item['label']}: {item['mean']} {item['unit']} (n={item['n_days']}d)"
        for item in body_comp
    )
    if lang == "es":
        parts = [
            f"Los datos disponibles sugieren que el mes con mayor VO2 max registrado fue {pm} "
            f"(promedio mensual {p_mean} {unit}, máximo {p_max} {unit}).",
            f"En {pm}, las mediciones de composición corporal fueron: {bc_txt}."
            if body_comp
            else f"No hay mediciones de composición corporal registradas en {pm}.",
            f"El registro de laboratorio más cercano de {lab['label']} fue el {lab['reported_at']} "
            f"con un valor de {lab['value']} {lab['unit']} (a {lab['days_from_peak_month']} días del punto medio del mes)."
            if lab
            else "No se encontraron registros confirmados de HDL en las analíticas.",
            "Estas observaciones son únicamente descriptivas y no implican causalidad ni interpretación clínica.",
        ]
        return " ".join(parts)
    parts = [
        f"The available data suggests that the month with the highest recorded VO2 max was {pm} "
        f"(monthly average {p_mean} {unit}, peak {p_max} {unit}).",
        f"During {pm}, recorded body composition averages were: {bc_txt}."
        if body_comp
        else f"No body composition observations were recorded during {pm}.",
        f"The closest recorded {lab['label']} lab result was on {lab['reported_at']} "
        f"at {lab['value']} {lab['unit']} ({lab['days_from_peak_month']} days from mid-{pm})."
        if lab
        else "No confirmed HDL laboratory records were found.",
        "These observations are purely descriptive and do not imply causation or medical interpretation.",
    ]
    return " ".join(parts)


def _is_peak_vo2_question(question: str) -> bool:
    q = (question or "").lower()
    return "vo2" in q and any(
        tok in q
        for tok in ("body", "compos", "hdl", "weight", "fat", "muscle", "peso", "grasa", "muscul")
    )


def _wants_visual(question: str) -> bool:
    q = (question or "").lower()
    return any(tok in q for tok in ("visual", "chart", "graph", "plot", "gráfic", "grafic"))


def _build_artifact_telemetry(
    *,
    tool_id: str,
    store: DuckDBStore,
    catalog: Catalog,
    packet: EvidencePacket,
    metric_ids: Sequence[str] | None = None,
) -> tuple[dict[str, Any], str]:
    """Compute read-only sampling gaps, source transitions, and weekday/weekend skew."""
    as_of = packet.window.to
    win_days = max(14, (packet.window.to - packet.window.from_).days + 1)
    candidates = [m for m in (metric_ids or []) if m in catalog]
    if not candidates:
        candidates = [
            m
            for m in dict.fromkeys(
                [
                    *(f.metric_id for f in packet.findings if f.metric_id),
                    *(f.a for f in packet.findings if f.a),
                    *(f.b for f in packet.findings if f.b),
                ]
            )
            if m in catalog
        ][:4]

    frames = (
        store.daily_frames(candidates, as_of_day=as_of, window_days=win_days) if candidates else {}
    )
    metrics_info: list[dict[str, Any]] = []
    for mid in candidates:
        df = frames.get(mid)
        if df is None or df.empty:
            metrics_info.append({"metric_id": mid, "n_days": 0, "coverage": 0.0})
            continue
        sorted_df = df.sort_values("ts")
        days = sorted_df["ts"].dt.date.tolist()
        max_gap = max(
            ((days[idx] - days[idx - 1]).days - 1 for idx in range(1, len(days))),
            default=0,
        )
        sources = sorted({str(s) for s in sorted_df["source_system"].tolist() if s})
        wk_mask = sorted_df["ts"].dt.dayofweek >= 5
        wkday_vals = sorted_df.loc[~wk_mask, "value"].dropna().astype(float).tolist()
        wkend_vals = sorted_df.loc[wk_mask, "value"].dropna().astype(float).tolist()
        metrics_info.append(
            {
                "metric_id": mid,
                "n_days": len(days),
                "coverage": round(len(days) / win_days, 3),
                "longest_gap_days": max_gap,
                "sources": sources,
                "multi_source": len(sources) > 1,
                "weekday_count": len(wkday_vals),
                "weekend_count": len(wkend_vals),
                "weekday_mean": round(sum(wkday_vals) / len(wkday_vals), 2) if wkday_vals else None,
                "weekend_mean": round(sum(wkend_vals) / len(wkend_vals), 2) if wkend_vals else None,
            }
        )

    outlier_count = sum(1 for f in packet.findings if f.type == "outlier")
    labs_df = store.lab_series(as_of_day=as_of)
    latest_lab_gap_days = (
        abs((as_of - labs_df["reported_at"].max().date()).days) if not labs_df.empty else None
    )
    payload = {
        "tool_id": tool_id,
        "window_days": win_days,
        "outlier_findings_count": outlier_count,
        "latest_lab_gap_days": latest_lab_gap_days,
        "metrics": metrics_info,
    }
    return payload, f"artifacts for {len(metrics_info)} metric(s), {outlier_count} outlier(s)"


def _execute_tool(
    tool: ToolCallSpec,
    *,
    tool_id: str,
    store: DuckDBStore,
    catalog: Catalog,
    packet: EvidencePacket,
    ref_catalog: ReferenceCatalog | None,
    language: str,
    collected_charts: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], str]:
    args = tool.arguments or {}
    as_of = packet.window.to
    if tool.name == "inspect_data_artifacts":
        raw_metrics = args.get("metric_ids")
        mids = [str(m) for m in raw_metrics] if isinstance(raw_metrics, list) else None
        return _build_artifact_telemetry(
            tool_id=tool_id, store=store, catalog=catalog, packet=packet, metric_ids=mids
        )
    if tool.name == "get_peak_month_snapshot":
        ctx = args.get("context_metrics")
        ctx_list = (
            [str(x) for x in ctx]
            if isinstance(ctx, list) and ctx
            else ["weight.kg", "body.fat.pct", "body.muscle.kg", "body.lean.kg"]
        )
        out, summary, charts = _build_peak_month_snapshot(
            tool_id=tool_id,
            store=store,
            catalog=catalog,
            as_of=as_of,
            target_metric=str(args.get("target_metric") or "vo2max.est"),
            context_metrics=ctx_list,
            lab_metric=str(args.get("lab_metric") or "lab.hdl"),
            language=language,
        )
        if collected_charts is not None and charts:
            collected_charts.extend(charts)
        return out, summary
    if tool.name == "get_metric_series":
        metric_id = str(args.get("metric_id") or "")
        win = _safe_int(args.get("window_days"), 90)
        if metric_id not in catalog:
            return {"error": f"unknown metric_id {metric_id!r}"}, f"{metric_id}: unknown metric"
        df = store.daily_frames([metric_id], as_of_day=as_of, window_days=win).get(metric_id)
        if df is None or df.empty:
            return {"metric_id": metric_id, "points": 0}, f"{metric_id}: 0 points"
        vals = [float(v) for v in df["value"].tolist() if v is not None and math.isfinite(float(v))]
        if not vals:
            return {"metric_id": metric_id, "points": 0}, f"{metric_id}: 0 finite points"
        res = {
            "tool_id": tool_id,
            "metric_id": metric_id,
            "unit": catalog.get(metric_id).ucum_unit,
            "points": len(vals),
            "first": round(vals[0], 3),
            "last": round(vals[-1], 3),
            "min": round(min(vals), 3),
            "max": round(max(vals), 3),
            "mean": round(sum(vals) / len(vals), 3),
        }
        if collected_charts is not None:
            chart = _build_series_chart(
                store, catalog, metric_id, as_of=as_of, window_days=win, language=language
            )
            if chart is not None:
                collected_charts.append(chart)
        return res, f"{metric_id}: {len(vals)} pts, mean={res['mean']}, last={res['last']}"
    if tool.name == "get_trends":
        metric_id = str(args.get("metric_id") or "")
        rows = [
            f.model_dump(mode="json", exclude_none=True)
            for f in packet.findings
            if f.type == "trend" and (not metric_id or f.metric_id == metric_id)
        ]
        return {"tool_id": tool_id, "trends": rows[:10]}, f"{len(rows)} trend row(s)"
    if tool.name == "compare_periods":
        metric_id = str(args.get("metric_id") or "")
        days = _safe_int(args.get("days"), 30, lo=7, hi=180)
        if metric_id not in catalog:
            return {"error": f"unknown metric_id {metric_id!r}"}, f"{metric_id}: unknown metric"
        df = store.daily_frames([metric_id], as_of_day=as_of, window_days=days * 2).get(metric_id)
        if df is None or df.empty:
            return {"metric_id": metric_id, "n_a": 0, "n_b": 0}, f"{metric_id}: insufficient data"
        b_end = as_of
        b_start = b_end - timedelta(days=days - 1)
        a_end = b_start - timedelta(days=1)
        comp = compare_periods(
            df,
            metric_id,
            period_a_start=a_end - timedelta(days=days - 1),
            period_a_end=a_end,
            period_b_start=b_start,
            period_b_end=b_end,
        )
        res = {
            "tool_id": tool_id,
            "metric_id": metric_id,
            "n_a": comp.n_a,
            "n_b": comp.n_b,
            "median_a": None if comp.median_a is None else round(comp.median_a, 3),
            "median_b": None if comp.median_b is None else round(comp.median_b, 3),
            "hodges_lehmann_shift": None
            if comp.hodges_lehmann_shift is None
            else round(comp.hodges_lehmann_shift, 3),
            "cliffs_delta": None if comp.cliffs_delta is None else round(comp.cliffs_delta, 3),
        }
        return res, f"{metric_id}: shift={res['hodges_lehmann_shift']}"
    if tool.name == "get_correlations":
        rows = [
            f.model_dump(mode="json", exclude_none=True)
            for f in packet.findings
            if f.type == "correlation"
        ]
        return {"tool_id": tool_id, "correlations": rows[:10]}, f"{len(rows)} association(s)"
    if tool.name == "list_labs":
        df = store.lab_series(as_of_day=as_of)
        if df.empty:
            return {"tool_id": tool_id, "labs": []}, "0 lab rows"
        rows = [
            {
                "metric_id": str(r.metric_id),
                "value": round(float(r.value), 3),
                "unit": str(r.unit),
                "reported_at": str(r.reported_at)[:10],
            }
            for r in df.tail(15).itertuples(index=False)
        ]
        return {"tool_id": tool_id, "labs": rows}, f"{len(rows)} lab row(s)"

    if tool.name == "execute_analytics_plan":
        try:
            plan = AnalyticsPlan.model_validate(args)
        except Exception as exc:
            return {"tool_id": tool_id, "error": str(exc)}, f"invalid plan: {exc}"
        return execute_analytics_plan(
            plan,
            tool_id=tool_id,
            store=store,
            catalog=catalog,
            packet=packet,
            ref_catalog=ref_catalog,
            language=language,
            collected_charts=collected_charts,
        )

    topic = str(args.get("topic_id") or "")
    entry = ref_catalog.get(topic) if ref_catalog is not None else None
    if entry is None and ref_catalog is not None and (args.get("query") or topic):
        matches = ref_catalog.search(str(args.get("query") or topic), language=language, limit=4)
        if matches:
            return (
                {
                    "tool_id": tool_id,
                    "citation_scope": "reference_only_not_data_evidence",
                    "topics": [
                        {"ref_id": f"ref{i}", **m.as_dict(language)}
                        for i, m in enumerate(matches, start=1)
                    ],
                },
                f"{len(matches)} educational topic(s) matched",
            )
    if entry is None:
        return {"tool_id": tool_id, "topic_id": topic, "found": False}, f"{topic}: not found"
    return {"tool_id": tool_id, **entry.as_dict(language)}, f"reference loaded for {topic}"


def execute_analytics_plan(
    plan: AnalyticsPlan,
    *,
    tool_id: str,
    store: DuckDBStore,
    catalog: Catalog,
    packet: EvidencePacket,
    ref_catalog: ReferenceCatalog | None,
    language: str,
    collected_charts: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], str]:
    """Execute one typed `AnalyticsPlan` deterministically (read-only, capped <= 60 rows)."""
    as_of = packet.window.to
    mids = [m for m in plan.metric_ids if m in catalog][:6]

    if plan.op == "search_references":
        q = plan.query or " ".join(plan.metric_ids)
        matches = ref_catalog.search(q, language=language, limit=5) if ref_catalog else []
        topics = [
            {"ref_id": f"ref{i}", **m.as_dict(language)} for i, m in enumerate(matches, start=1)
        ]
        return (
            {
                "tool_id": tool_id,
                "op": plan.op,
                "citation_scope": "reference_only_not_data_evidence",
                "query": q,
                "topics": topics,
            },
            f"{len(topics)} reference topic(s) for {q!r}",
        )

    if plan.op == "peak_month":
        target = mids[0] if mids else "vo2max.est"
        out, summary, charts = _build_peak_month_snapshot(
            tool_id=tool_id,
            store=store,
            catalog=catalog,
            as_of=as_of,
            target_metric=target,
            language=language,
        )
        if collected_charts is not None and charts:
            collected_charts.extend(charts)
        return out, summary

    if plan.op == "correlations":
        return _execute_tool(
            ToolCallSpec(name="get_correlations", arguments={}),
            tool_id=tool_id,
            store=store,
            catalog=catalog,
            packet=packet,
            ref_catalog=ref_catalog,
            language=language,
        )

    if plan.op == "labs_history":
        df = store.lab_series(metric_ids=mids or None, as_of_day=as_of)
        if df.empty:
            return {"tool_id": tool_id, "op": plan.op, "labs": []}, "0 lab rows"
        rows = [
            {
                "metric_id": str(r.metric_id),
                "value": round(float(r.value), 3),
                "unit": str(r.unit),
                "reported_at": str(r.reported_at)[:10],
            }
            for r in df.tail(60).itertuples(index=False)
        ]
        return {"tool_id": tool_id, "op": plan.op, "labs": rows}, f"{len(rows)} lab row(s)"

    if plan.op == "period_compare":
        target = (
            mids[0] if mids else next((f.metric_id for f in packet.findings if f.metric_id), "")
        )
        if not target:
            return {"tool_id": tool_id, "op": plan.op, "n_a": 0, "n_b": 0}, "no metric to compare"
        return _execute_tool(
            ToolCallSpec(
                name="compare_periods",
                arguments={"metric_id": target, "days": plan.period_days},
            ),
            tool_id=tool_id,
            store=store,
            catalog=catalog,
            packet=packet,
            ref_catalog=ref_catalog,
            language=language,
        )

    if plan.op == "artifact_telemetry":
        return _build_artifact_telemetry(
            tool_id=tool_id,
            store=store,
            catalog=catalog,
            packet=packet,
            metric_ids=mids or None,
        )

    if plan.op == "weekday_split":
        if not mids:
            mids = [
                m
                for m in dict.fromkeys(
                    f.metric_id for f in packet.findings if f.metric_id and f.metric_id in catalog
                )
            ][:4]
        frames = (
            store.daily_frames(mids, as_of_day=as_of, window_days=plan.window_days) if mids else {}
        )
        splits: list[dict[str, Any]] = []
        for mid in mids:
            df = frames.get(mid)
            if df is None or df.empty:
                continue
            wk_mask = df["ts"].dt.dayofweek >= 5
            wkday_vals = [
                float(v)
                for v in df.loc[~wk_mask, "value"].dropna().tolist()
                if math.isfinite(float(v))
            ]
            wkend_vals = [
                float(v)
                for v in df.loc[wk_mask, "value"].dropna().tolist()
                if math.isfinite(float(v))
            ]
            splits.append(
                {
                    "metric_id": mid,
                    "unit": catalog.get(mid).ucum_unit,
                    "weekday_n": len(wkday_vals),
                    "weekend_n": len(wkend_vals),
                    "weekday_mean": round(statistics.fmean(wkday_vals), 2) if wkday_vals else None,
                    "weekend_mean": round(statistics.fmean(wkend_vals), 2) if wkend_vals else None,
                    "weekday_median": (
                        round(statistics.median(wkday_vals), 2) if wkday_vals else None
                    ),
                    "weekend_median": (
                        round(statistics.median(wkend_vals), 2) if wkend_vals else None
                    ),
                }
            )
        return (
            {"tool_id": tool_id, "op": plan.op, "window_days": plan.window_days, "splits": splits},
            f"weekday split for {len(splits)} metric(s)",
        )

    # Default: "series_summary"
    if not mids:
        mids = [
            m
            for m in dict.fromkeys(
                f.metric_id for f in packet.findings if f.metric_id and f.metric_id in catalog
            )
        ][:3]
    frames = store.daily_frames(mids, as_of_day=as_of, window_days=plan.window_days) if mids else {}
    summaries: list[dict[str, Any]] = []
    for mid in mids:
        df = frames.get(mid)
        if df is None or df.empty:
            continue
        vals = [float(v) for v in df["value"].tolist() if v is not None and math.isfinite(float(v))]
        if not vals:
            continue
        bucket_points: list[dict[str, Any]] = []
        if plan.group_by != "day":
            fmt = "%Y-%W" if plan.group_by == "week" else "%Y-%m"
            tmp = df.copy()
            tmp["bucket"] = tmp["ts"].dt.strftime(fmt)
            grouped = tmp.groupby("bucket", sort=True)["value"].mean().tail(60)
            bucket_points = [
                {"period": str(idx), "mean": round(float(val), 2)}
                for idx, val in grouped.items()
                if math.isfinite(float(val))
            ]
        summaries.append(
            {
                "metric_id": mid,
                "unit": catalog.get(mid).ucum_unit,
                "points": len(vals),
                "first": round(vals[0], 3),
                "last": round(vals[-1], 3),
                "min": round(min(vals), 3),
                "max": round(max(vals), 3),
                "mean": round(sum(vals) / len(vals), 3),
                "grouped": bucket_points,
            }
        )
        if collected_charts is not None:
            ch = _build_series_chart(
                store,
                catalog,
                mid,
                as_of=as_of,
                window_days=min(plan.window_days, 365),
                language=language,
            )
            if ch is not None:
                collected_charts.append(ch)
    return (
        {"tool_id": tool_id, "op": plan.op, "window_days": plan.window_days, "series": summaries},
        f"series summary for {len(summaries)} metric(s)",
    )


_EVIDENCE_PRIORITY = {
    "correlation": 0,
    "trend": 1,
    "change_point": 2,
    "lab": 3,
    "outlier": 4,
    "gap": 5,
}


def _finding_rank(f: Any) -> tuple[int, float, str]:
    rank = _EVIDENCE_PRIORITY.get(f.type, 9)
    strength = 0.0
    if f.type == "correlation" and f.rho_partial is not None:
        strength = abs(float(f.rho_partial))
    elif f.type == "trend" and f.slope_per_30d is not None:
        strength = abs(float(f.slope_per_30d))
    elif f.type == "change_point" and f.delta is not None:
        strength = abs(float(f.delta))
    elif f.type == "outlier" and f.z_or_score is not None:
        strength = abs(float(f.z_or_score))
    return (rank, -strength, str(f.id))


def _build_evidence_rows(packet: EvidencePacket, *, limit: int = 24) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for f in sorted(packet.findings, key=_finding_rank)[:limit]:
        if f.type == "trend":
            summary = f"{f.metric_id}: {f.verdict}, slope={f.slope_per_30d}/30d"
        elif f.type == "change_point":
            summary = f"{f.metric_id}: shift on {f.cp_date}, delta={f.delta}"
        elif f.type == "correlation":
            summary = f"{f.a} vs {f.b}: observational rho={f.rho_partial}, lag={f.lag_days}d"
        elif f.type == "lab":
            summary = f"lab {f.metric_id}: {f.value} {f.unit}"
        else:
            summary = f"{f.type} {f.metric_id or ''} value={f.value or f.z_or_score}"
        rows.append({"id": f.id, "type": f.type, "summary": summary.strip()})
    return rows


__all__ = [
    "ToolTrace",
    "_build_artifact_telemetry",
    "_build_evidence_rows",
    "_build_peak_month_snapshot",
    "_build_series_chart",
    "_execute_tool",
    "_format_peak_month_answer",
    "_is_peak_vo2_question",
    "_wants_visual",
    "execute_analytics_plan",
]
