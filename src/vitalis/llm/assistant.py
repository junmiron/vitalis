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
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from vitalis.analytics import EvidencePacket, compare_periods, narrative_input
from vitalis.canonical import Catalog, DuckDBStore
from vitalis.references import ReferenceCatalog

from .client import GatewayError, LLMGateway
from .fallback import build_deterministic_chat_answer
from .policy import classify_prohibited_intent, refusal_message
from .prompts import build_assistant_messages
from .scrubber import contains_pii, scrub
from .structured import (
    MEDICAL_DISCLAIMERS,
    RELIABILITY_WARNINGS,
    ChatDecision,
    DataQueryAnswer,
    ToolCallSpec,
    build_slot_map,
    finalize_chat_answer,
    validate_chat_answer,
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
    model_id: str = "deterministic"
    repaired: bool = False
    regenerated: int = 0


def _register_numbers(obj: Any, allowed: set[float]) -> None:
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        val = float(obj)
        if math.isfinite(val):
            allowed.add(val)
            allowed.add(round(val, 1))
            allowed.add(float(round(val)))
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


def _execute_tool(
    tool: ToolCallSpec,
    *,
    tool_id: str,
    store: DuckDBStore,
    catalog: Catalog,
    packet: EvidencePacket,
    ref_catalog: ReferenceCatalog | None,
    language: str,
) -> tuple[dict[str, Any], str]:
    args = tool.arguments or {}
    as_of = packet.window.to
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
    max_tool_rounds: int = 3,
    max_retries: int = 2,
) -> AssistantResult:
    """Execute one conversational turn with Gate 1 refusal, tool loop, Gate 2 firewall & fallback."""
    lang = "es" if language == "es" else "en"
    clean_q = scrub(question).text

    # Gate 1: Run non-medical refusal BEFORE checking whether any data is present.
    refusal = classify_prohibited_intent(clean_q)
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
        )
        return AssistantResult(answer=ans, model_id="policy-gate")

    if packet is None or not packet.findings:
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

    if gateway is None:
        det = build_deterministic_chat_answer(
            packet, question=clean_q, language=lang, reason="offline"
        )
        refs = (
            [e.as_dict(lang) for e in ref_catalog.for_metrics(det.reference_topics)]
            if ref_catalog is not None
            else []
        )
        return AssistantResult(answer=det, references=refs, model_id="deterministic")

    evidence_rows = _build_evidence_rows(packet)
    messages = build_assistant_messages(
        question=clean_q,
        history=history,
        packet_payload=payload,
        evidence_rows=evidence_rows,
        language=lang,
    )

    tool_traces: list[ToolTrace] = []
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
            return AssistantResult(
                answer=candidate,
                tool_traces=tool_traces,
                references=refs,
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
        model_id="deterministic",
        repaired=repaired_any,
        regenerated=retries,
    )


__all__ = ["AssistantResult", "ToolTrace", "run_assistant_chat"]
