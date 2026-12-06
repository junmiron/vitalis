"""Five-stage Personal Health Agent (PHA) Research Preview pipeline.

Stages (`PhaStageName`):
1. `orchestrator` (`deterministic`): classifies exploratory journey & builds `AnalyticsPlan`s.
2. `data_science` (`deterministic`): runs `inspect_data_artifacts` (`a1`) + pre-flight analytics.
3. `domain_expert` (`deterministic`): queries `ReferenceCatalog.search()` (`ref1..refN`).
4. `reflective_companion` (`llm`): bounded exploratory synthesis (`<= 1` tool hop + draft, temp `<= 0.4`).
5. `reflection` (`deterministic` + `<= 1` surgical repair LLM call, total LLM calls `<= 4`).
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping, Sequence
from typing import Any

from vitalis.analytics import EvidencePacket
from vitalis.canonical import Catalog, DuckDBStore
from vitalis.references import ReferenceCatalog

from .client import GatewayError, LLMGateway
from .ledger import AssistantResult, ToolTrace, _register_numbers
from .pha_standard import StageCallback, _emit_stage, build_standard_analytics_plans
from .prompts import build_research_preview_messages
from .scrubber import contains_pii
from .structured import (
    MEDICAL_DISCLAIMERS,
    RELIABILITY_WARNINGS,
    RESEARCH_PREVIEW_NOTICES,
    ComplianceAuditSummary,
    DataQueryAnswer,
    LiteratureCard,
    PhaStageTrace,
    ResearchChatDecision,
    ResearchPreviewAnswer,
    validate_research_preview,
)
from .tools import _build_artifact_telemetry, _build_evidence_rows, _execute_tool


def _classify_exploratory_journey(question: str) -> str:
    q = (question or "").lower()
    if any(tok in q for tok in ("how", "method", "hamed", "cliff", "mann", "lag", "partial")):
        return "methodological_inquiry"
    if any(
        tok in q for tok in ("lab", "hdl", "ldl", "glucose", "hba1c", "cholesterol", "biomarker")
    ):
        return "biomarker_context"
    if any(tok in q for tok in ("trend", "shift", "month", "year", "longitudinal", "over time")):
        return "longitudinal_pattern"
    return "data_exploration"


async def run_research_pha(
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
    on_stage: StageCallback = None,
) -> AssistantResult:
    """Execute 5-stage Research Preview PHA pipeline with strict experimental gates."""
    stage_traces: list[PhaStageTrace] = []
    if gateway is None:
        msg = (
            "La Vista Previa Experimental de Investigación IA requiere un servidor LLM local activo "
            "en loopback (por ejemplo, LiteRT-LM, LM Studio u Ollama). Los análisis estadísticos estándar siguen disponibles sin conexión."
            if lang == "es"
            else "Experimental AI Research Preview requires a running local loopback LLM server "
            "(e.g., LiteRT-LM, LM Studio, or Ollama). Standard deterministic analytics remain available offline."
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

    # Stage 1: Orchestrator
    t_orch = time.perf_counter()
    await _emit_stage(
        on_stage,
        stage_traces,
        stage="orchestrator",
        status="running",
        mode="deterministic",
        summary="Classifying exploratory journey & building query plans",
    )
    journey = _classify_exploratory_journey(question)
    plans = build_standard_analytics_plans(question, catalog)
    await _emit_stage(
        on_stage,
        stage_traces,
        stage="orchestrator",
        status="done",
        mode="deterministic",
        summary=f"Journey '{journey}' with {len(plans)} AnalyticsPlan(s)",
        duration_ms=int((time.perf_counter() - t_orch) * 1000),
    )

    # Stage 2: Data Science (deterministic telemetry a1 + registered evidence)
    t_ds = time.perf_counter()
    await _emit_stage(
        on_stage,
        stage_traces,
        stage="data_science",
        status="running",
        mode="deterministic",
        summary="Inspecting sampling artifacts & grounding statistics",
    )
    artifact_telemetry, artifact_summary = _build_artifact_telemetry(
        tool_id="a1", store=store, catalog=catalog, packet=packet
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
    await _emit_stage(
        on_stage,
        stage_traces,
        stage="data_science",
        status="done",
        mode="deterministic",
        summary=artifact_summary,
        duration_ms=int((time.perf_counter() - t_ds) * 1000),
    )

    # Stage 3: Domain Expert (deterministic allowlisted reference retrieval -> ref1..refN)
    t_dom = time.perf_counter()
    await _emit_stage(
        on_stage,
        stage_traces,
        stage="domain_expert",
        status="running",
        mode="deterministic",
        summary="Searching allowlisted open-access educational references",
    )
    available_topics = sorted(ref_catalog.entries.keys()) if ref_catalog is not None else []
    matched_refs = (
        [
            {"ref_id": f"ref{i}", **e.as_dict(lang)}
            for i, e in enumerate(ref_catalog.search(question, language=lang, limit=3), start=1)
        ]
        if ref_catalog is not None
        else []
    )
    await _emit_stage(
        on_stage,
        stage_traces,
        stage="domain_expert",
        status="done",
        mode="deterministic",
        summary=f"Retrieved {len(matched_refs)} allowlisted reference topic(s)",
        duration_ms=int((time.perf_counter() - t_dom) * 1000),
    )

    collected_charts: list[dict[str, Any]] = []
    evidence_rows = _build_evidence_rows(packet)
    messages = build_research_preview_messages(
        question=question,
        history=history,
        packet_payload=payload,
        evidence_rows=evidence_rows,
        artifact_telemetry=artifact_telemetry,
        available_topics=available_topics,
        matched_references=matched_refs,
        language=lang,
    )

    chat_cfg_temp = gateway.router.get("chat").temperature
    capped_temp = min(float(chat_cfg_temp), 0.4)
    tool_rounds = 0
    retries = 0
    llm_calls = 0
    max_llm_calls = 4
    repaired_any = False
    max_allowed_tool_rounds = min(max_tool_rounds, 1)

    # Stage 4: Reflective Companion + Synthesis (<= 4 LLM calls hard cap)
    t_rc = time.perf_counter()
    await _emit_stage(
        on_stage,
        stage_traces,
        stage="reflective_companion",
        status="running",
        mode="llm",
        summary="Drafting hypotheses, literature bridges, and visit-prep questions",
    )

    while llm_calls < max_llm_calls:
        llm_calls += 1
        try:
            structured = await gateway.complete_structured(
                role="chat",
                messages=messages,
                schema_model=ResearchChatDecision,
                temperature=capped_temp,
            )
        except GatewayError:
            await _emit_stage(
                on_stage,
                stage_traces,
                stage="reflective_companion",
                status="done",
                mode="llm",
                summary="Local runtime unreachable during exploratory synthesis",
                duration_ms=int((time.perf_counter() - t_rc) * 1000),
            )
            await _emit_stage(
                on_stage,
                stage_traces,
                stage="reflection",
                status="done",
                mode="deterministic",
                summary="Skipped validation (runtime offline)",
            )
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
                stage_traces=stage_traces,
                charts=collected_charts,
                model_id="experimental-unavailable",
                regenerated=retries,
            )

        repaired_any = repaired_any or structured.repaired
        decision: ResearchChatDecision = structured.obj

        if decision.tool_call is not None and tool_rounds < max_allowed_tool_rounds:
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
            if tool_out.get("citation_scope") != "reference_only_not_data_evidence":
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
            if retries > min(max_retries, 1) or llm_calls >= max_llm_calls:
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

        # Stage 5: Gate 2 Reflection Critic
        t_ref = time.perf_counter()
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
                *hydrated.reflective_notes,
                *hydrated.data_quality_notes,
                *hydrated.questions_for_professional,
            ]
        )
        if contains_pii(all_text_joined):
            retries += 1
            if retries > min(max_retries, 1) or llm_calls >= max_llm_calls:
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
            await _emit_stage(
                on_stage,
                stage_traces,
                stage="reflective_companion",
                status="done",
                mode="llm",
                summary=f"Drafted {len(hydrated.hypotheses)} hypothesis card(s) and {len(hydrated.questions_for_professional)} question(s)",
                duration_ms=int((time.perf_counter() - t_rc) * 1000),
            )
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

            cited_all = sorted(
                {
                    *hydrated.observed_evidence_ids,
                    *(eid for h in hydrated.hypotheses for eid in h.supporting_evidence_ids),
                }
            )
            await _emit_stage(
                on_stage,
                stage_traces,
                stage="reflection",
                status="done",
                mode="deterministic",
                summary=f"Gate 2 verified {validation.checked_numbers} number(s) and {len(cited_all)} citation(s)",
                duration_ms=int((time.perf_counter() - t_ref) * 1000),
            )
            preview_ans = ResearchPreviewAnswer(
                observed_summary=hydrated.observed_summary,
                observed_evidence_ids=list(hydrated.observed_evidence_ids),
                hypotheses=list(hydrated.hypotheses),
                literature_cards=lit_cards,
                reflective_notes=list(hydrated.reflective_notes),
                data_quality_notes=list(hydrated.data_quality_notes),
                questions_for_professional=list(hydrated.questions_for_professional),
                stage_traces=list(stage_traces),
                preview_notice=RESEARCH_PREVIEW_NOTICES[lang],
                reliability_warning=RELIABILITY_WARNINGS[lang],
                medical_disclaimer=MEDICAL_DISCLAIMERS[lang],
                language=lang,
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
                stage_traces=stage_traces,
                references=ref_dicts,
                charts=collected_charts,
                research_preview=preview_ans,
                compliance_audit=audit,
                model_id=structured.completion.model_id,
                repaired=repaired_any,
                regenerated=retries,
            )

        retries += 1
        if retries > min(max_retries, 1) or llm_calls >= max_llm_calls:
            break
        issues = [*validation.unsourced_numbers, *validation.policy_violations]
        messages.append({"role": "assistant", "content": structured.completion.text})
        messages.append(
            {
                "role": "user",
                "content": (
                    "Experimental compliance check failed ("
                    + ", ".join(issues[:8])
                    + "). Keep hypotheses, reflective_notes, and data_quality_notes strictly qualitative "
                    "without unsourced numbers, remove veiled diagnoses/prescriptions/citations/causal wording, "
                    "and ensure every professional question ends with '?'."
                ),
            }
        )

    await _emit_stage(
        on_stage,
        stage_traces,
        stage="reflective_companion",
        status="done",
        mode="llm",
        summary="Draft failed safety & grounding verification",
        duration_ms=int((time.perf_counter() - t_rc) * 1000),
    )
    await _emit_stage(
        on_stage,
        stage_traces,
        stage="reflection",
        status="done",
        mode="deterministic",
        summary="Blocked speculative draft after Gate 2 reflection critic",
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
        stage_traces=stage_traces,
        charts=collected_charts,
        model_id="experimental-blocked",
        repaired=repaired_any,
        regenerated=retries,
    )


__all__ = ["run_research_pha"]
