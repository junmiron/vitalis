"""Standard Personal Health Agent (PHA) deterministic-first conversational pipeline.

Stages (`PhaStageName` / `PhaStageTrace`):
1. `orchestrator`: deterministic query classifier + `list[AnalyticsPlan]` router (0 LLM calls).
2. `data_science`: executes read-only DuckDB/statistical tools, registers grounded numbers,
   and prepares charts.
3. `domain_expert`: grounded `ReferenceCatalog.search()` + metric educational lookup (`refN`).
4. `reflection`: Gate 2 numeric + compliance verification and bounded synthesis/repair (`<= 2` LLM calls).
"""

from __future__ import annotations

import inspect
import json
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal

from vitalis.analytics import EvidencePacket
from vitalis.canonical import Catalog, DuckDBStore
from vitalis.references import ReferenceCatalog

from .client import GatewayError, LLMGateway
from .fallback import build_deterministic_chat_answer
from .ledger import AssistantResult, ToolTrace, _register_numbers
from .prompts import build_assistant_messages
from .scrubber import contains_pii
from .structured import (
    MEDICAL_DISCLAIMERS,
    RELIABILITY_WARNINGS,
    AnalyticsPlan,
    ChatDecision,
    DataQueryAnswer,
    PhaStageName,
    PhaStageTrace,
    ToolCallSpec,
    finalize_chat_answer,
    validate_chat_answer,
)
from .tools import (
    _build_evidence_rows,
    _build_peak_month_snapshot,
    _build_series_chart,
    _execute_tool,
    _format_peak_month_answer,
    _is_peak_vo2_question,
    _wants_visual,
    execute_analytics_plan,
)

StageCallback = Callable[[dict[str, Any]], Any] | None

_METRIC_ALIASES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("steps.total", ("step", "paso")),
    ("hr.resting", ("resting heart", "heart rate", "frecuencia cardiaca", "pulso")),
    ("hrv.rmssd", ("hrv", "variabilidad")),
    ("vo2max.est", ("vo2",)),
    ("weight.kg", ("weight", "peso")),
    ("body.fat.pct", ("body fat", "grasa corporal", "grasa")),
    ("body.muscle.kg", ("muscle", "músculo", "musculo")),
    ("sleep.duration.min", ("sleep", "sueño", "sueno")),
    ("lab.hdl", ("hdl",)),
    ("lab.ldl", ("ldl",)),
    ("lab.glucose.fasting", ("glucose", "glucosa")),
    ("lab.hba1c", ("hba1c", "a1c")),
    ("lab.cholesterol.total", ("cholesterol", "colesterol")),
)

_OPENAI_STANDARD_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_metric_series",
            "description": "Retrieve recorded daily summary stats and time series for a canonical metric.",
            "parameters": {
                "type": "object",
                "properties": {
                    "metric_id": {"type": "string"},
                    "window_days": {"type": "integer", "minimum": 7, "maximum": 365},
                },
                "required": ["metric_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_trends",
            "description": "Retrieve Hamed-Rao Mann-Kendall trend verdicts and slopes.",
            "parameters": {
                "type": "object",
                "properties": {"metric_id": {"type": "string"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compare_periods",
            "description": "Compare two adjacent windows with Hodges-Lehmann shift and Cliff's delta.",
            "parameters": {
                "type": "object",
                "properties": {
                    "metric_id": {"type": "string"},
                    "days": {"type": "integer", "minimum": 7, "maximum": 180},
                },
                "required": ["metric_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_correlations",
            "description": "Retrieve observational cross-lag correlation associations.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_labs",
            "description": "List confirmed laboratory observations.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_educational_references",
            "description": "Retrieve or search curated open-access health and statistics educational references.",
            "parameters": {
                "type": "object",
                "properties": {"topic_id": {"type": "string"}, "query": {"type": "string"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_peak_month_snapshot",
            "description": "Inspect peak VO2 max month, same-month body composition, and closest HDL lab.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_data_artifacts",
            "description": "Inspect missing-day gaps, multi-source transitions, and weekday/weekend skew.",
            "parameters": {
                "type": "object",
                "properties": {"metric_ids": {"type": "array", "items": {"type": "string"}}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "execute_analytics_plan",
            "description": "Run a structured deterministic query plan (series_summary, period_compare, weekday_split, labs_history, search_references).",
            "parameters": {
                "type": "object",
                "properties": {
                    "op": {
                        "type": "string",
                        "enum": [
                            "series_summary",
                            "period_compare",
                            "peak_month",
                            "correlations",
                            "labs_history",
                            "weekday_split",
                            "artifact_telemetry",
                            "search_references",
                        ],
                    },
                    "metric_ids": {"type": "array", "items": {"type": "string"}},
                    "window_days": {"type": "integer"},
                    "period_days": {"type": "integer"},
                    "query": {"type": "string"},
                },
                "required": ["op"],
            },
        },
    },
]


async def _emit_stage(
    on_stage: StageCallback,
    traces: list[PhaStageTrace],
    *,
    stage: PhaStageName,
    status: Literal["running", "done"],
    mode: Literal["deterministic", "llm"],
    summary: str,
    duration_ms: int = 0,
) -> None:
    if status == "done":
        traces.append(
            PhaStageTrace(
                stage=stage,
                mode=mode,
                summary=summary,
                duration_ms=duration_ms,
            )
        )
    if on_stage is not None:
        ev = {
            "stage": stage,
            "status": status,
            "mode": mode,
            "summary": summary,
            "duration_ms": duration_ms,
        }
        res = on_stage(ev)
        if inspect.isawaitable(res):
            await res


def _match_metrics(question: str, catalog: Catalog) -> list[str]:
    q_low = (question or "").lower()
    matched: list[str] = []
    for mid in catalog.metrics:
        if mid.lower() in q_low and mid not in matched:
            matched.append(mid)
    for mid, keywords in _METRIC_ALIASES:
        if mid in catalog and mid not in matched and any(kw in q_low for kw in keywords):
            matched.append(mid)
    return matched[:6]


def build_standard_analytics_plans(question: str, catalog: Catalog) -> list[AnalyticsPlan]:
    """Build deterministic `AnalyticsPlan`s from question intent & catalog EN/ES labels."""
    q_low = (question or "").lower()
    matched = _match_metrics(question, catalog)
    plans: list[AnalyticsPlan] = []

    if _is_peak_vo2_question(question):
        plans.append(AnalyticsPlan(op="peak_month", metric_ids=["vo2max.est"]))

    if any(tok in q_low for tok in ("correl", "associat", "asociaci", "relaci", "pair")):
        plans.append(AnalyticsPlan(op="correlations", metric_ids=matched))

    if any(
        tok in q_low
        for tok in (
            "lab",
            "analit",
            "analít",
            "hdl",
            "ldl",
            "glucose",
            "glucosa",
            "hba1c",
            "colesterol",
            "cholesterol",
        )
    ):
        plans.append(
            AnalyticsPlan(
                op="labs_history", metric_ids=[m for m in matched if m.startswith("lab.")]
            )
        )

    if (
        any(
            tok in q_low
            for tok in ("compar", "before", "after", "shift", "antes", "después", "despues")
        )
        and matched
    ):
        plans.append(AnalyticsPlan(op="period_compare", metric_ids=matched[:1], period_days=30))

    if any(tok in q_low for tok in ("weekday", "weekend", "semana", "fin de semana")):
        plans.append(AnalyticsPlan(op="weekday_split", metric_ids=matched))

    if any(tok in q_low for tok in ("gap", "coverage", "huec", "cobertur", "quality", "calidad")):
        plans.append(AnalyticsPlan(op="artifact_telemetry", metric_ids=matched))

    non_lab = [m for m in matched if not m.startswith("lab.")]
    if non_lab:
        plans.append(AnalyticsPlan(op="series_summary", metric_ids=non_lab, window_days=90))

    if not plans or any(
        tok in q_low for tok in ("how", "explain", "explica", "hamed", "cliff", "mann", "what does")
    ):
        plans.append(AnalyticsPlan(op="search_references", query=question[:160]))

    return plans[:5]


def _merge_references(
    ref_catalog: ReferenceCatalog | None,
    *,
    topics: Sequence[str],
    question: str,
    language: str,
) -> list[dict[str, object]]:
    if ref_catalog is None:
        return []
    seen: set[str] = set()
    out: list[dict[str, object]] = []
    for entry in ref_catalog.for_metrics(list(topics)):
        if entry.topic_id not in seen:
            seen.add(entry.topic_id)
            out.append(entry.as_dict(language))
    for entry in ref_catalog.search(question, language=language, limit=3):
        if entry.topic_id not in seen:
            seen.add(entry.topic_id)
            out.append(entry.as_dict(language))
    return out


def _peak_vo2_fallback(
    *,
    clean_q: str,
    lang: str,
    store: DuckDBStore,
    catalog: Catalog,
    packet: EvidencePacket,
    ref_catalog: ReferenceCatalog | None,
    stage_traces: list[PhaStageTrace],
    regenerated: int = 0,
    repaired: bool = False,
) -> AssistantResult:
    snap, snap_summary, snap_charts = _build_peak_month_snapshot(
        tool_id="t1",
        store=store,
        catalog=catalog,
        as_of=packet.window.to,
        language=lang,
    )
    topics = ["vo2max.est", "weight.kg", "body.fat.pct", "lab.hdl"]
    refs = _merge_references(ref_catalog, topics=topics, question=clean_q, language=lang)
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
        stage_traces=stage_traces,
        references=refs,
        charts=snap_charts,
        model_id="deterministic",
        repaired=repaired,
        regenerated=regenerated,
    )


async def _invoke_standard_step(
    gateway: LLMGateway,
    messages: list[dict[str, Any]],
) -> tuple[ChatDecision | None, list[dict[str, Any]], str, str, bool]:
    """Call local LLM using native tools when supported, else structured `ChatDecision`."""
    use_native_tools = bool(gateway.router.get("chat").supports_native_tools)
    if not use_native_tools:
        structured = await gateway.complete_structured(
            role="chat", messages=messages, schema_model=ChatDecision
        )
        return (
            structured.obj,
            [],
            structured.completion.text,
            structured.completion.model_id,
            structured.repaired,
        )

    completion = await gateway.complete_with_tools(
        role="chat", messages=messages, tools=_OPENAI_STANDARD_TOOLS
    )
    if completion.tool_calls:
        return None, completion.tool_calls, completion.text, completion.model_id, False

    try:
        decision = ChatDecision.model_validate_json(completion.text)
        return decision, [], completion.text, completion.model_id, False
    except Exception:
        structured = await gateway.complete_structured(
            role="chat", messages=messages, schema_model=ChatDecision
        )
        return (
            structured.obj,
            [],
            structured.completion.text,
            structured.completion.model_id,
            True,
        )


def _tool_spec_from_native_call(call: dict[str, Any]) -> ToolCallSpec | None:
    fn = call.get("function") or {}
    name = str(fn.get("name") or "")
    raw_args = fn.get("arguments")
    args: dict[str, Any] = {}
    if isinstance(raw_args, dict):
        args = dict(raw_args)
    elif isinstance(raw_args, str) and raw_args.strip():
        try:
            parsed = json.loads(raw_args)
            if isinstance(parsed, dict):
                args = parsed
        except json.JSONDecodeError:
            args = {}
    try:
        return ToolCallSpec(name=name, arguments=args)  # type: ignore[arg-type]
    except Exception:
        return None


def _run_tool_and_register(
    spec: ToolCallSpec,
    *,
    tid: str,
    store: DuckDBStore,
    catalog: Catalog,
    packet: EvidencePacket,
    ref_catalog: ReferenceCatalog | None,
    lang: str,
    allowed: set[float],
    evidence_ids: set[str],
    slot_map: dict[str, str],
    tool_traces: list[ToolTrace],
    collected_charts: list[dict[str, Any]],
) -> dict[str, Any]:
    tool_out, summary_txt = _execute_tool(
        spec,
        tool_id=tid,
        store=store,
        catalog=catalog,
        packet=packet,
        ref_catalog=ref_catalog,
        language=lang,
        collected_charts=collected_charts,
    )
    is_ref_only = tool_out.get("citation_scope") == "reference_only_not_data_evidence"
    if not is_ref_only:
        evidence_ids.add(tid)
        _register_numbers(tool_out, allowed)
        for k, v in tool_out.items():
            if v is not None and not isinstance(v, (dict, list)):
                slot_map[f"{tid}.{k}"] = str(v)
    tool_traces.append(
        ToolTrace(
            tool_id=tid,
            name=spec.name,
            arguments=dict(spec.arguments),
            summary=summary_txt,
        )
    )
    return tool_out


async def run_standard_pha(
    *,
    clean_q: str,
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
    on_stage: StageCallback = None,
) -> AssistantResult:
    """Execute deterministic-first Standard PHA pipeline (<= 2 LLM calls when gateway active)."""
    stage_traces: list[PhaStageTrace] = []
    t0 = time.perf_counter()
    await _emit_stage(
        on_stage,
        stage_traces,
        stage="orchestrator",
        status="running",
        mode="deterministic",
        summary="Planning deterministic queries and intent routing",
    )
    plans = build_standard_analytics_plans(clean_q, catalog)
    await _emit_stage(
        on_stage,
        stage_traces,
        stage="orchestrator",
        status="done",
        mode="deterministic",
        summary=f"Routed {len(plans)} deterministic AnalyticsPlan(s)",
        duration_ms=int((time.perf_counter() - t0) * 1000),
    )

    tool_traces: list[ToolTrace] = []
    collected_charts: list[dict[str, Any]] = []

    if gateway is None:
        t_ds = time.perf_counter()
        if _is_peak_vo2_question(clean_q):
            await _emit_stage(
                on_stage,
                stage_traces,
                stage="data_science",
                status="done",
                mode="deterministic",
                summary="Computed peak VO2 max monthly snapshot offline",
                duration_ms=int((time.perf_counter() - t_ds) * 1000),
            )
            await _emit_stage(
                on_stage,
                stage_traces,
                stage="domain_expert",
                status="done",
                mode="deterministic",
                summary="Attached curated educational references",
            )
            return _peak_vo2_fallback(
                clean_q=clean_q,
                lang=lang,
                store=store,
                catalog=catalog,
                packet=packet,
                ref_catalog=ref_catalog,
                stage_traces=stage_traces,
            )

        for plan in plans:
            if plan.op == "search_references":
                continue
            tid = f"t{len(tool_traces) + 1}"
            out, summary_txt = execute_analytics_plan(
                plan,
                tool_id=tid,
                store=store,
                catalog=catalog,
                packet=packet,
                ref_catalog=ref_catalog,
                language=lang,
                collected_charts=collected_charts if _wants_visual(clean_q) else None,
            )
            evidence_ids.add(tid)
            _register_numbers(out, allowed)
            tool_traces.append(
                ToolTrace(
                    tool_id=tid,
                    name="execute_analytics_plan",
                    arguments=plan.model_dump(mode="json"),
                    summary=summary_txt,
                )
            )
        await _emit_stage(
            on_stage,
            stage_traces,
            stage="data_science",
            status="done",
            mode="deterministic",
            summary=f"Executed {len(tool_traces)} deterministic AnalyticsPlan(s)",
            duration_ms=int((time.perf_counter() - t_ds) * 1000),
        )
        det = build_deterministic_chat_answer(
            packet, question=clean_q, language=lang, reason="offline"
        )
        if _wants_visual(clean_q) and not collected_charts:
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
                    collected_charts.append(ch)
        refs = _merge_references(
            ref_catalog, topics=det.reference_topics, question=clean_q, language=lang
        )
        await _emit_stage(
            on_stage,
            stage_traces,
            stage="domain_expert",
            status="done",
            mode="deterministic",
            summary=f"Matched {len(refs)} educational reference topic(s)",
        )
        return AssistantResult(
            answer=det,
            tool_traces=tool_traces,
            stage_traces=stage_traces,
            references=refs,
            charts=collected_charts,
            model_id="deterministic",
        )

    t_dom = time.perf_counter()
    matched_refs = (
        [e.as_dict(lang) for e in ref_catalog.search(clean_q, language=lang, limit=3)]
        if ref_catalog is not None
        else []
    )
    await _emit_stage(
        on_stage,
        stage_traces,
        stage="domain_expert",
        status="done",
        mode="deterministic",
        summary=f"Pre-matched {len(matched_refs)} educational reference(s)",
        duration_ms=int((time.perf_counter() - t_dom) * 1000),
    )

    evidence_rows = _build_evidence_rows(packet)
    messages: list[dict[str, Any]] = list(
        build_assistant_messages(
            question=clean_q,
            history=history,
            packet_payload=payload,
            evidence_rows=evidence_rows,
            matched_references=matched_refs,
            language=lang,
        )
    )

    llm_calls = 0
    max_llm_calls = 2
    tool_rounds = 0
    retries = 0
    repaired_any = False
    seen_tool_calls: set[str] = set()
    max_allowed_tool_rounds = min(max_tool_rounds, 1)

    t_ds = time.perf_counter()
    await _emit_stage(
        on_stage,
        stage_traces,
        stage="data_science",
        status="running",
        mode="llm",
        summary="Querying local model and grounding tool results",
    )

    while llm_calls < max_llm_calls:
        llm_calls += 1
        try:
            decision, native_calls, raw_text, model_id, step_repaired = await _invoke_standard_step(
                gateway, messages
            )
        except GatewayError as exc:
            err_msg = str(exc).lower()
            is_conn = any(
                tok in err_msg for tok in ("connect", "refused", "timeout", "query local models")
            )
            await _emit_stage(
                on_stage,
                stage_traces,
                stage="data_science",
                status="done",
                mode="deterministic",
                summary="Local model unavailable; switched to deterministic engine",
                duration_ms=int((time.perf_counter() - t_ds) * 1000),
            )
            if _is_peak_vo2_question(clean_q):
                return _peak_vo2_fallback(
                    clean_q=clean_q,
                    lang=lang,
                    store=store,
                    catalog=catalog,
                    packet=packet,
                    ref_catalog=ref_catalog,
                    stage_traces=stage_traces,
                    repaired=repaired_any,
                    regenerated=retries,
                )
            det = build_deterministic_chat_answer(
                packet,
                question=clean_q,
                language=lang,
                reason="offline" if is_conn else "fallback",
            )
            refs = _merge_references(
                ref_catalog, topics=det.reference_topics, question=clean_q, language=lang
            )
            return AssistantResult(
                answer=det,
                tool_traces=tool_traces,
                stage_traces=stage_traces,
                references=refs,
                charts=collected_charts,
                model_id="deterministic",
                repaired=repaired_any,
                regenerated=retries,
            )

        repaired_any = repaired_any or step_repaired

        if native_calls and tool_rounds < max_allowed_tool_rounds:
            tool_rounds += 1
            messages.append(
                {"role": "assistant", "content": raw_text or "", "tool_calls": native_calls}
            )
            for nc in native_calls[:3]:
                spec = _tool_spec_from_native_call(nc)
                if spec is None:
                    continue
                dedup_key = f"{spec.name}:{json.dumps(spec.arguments, sort_keys=True)}"
                if dedup_key in seen_tool_calls:
                    continue
                seen_tool_calls.add(dedup_key)
                tid = f"t{len(tool_traces) + 1}"
                tool_out = _run_tool_and_register(
                    spec,
                    tid=tid,
                    store=store,
                    catalog=catalog,
                    packet=packet,
                    ref_catalog=ref_catalog,
                    lang=lang,
                    allowed=allowed,
                    evidence_ids=evidence_ids,
                    slot_map=slot_map,
                    tool_traces=tool_traces,
                    collected_charts=collected_charts,
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": str(nc.get("id") or tid),
                        "name": spec.name,
                        "content": (
                            f"TOOL RESULT ({tid}; cite {tid!r} in evidence_ids): "
                            + json.dumps(tool_out, ensure_ascii=False, separators=(",", ":"))
                        ),
                    }
                )
            continue

        if decision is None:
            break

        if decision.tool_call is not None and tool_rounds < max_allowed_tool_rounds:
            tool_rounds += 1
            dedup_key = f"{decision.tool_call.name}:{json.dumps(decision.tool_call.arguments, sort_keys=True)}"
            if dedup_key not in seen_tool_calls:
                seen_tool_calls.add(dedup_key)
                tid = f"t{len(tool_traces) + 1}"
                tool_out = _run_tool_and_register(
                    decision.tool_call,
                    tid=tid,
                    store=store,
                    catalog=catalog,
                    packet=packet,
                    ref_catalog=ref_catalog,
                    lang=lang,
                    allowed=allowed,
                    evidence_ids=evidence_ids,
                    slot_map=slot_map,
                    tool_traces=tool_traces,
                    collected_charts=collected_charts,
                )
                messages.append({"role": "assistant", "content": raw_text})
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
            if retries > max_retries or llm_calls >= max_llm_calls:
                break
            messages.append({"role": "assistant", "content": raw_text})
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
            if retries > max_retries or llm_calls >= max_llm_calls:
                break
            messages.append({"role": "assistant", "content": raw_text})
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
            await _emit_stage(
                on_stage,
                stage_traces,
                stage="data_science",
                status="done",
                mode="llm",
                summary=f"Completed {len(tool_traces)} tool execution(s) and synthesis",
                duration_ms=int((time.perf_counter() - t_ds) * 1000),
            )
            await _emit_stage(
                on_stage,
                stage_traces,
                stage="reflection",
                status="done",
                mode="deterministic",
                summary=f"Verified {validation.checked_numbers} grounded number(s)",
            )
            topics = list(candidate.reference_topics)
            for f in packet.findings:
                if f.id in candidate.evidence_ids and f.metric_id and f.metric_id not in topics:
                    topics.append(f.metric_id)
            refs = _merge_references(ref_catalog, topics=topics, question=clean_q, language=lang)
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
                stage_traces=stage_traces,
                references=refs,
                charts=collected_charts,
                model_id=model_id,
                repaired=repaired_any,
                regenerated=retries,
            )

        retries += 1
        if retries > max_retries or llm_calls >= max_llm_calls:
            break
        issues = [*validation.unsourced_numbers, *validation.policy_violations]
        messages.append({"role": "assistant", "content": raw_text})
        messages.append(
            {
                "role": "user",
                "content": (
                    "Compliance check failed ("
                    + ", ".join(issues[:8])
                    + "). Remove unsourced numbers, remove causal/prescriptive/clinical wording, "
                    "and cite valid evidence_ids with observational phrasing."
                ),
            }
        )

    await _emit_stage(
        on_stage,
        stage_traces,
        stage="reflection",
        status="done",
        mode="deterministic",
        summary="Fell back to deterministic compliance-verified answer",
    )
    det = build_deterministic_chat_answer(
        packet, question=clean_q, language=lang, reason="compliance_fallback"
    )
    refs = _merge_references(
        ref_catalog, topics=det.reference_topics, question=clean_q, language=lang
    )
    return AssistantResult(
        answer=det,
        tool_traces=tool_traces,
        stage_traces=stage_traces,
        references=refs,
        charts=collected_charts,
        model_id="deterministic",
        repaired=repaired_any,
        regenerated=retries,
    )


__all__ = ["StageCallback", "build_standard_analytics_plans", "run_standard_pha"]
