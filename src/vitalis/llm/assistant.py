"""Multi-turn ChatGPT-style conversational Data Assistant over local DuckDB + compliance firewall.

Fixes over v1:
- Gate 1 deterministic non-medical refusal runs BEFORE any `no_data` check.
- Registers every numeric value returned by read-only DuckDB tools into `allowed_numbers` and
  `slot_map` (`ScopedEvidenceLedger`) so quoting tool results ALWAYS passes Gate 2 verification.
- Supports multi-turn conversation history, tool call transparency, static educational references,
  and graceful deterministic fallback when no local LLM is reachable.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from vitalis.analytics import EvidencePacket, compare_periods, narrative_input
from vitalis.canonical import Catalog, DuckDBStore
from vitalis.references import ReferenceCatalog

from .client import GatewayError, LLMGateway
from .fallback import build_deterministic_chat_answer
from .policy import classify_prohibited_intent, refusal_message
from .prompts import build_assistant_messages, build_research_preview_messages
from .scrubber import contains_pii, scrub
from .structured import (
    MEDICAL_DISCLAIMERS,
    RELIABILITY_WARNINGS,
    RESEARCH_PREVIEW_NOTICES,
    ChatDecision,
    ComplianceAuditSummary,
    DataQueryAnswer,
    LiteratureCard,
    ResearchChatDecision,
    ResearchPreviewAnswer,
    ToolCallSpec,
    build_slot_map,
    finalize_chat_answer,
    validate_chat_answer,
    validate_research_preview,
)


@dataclass(slots=True)
class ToolTrace:
    tool_id: str
    name: str
    arguments: dict[str, Any]
    summary: str


@dataclass(slots=True)
class AssistantResult:
    answer: DataQueryAnswer
    tool_traces: list[ToolTrace] = field(default_factory=list)
    references: list[dict[str, object]] = field(default_factory=list)
    charts: list[dict[str, Any]] = field(default_factory=list)
    research_preview: ResearchPreviewAnswer | None = None
    compliance_audit: ComplianceAuditSummary | None = None
    model_id: str = "deterministic"
    repaired: bool = False
    regenerated: int = 0


_ISO_DATE_STR_RE = re.compile(r"^\d{4}-\d{2}(?:-\d{2})?$")


def _register_numbers(obj: Any, allowed: set[float]) -> None:
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        val = float(obj)
        if math.isfinite(val):
            allowed.add(val)
            allowed.add(round(val, 1))
            allowed.add(float(round(val)))
    elif isinstance(obj, str):
        if _ISO_DATE_STR_RE.match(obj.strip()):
            return
    elif isinstance(obj, list):
        for item in obj:
            _register_numbers(item, allowed)
    elif isinstance(obj, Mapping):
        for v in obj.values():
            _register_numbers(v, allowed)


def _safe_int(raw: Any, default: int, *, lo: int = 7, hi: int = 365) -> int:
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, val))


def _metric_display_label(catalog: Catalog, metric_id: str, language: str) -> str:
    if metric_id not in catalog:
        return metric_id
    m = catalog.get(metric_id)
    return (m.label_es if language == "es" else m.label_en) or metric_id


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
    query_metrics = [valid_target, *valid_context]
    frames = store.daily_frames(query_metrics, as_of_day=as_of, window_days=3650)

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
                    {
                        "date": rep_date.isoformat(),
                        "value": val,
                        "unit": str(row.unit),
                    }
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
    peak_month = snapshot["peak_month"]
    peak_mean = snapshot["peak_monthly_mean"]
    peak_max = snapshot["peak_monthly_max"]
    unit = snapshot["target_unit"]
    body_comp = snapshot.get("body_composition") or []
    lab = snapshot.get("closest_lab")

    if lang == "es":
        parts = [
            f"Los datos disponibles sugieren que el mes con mayor VO2 max registrado fue {peak_month} "
            f"(promedio mensual {peak_mean} {unit}, máximo {peak_max} {unit})."
        ]
        if body_comp:
            bc_txt = ", ".join(
                f"{item['label']}: {item['mean']} {item['unit']} (n={item['n_days']}d)"
                for item in body_comp
            )
            parts.append(
                f"En {peak_month}, las mediciones de composición corporal fueron: {bc_txt}."
            )
        else:
            parts.append(f"No hay mediciones de composición corporal registradas en {peak_month}.")
        if lab:
            parts.append(
                f"El registro de laboratorio más cercano de {lab['label']} fue el {lab['reported_at']} "
                f"con un valor de {lab['value']} {lab['unit']} (a {lab['days_from_peak_month']} días del punto medio del mes)."
            )
        else:
            parts.append("No se encontraron registros confirmados de HDL en las analíticas.")
        parts.append(
            "Estas observaciones son únicamente descriptivas y no implican causalidad ni interpretación clínica."
        )
        return " ".join(parts)

    parts = [
        f"The available data suggests that the month with the highest recorded VO2 max was {peak_month} "
        f"(monthly average {peak_mean} {unit}, peak {peak_max} {unit})."
    ]
    if body_comp:
        bc_txt = ", ".join(
            f"{item['label']}: {item['mean']} {item['unit']} (n={item['n_days']}d)"
            for item in body_comp
        )
        parts.append(f"During {peak_month}, recorded body composition averages were: {bc_txt}.")
    else:
        parts.append(f"No body composition observations were recorded during {peak_month}.")
    if lab:
        parts.append(
            f"The closest recorded {lab['label']} lab result was on {lab['reported_at']} "
            f"at {lab['value']} {lab['unit']} ({lab['days_from_peak_month']} days from mid-{peak_month})."
        )
    else:
        parts.append("No confirmed HDL laboratory records were found.")
    parts.append(
        "These observations are purely descriptive and do not imply causation or medical interpretation."
    )
    return " ".join(parts)


def _is_peak_vo2_question(question: str) -> bool:
    q = (question or "").lower()
    has_vo2 = "vo2" in q
    has_context = any(
        tok in q
        for tok in ("body", "compos", "hdl", "weight", "fat", "muscle", "peso", "grasa", "muscul")
    )
    return has_vo2 and has_context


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
        max_gap = 0
        for idx in range(1, len(days)):
            gap = (days[idx] - days[idx - 1]).days - 1
            if gap > max_gap:
                max_gap = gap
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
    latest_lab_gap_days: int | None = None
    if not labs_df.empty:
        latest_lab = labs_df["reported_at"].max().date()
        latest_lab_gap_days = abs((as_of - latest_lab).days)

    payload = {
        "tool_id": tool_id,
        "window_days": win_days,
        "outlier_findings_count": outlier_count,
        "latest_lab_gap_days": latest_lab_gap_days,
        "metrics": metrics_info,
    }
    summary = f"artifacts for {len(metrics_info)} metric(s), {outlier_count} outlier(s)"
    return payload, summary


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
            tool_id=tool_id,
            store=store,
            catalog=catalog,
            packet=packet,
            metric_ids=mids,
        )
    if tool.name == "get_peak_month_snapshot":
        target = str(args.get("target_metric") or "vo2max.est")
        ctx = args.get("context_metrics")
        ctx_list = (
            [str(x) for x in ctx]
            if isinstance(ctx, list) and ctx
            else ["weight.kg", "body.fat.pct", "body.muscle.kg", "body.lean.kg"]
        )
        lab = str(args.get("lab_metric") or "lab.hdl")
        out, summary, charts = _build_peak_month_snapshot(
            tool_id=tool_id,
            store=store,
            catalog=catalog,
            as_of=as_of,
            target_metric=target,
            context_metrics=ctx_list,
            lab_metric=lab,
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
        frames = store.daily_frames([metric_id], as_of_day=as_of, window_days=win)
        df = frames.get(metric_id)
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
        frames = store.daily_frames([metric_id], as_of_day=as_of, window_days=days * 2)
        df = frames.get(metric_id)
        if df is None or df.empty:
            return {"metric_id": metric_id, "n_a": 0, "n_b": 0}, f"{metric_id}: insufficient data"
        b_end = as_of
        b_start = b_end - timedelta(days=days - 1)
        a_end = b_start - timedelta(days=1)
        a_start = a_end - timedelta(days=days - 1)
        comp = compare_periods(
            df,
            metric_id,
            period_a_start=a_start,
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

    # get_educational_references
    topic = str(args.get("topic_id") or "")
    entry = ref_catalog.get(topic) if ref_catalog is not None else None
    if entry is None:
        return {"tool_id": tool_id, "topic_id": topic, "found": False}, f"{topic}: not found"
    return {
        "tool_id": tool_id,
        **entry.as_dict(language),
    }, f"reference loaded for {topic}"


def _build_evidence_rows(packet: EvidencePacket) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for f in packet.findings[:18]:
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


async def _run_research_preview_loop(
    *,
    question: str,
    history: Sequence[Mapping[str, str]],
    lang: str,
    gateway: LLMGateway | None,
    store: DuckDBStore,
    catalog: Catalog,
    packet: EvidencePacket,
    ref_catalog: ReferenceCatalog | None,
    payload: dict[str, Any],
    allowed: set[float],
    structural: set[float],
    evidence_ids: set[str],
    corr_ids: set[str],
    tentative_ids: set[str],
    slot_map: dict[str, str],
    max_tool_rounds: int,
    max_retries: int,
) -> AssistantResult:
    """Isolated Experimental AI Research Preview loop (no silent deterministic masquerade)."""
    if gateway is None:
        msg = (
            "La Vista Previa Experimental de Investigación IA requiere un servidor LLM local activo "
            "en loopback (por ejemplo, LM Studio u Ollama). Los análisis estadísticos estándar siguen disponibles sin conexión."
            if lang == "es"
            else "Experimental AI Research Preview requires a running local loopback LLM server "
            "(e.g., LM Studio or Ollama). Standard deterministic analytics remain available offline."
        )
        return AssistantResult(
            answer=DataQueryAnswer(
                answer=msg,
                epistemic_label="speculative_hypothesis",
                evidence_ids=[],
                reference_topics=[],
                reliability_warning=RELIABILITY_WARNINGS[lang],
                medical_disclaimer=MEDICAL_DISCLAIMERS[lang],
                language=lang,
                mode="experimental_unavailable",
                research_preview=True,
                preview_notice=RESEARCH_PREVIEW_NOTICES[lang],
            ),
            model_id="experimental-unavailable",
        )

    artifact_telemetry, artifact_summary = _build_artifact_telemetry(
        tool_id="a1",
        store=store,
        catalog=catalog,
        packet=packet,
    )
    evidence_ids.add("a1")
    _register_numbers(artifact_telemetry, allowed)
    tool_traces: list[ToolTrace] = [
        ToolTrace(
            tool_id="a1",
            name="inspect_data_artifacts",
            arguments={},
            summary=artifact_summary,
        )
    ]
    collected_charts: list[dict[str, Any]] = []
    available_topics = sorted(ref_catalog.entries.keys()) if ref_catalog is not None else []
    evidence_rows = _build_evidence_rows(packet)
    messages = build_research_preview_messages(
        question=question,
        history=history,
        packet_payload=payload,
        evidence_rows=evidence_rows,
        artifact_telemetry=artifact_telemetry,
        available_topics=available_topics,
        language=lang,
    )

    chat_cfg_temp = gateway.router.get("chat").temperature
    capped_temp = min(float(chat_cfg_temp), 0.4)
    tool_rounds = 0
    retries = 0
    repaired_any = False

    while True:
        try:
            structured = await gateway.complete_structured(
                role="chat",
                messages=messages,
                schema_model=ResearchChatDecision,
                temperature=capped_temp,
            )
        except GatewayError:
            msg = (
                "No se pudo conectar con el servidor LLM local para la Vista Previa Experimental. "
                "Comprueba tu servidor local o vuelve al modo estándar."
                if lang == "es"
                else "Could not reach the local LLM server for Experimental Research Preview. "
                "Check your local runtime or return to Standard Mode."
            )
            return AssistantResult(
                answer=DataQueryAnswer(
                    answer=msg,
                    epistemic_label="speculative_hypothesis",
                    evidence_ids=[],
                    reference_topics=[],
                    reliability_warning=RELIABILITY_WARNINGS[lang],
                    medical_disclaimer=MEDICAL_DISCLAIMERS[lang],
                    language=lang,
                    mode="experimental_unavailable",
                    research_preview=True,
                    preview_notice=RESEARCH_PREVIEW_NOTICES[lang],
                ),
                tool_traces=tool_traces,
                charts=collected_charts,
                model_id="experimental-unavailable",
                regenerated=retries,
            )

        repaired_any = repaired_any or structured.repaired
        decision: ResearchChatDecision = structured.obj

        if decision.tool_call is not None and tool_rounds < max_tool_rounds:
            tool_rounds += 1
            tid = f"t{tool_rounds}"
            tool_out, summary_txt = _execute_tool(
                decision.tool_call,
                tool_id=tid,
                store=store,
                catalog=catalog,
                packet=packet,
                ref_catalog=ref_catalog,
                language=lang,
                collected_charts=collected_charts,
            )
            evidence_ids.add(tid)
            _register_numbers(tool_out, allowed)
            for k, v in tool_out.items():
                if v is not None and not isinstance(v, (dict, list)):
                    slot_map[f"{tid}.{k}"] = str(v)
            tool_traces.append(
                ToolTrace(
                    tool_id=tid,
                    name=decision.tool_call.name,
                    arguments=dict(decision.tool_call.arguments),
                    summary=summary_txt,
                )
            )
            messages.append({"role": "assistant", "content": structured.completion.text})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"TOOL RESULT ({tid}; verified numbers, cite {tid!r} in evidence_ids):\n"
                        + json.dumps(tool_out, ensure_ascii=False, separators=(",", ":"))
                    ),
                }
            )
            continue

        if decision.preview is None:
            retries += 1
            if retries > max_retries:
                break
            messages.append({"role": "assistant", "content": structured.completion.text})
            messages.append(
                {
                    "role": "user",
                    "content": 'Provide final JSON with `"tool_call": null` and `"preview": {...}`.',
                }
            )
            continue

        draft = decision.preview
        if draft.language != lang:
            draft = draft.model_copy(update={"language": lang})

        hydrated, validation = validate_research_preview(
            draft,
            slot_map=slot_map,
            allowed_numbers=allowed,
            structural_numbers=structural,
            known_evidence_ids=evidence_ids,
            correlation_ids=corr_ids,
            tentative_ids=tentative_ids,
        )
        all_text_joined = "\n".join(
            [
                hydrated.observed_summary,
                *(h.hypothesis for h in hydrated.hypotheses),
                *(h.counter_evidence_or_limits for h in hydrated.hypotheses),
                *(h.next_data_check for h in hydrated.hypotheses),
                *(lit.general_concept for lit in hydrated.literature_topics),
                *hydrated.questions_for_professional,
            ]
        )
        if contains_pii(all_text_joined):
            retries += 1
            if retries > max_retries:
                break
            messages.append({"role": "assistant", "content": structured.completion.text})
            messages.append(
                {
                    "role": "user",
                    "content": "Remove personal identifiers and return valid ResearchChatDecision JSON.",
                }
            )
            continue

        if validation.ok:
            lit_cards: list[LiteratureCard] = []
            ref_dicts: list[dict[str, object]] = []
            seen_topics: set[str] = set()
            for lit in hydrated.literature_topics:
                entry = ref_catalog.get(lit.topic_id) if ref_catalog is not None else None
                if entry is None or lit.topic_id in seen_topics:
                    continue
                seen_topics.add(lit.topic_id)
                as_d = entry.as_dict(lang)
                lit_cards.append(
                    LiteratureCard(
                        topic_id=entry.topic_id,
                        title=str(as_d["title"]),
                        general_concept=lit.general_concept,
                        scope_note=str(as_d["scope_note"]),
                        sources=[dict(s) for s in as_d["sources"]],  # type: ignore[arg-type]
                    )
                )
                ref_dicts.append(as_d)

            preview_ans = ResearchPreviewAnswer(
                observed_summary=hydrated.observed_summary,
                observed_evidence_ids=list(hydrated.observed_evidence_ids),
                hypotheses=list(hydrated.hypotheses),
                literature_cards=lit_cards,
                questions_for_professional=list(hydrated.questions_for_professional),
                preview_notice=RESEARCH_PREVIEW_NOTICES[lang],
                reliability_warning=RELIABILITY_WARNINGS[lang],
                medical_disclaimer=MEDICAL_DISCLAIMERS[lang],
                language=lang,
            )
            cited_all = sorted(
                {
                    *hydrated.observed_evidence_ids,
                    *(eid for h in hydrated.hypotheses for eid in h.supporting_evidence_ids),
                }
            )
            audit = ComplianceAuditSummary(
                checked_numbers=validation.checked_numbers,
                citations_verified=len(cited_all),
                causal_violations=0,
                clinical_violations=0,
                retries=retries,
                loopback_only=True,
            )
            return AssistantResult(
                answer=DataQueryAnswer(
                    answer=hydrated.observed_summary,
                    epistemic_label="speculative_hypothesis",
                    evidence_ids=cited_all,
                    reference_topics=sorted(seen_topics),
                    reliability_warning=RELIABILITY_WARNINGS[lang],
                    medical_disclaimer=MEDICAL_DISCLAIMERS[lang],
                    language=lang,
                    mode="llm",
                    research_preview=True,
                    preview_notice=RESEARCH_PREVIEW_NOTICES[lang],
                ),
                tool_traces=tool_traces,
                references=ref_dicts,
                charts=collected_charts,
                research_preview=preview_ans,
                compliance_audit=audit,
                model_id=structured.completion.model_id,
                repaired=repaired_any,
                regenerated=retries,
            )

        retries += 1
        if retries > max_retries:
            break
        issues = [*validation.unsourced_numbers, *validation.policy_violations]
        messages.append({"role": "assistant", "content": structured.completion.text})
        messages.append(
            {
                "role": "user",
                "content": (
                    "Experimental compliance check failed ("
                    + ", ".join(issues[:8])
                    + "). Keep hypotheses strictly qualitative without unsourced numbers, "
                    "remove veiled diagnoses/prescriptions/citations/causal wording, and ensure "
                    "every professional question ends with '?'."
                ),
            }
        )

    blocked_msg = (
        "El borrador especulativo del modelo local fue bloqueado por los filtros de seguridad "
        "no médica tras varios intentos. Reformula la pregunta o vuelve al modo estándar."
        if lang == "es"
        else "The local model's speculative draft was blocked by non-medical safety and grounding "
        "checks after retries. Rephrase your exploratory question or switch back to Standard Mode."
    )
    return AssistantResult(
        answer=DataQueryAnswer(
            answer=blocked_msg,
            epistemic_label="speculative_hypothesis",
            evidence_ids=[],
            reference_topics=[],
            reliability_warning=RELIABILITY_WARNINGS[lang],
            medical_disclaimer=MEDICAL_DISCLAIMERS[lang],
            language=lang,
            mode="experimental_blocked",
            research_preview=True,
            preview_notice=RESEARCH_PREVIEW_NOTICES[lang],
        ),
        tool_traces=tool_traces,
        charts=collected_charts,
        model_id="experimental-blocked",
        repaired=repaired_any,
        regenerated=retries,
    )


async def run_assistant_chat(
    *,
    question: str,
    history: Sequence[Mapping[str, str]] = (),
    language: str = "en",
    gateway: LLMGateway | None,
    store: DuckDBStore,
    catalog: Catalog,
    packet: EvidencePacket | None,
    ref_catalog: ReferenceCatalog | None = None,
    research_preview: bool = False,
    max_tool_rounds: int = 3,
    max_retries: int = 2,
) -> AssistantResult:
    """Execute one conversational turn with Gate 1 refusal, tool loop, Gate 2 firewall & fallback."""
    lang = "es" if language == "es" else "en"
    clean_q = scrub(question).text

    # Gate 1: classify the question AND every history turn. Client-supplied assistant turns
    # are injected into the prompt too, so their role cannot exempt their content.
    history_user_text = "\n".join(scrub(str(turn.get("content") or "")).text for turn in history)
    refusal = classify_prohibited_intent(f"{clean_q}\n{history_user_text}")
    if refusal is not None:
        ans = DataQueryAnswer(
            answer=refusal_message(refusal, lang),
            epistemic_label="statistical_method_explanation",
            evidence_ids=[],
            reference_topics=[],
            reliability_warning=RELIABILITY_WARNINGS[lang],
            medical_disclaimer=MEDICAL_DISCLAIMERS[lang],
            language=lang,
            mode="refusal",
            research_preview=research_preview,
            preview_notice=RESEARCH_PREVIEW_NOTICES[lang] if research_preview else None,
        )
        return AssistantResult(answer=ans, model_id="policy-gate")

    if packet is None or not packet.findings:
        if research_preview:
            msg = (
                "No hay datos analizados aún para explorar en Vista Previa Experimental. Importa una exportación primero."
                if lang == "es"
                else "No analysed data is available yet for Experimental Research Preview. Import an export file first."
            )
            return AssistantResult(
                answer=DataQueryAnswer(
                    answer=msg,
                    epistemic_label="speculative_hypothesis",
                    evidence_ids=[],
                    reference_topics=[],
                    reliability_warning=RELIABILITY_WARNINGS[lang],
                    medical_disclaimer=MEDICAL_DISCLAIMERS[lang],
                    language=lang,
                    mode="experimental_unavailable",
                    research_preview=True,
                    preview_notice=RESEARCH_PREVIEW_NOTICES[lang],
                ),
                model_id="experimental-unavailable",
            )
        empty_msg = (
            "No hay datos analizados aún. Importa una exportación (o carga la demo sintética) primero."
            if lang == "es"
            else "No analysed data is available yet. Import an export file or load the synthetic demo first."
        )
        return AssistantResult(
            answer=DataQueryAnswer(
                answer=empty_msg,
                epistemic_label="observed_data",
                evidence_ids=[],
                reference_topics=[],
                reliability_warning=RELIABILITY_WARNINGS[lang],
                medical_disclaimer=MEDICAL_DISCLAIMERS[lang],
                language=lang,
                mode="deterministic",
            ),
            model_id="deterministic",
        )

    bundle = narrative_input(packet)
    payload = dict(bundle["payload"])
    allowed: set[float] = set(bundle["allowed_numbers"])
    structural: set[float] = set(bundle["structural_numbers"])
    evidence_ids: set[str] = set(bundle["evidence_ids"])
    corr_ids: set[str] = set(bundle["correlation_ids"])
    tentative_ids: set[str] = set(bundle["tentative_ids"])
    slot_map = build_slot_map(payload)

    if research_preview:
        return await _run_research_preview_loop(
            question=clean_q,
            history=history,
            lang=lang,
            gateway=gateway,
            store=store,
            catalog=catalog,
            packet=packet,
            ref_catalog=ref_catalog,
            payload=payload,
            allowed=allowed,
            structural=structural,
            evidence_ids=evidence_ids,
            corr_ids=corr_ids,
            tentative_ids=tentative_ids,
            slot_map=slot_map,
            max_tool_rounds=max_tool_rounds,
            max_retries=max_retries,
        )

    if gateway is None:
        if _is_peak_vo2_question(clean_q):
            snap, snap_summary, snap_charts = _build_peak_month_snapshot(
                tool_id="t1",
                store=store,
                catalog=catalog,
                as_of=packet.window.to,
                language=lang,
            )
            topics = ["vo2max.est", "weight.kg", "body.fat.pct", "lab.hdl"]
            refs = (
                [e.as_dict(lang) for e in ref_catalog.for_metrics(topics)]
                if ref_catalog is not None
                else []
            )
            ans = DataQueryAnswer(
                answer=_format_peak_month_answer(snap, lang),
                epistemic_label="observed_data",
                evidence_ids=["t1"],
                reference_topics=topics,
                reliability_warning=RELIABILITY_WARNINGS[lang],
                medical_disclaimer=MEDICAL_DISCLAIMERS[lang],
                language=lang,
                mode="deterministic",
            )
            return AssistantResult(
                answer=ans,
                tool_traces=[
                    ToolTrace(
                        tool_id="t1",
                        name="get_peak_month_snapshot",
                        arguments={"target_metric": "vo2max.est", "lab_metric": "lab.hdl"},
                        summary=snap_summary,
                    )
                ],
                references=refs,
                charts=snap_charts,
                model_id="deterministic",
            )

        det = build_deterministic_chat_answer(
            packet, question=clean_q, language=lang, reason="offline"
        )
        charts: list[dict[str, Any]] = []
        if _wants_visual(clean_q):
            for topic in det.reference_topics[:2]:
                ch = _build_series_chart(
                    store,
                    catalog,
                    topic,
                    as_of=packet.window.to,
                    window_days=90,
                    language=lang,
                )
                if ch is not None:
                    charts.append(ch)
        refs = (
            [e.as_dict(lang) for e in ref_catalog.for_metrics(det.reference_topics)]
            if ref_catalog is not None
            else []
        )
        return AssistantResult(answer=det, references=refs, charts=charts, model_id="deterministic")

    evidence_rows = _build_evidence_rows(packet)
    messages = build_assistant_messages(
        question=clean_q,
        history=history,
        packet_payload=payload,
        evidence_rows=evidence_rows,
        language=lang,
    )

    tool_traces: list[ToolTrace] = []
    collected_charts: list[dict[str, Any]] = []
    tool_rounds = 0
    retries = 0
    repaired_any = False

    while True:
        try:
            structured = await gateway.complete_structured(
                role="chat", messages=messages, schema_model=ChatDecision
            )
        except GatewayError as exc:
            err_msg = str(exc).lower()
            is_conn = any(
                tok in err_msg for tok in ("connect", "refused", "timeout", "query local models")
            )
            if _is_peak_vo2_question(clean_q):
                snap, snap_summary, snap_charts = _build_peak_month_snapshot(
                    tool_id="t1",
                    store=store,
                    catalog=catalog,
                    as_of=packet.window.to,
                    language=lang,
                )
                topics = ["vo2max.est", "weight.kg", "body.fat.pct", "lab.hdl"]
                refs = (
                    [e.as_dict(lang) for e in ref_catalog.for_metrics(topics)]
                    if ref_catalog is not None
                    else []
                )
                return AssistantResult(
                    answer=DataQueryAnswer(
                        answer=_format_peak_month_answer(snap, lang),
                        epistemic_label="observed_data",
                        evidence_ids=["t1"],
                        reference_topics=topics,
                        reliability_warning=RELIABILITY_WARNINGS[lang],
                        medical_disclaimer=MEDICAL_DISCLAIMERS[lang],
                        language=lang,
                        mode="deterministic",
                    ),
                    tool_traces=[
                        ToolTrace(
                            tool_id="t1",
                            name="get_peak_month_snapshot",
                            arguments={"target_metric": "vo2max.est", "lab_metric": "lab.hdl"},
                            summary=snap_summary,
                        )
                    ],
                    references=refs,
                    charts=snap_charts,
                    model_id="deterministic",
                    regenerated=retries,
                )
            det = build_deterministic_chat_answer(
                packet,
                question=clean_q,
                language=lang,
                reason="offline" if is_conn else "fallback",
            )
            refs = (
                [e.as_dict(lang) for e in ref_catalog.for_metrics(det.reference_topics)]
                if ref_catalog is not None
                else []
            )
            return AssistantResult(
                answer=det,
                tool_traces=tool_traces,
                references=refs,
                charts=collected_charts,
                model_id="deterministic",
                regenerated=retries,
            )

        repaired_any = repaired_any or structured.repaired
        decision: ChatDecision = structured.obj

        if decision.tool_call is not None and tool_rounds < max_tool_rounds:
            tool_rounds += 1
            tid = f"t{tool_rounds}"
            tool_out, summary_txt = _execute_tool(
                decision.tool_call,
                tool_id=tid,
                store=store,
                catalog=catalog,
                packet=packet,
                ref_catalog=ref_catalog,
                language=lang,
                collected_charts=collected_charts,
            )
            # Register tool output ID and numbers into the active Gate 2 ledger
            evidence_ids.add(tid)
            _register_numbers(tool_out, allowed)
            for k, v in tool_out.items():
                if v is not None and not isinstance(v, (dict, list)):
                    slot_map[f"{tid}.{k}"] = str(v)
            tool_traces.append(
                ToolTrace(
                    tool_id=tid,
                    name=decision.tool_call.name,
                    arguments=dict(decision.tool_call.arguments),
                    summary=summary_txt,
                )
            )
            messages.append({"role": "assistant", "content": structured.completion.text})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"TOOL RESULT ({tid}; these numbers are verified and you may cite {tid!r} "
                        "in evidence_ids):\n"
                        + json.dumps(tool_out, ensure_ascii=False, separators=(",", ":"))
                    ),
                }
            )
            continue

        if decision.answer is None:
            retries += 1
            if retries > max_retries:
                break
            messages.append({"role": "assistant", "content": structured.completion.text})
            messages.append(
                {
                    "role": "user",
                    "content": 'Provide your final grounded JSON with `"tool_call": null` and `"answer": {...}`.',
                }
            )
            continue

        draft = decision.answer
        if draft.language != lang:
            draft = draft.model_copy(update={"language": lang})
        candidate = finalize_chat_answer(draft, slot_map=slot_map, mode="llm")
        if contains_pii(candidate.answer):
            retries += 1
            if retries > max_retries:
                break
            messages.append({"role": "assistant", "content": structured.completion.text})
            messages.append(
                {
                    "role": "user",
                    "content": "Remove personal identifiers from your answer and return valid JSON.",
                }
            )
            continue

        validation = validate_chat_answer(
            candidate,
            allowed_numbers=allowed,
            structural_numbers=structural,
            known_evidence_ids=evidence_ids,
            correlation_ids=corr_ids,
            tentative_ids=tentative_ids,
        )
        if validation.ok:
            topics = list(candidate.reference_topics)
            for f in packet.findings:
                if f.id in candidate.evidence_ids and f.metric_id and f.metric_id not in topics:
                    topics.append(f.metric_id)
            refs = (
                [e.as_dict(lang) for e in ref_catalog.for_metrics(topics)]
                if ref_catalog is not None
                else []
            )
            if _wants_visual(clean_q) and not collected_charts:
                if _is_peak_vo2_question(clean_q):
                    _, _, snap_charts = _build_peak_month_snapshot(
                        tool_id="viz",
                        store=store,
                        catalog=catalog,
                        as_of=packet.window.to,
                        language=lang,
                    )
                    collected_charts.extend(snap_charts)
                else:
                    for topic in topics[:2]:
                        ch = _build_series_chart(
                            store,
                            catalog,
                            topic,
                            as_of=packet.window.to,
                            window_days=90,
                            language=lang,
                        )
                        if ch is not None:
                            collected_charts.append(ch)
            return AssistantResult(
                answer=candidate,
                tool_traces=tool_traces,
                references=refs,
                charts=collected_charts,
                model_id=structured.completion.model_id,
                repaired=repaired_any,
                regenerated=retries,
            )

        retries += 1
        if retries > max_retries:
            break
        issues = [*validation.unsourced_numbers, *validation.policy_violations]
        messages.append({"role": "assistant", "content": structured.completion.text})
        messages.append(
            {
                "role": "user",
                "content": (
                    "Compliance check failed ("
                    + ", ".join(issues[:8])
                    + "). Remove unsourced numbers, remove causal/prescriptive/clinical wording, "
                    + "and cite valid evidence_ids with observational phrasing."
                ),
            }
        )

    # Safe compliance fallback
    det = build_deterministic_chat_answer(
        packet, question=clean_q, language=lang, reason="compliance_fallback"
    )
    refs = (
        [e.as_dict(lang) for e in ref_catalog.for_metrics(det.reference_topics)]
        if ref_catalog is not None
        else []
    )
    return AssistantResult(
        answer=det,
        tool_traces=tool_traces,
        references=refs,
        charts=collected_charts,
        model_id="deterministic",
        repaired=repaired_any,
        regenerated=retries,
    )


__all__ = ["AssistantResult", "ToolTrace", "run_assistant_chat"]
