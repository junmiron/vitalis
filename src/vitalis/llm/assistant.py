"""Conversational Data Assistant facade routing through PHA Standard and Research Preview."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from vitalis.analytics import EvidencePacket, narrative_input
from vitalis.canonical import Catalog, DuckDBStore
from vitalis.references import ReferenceCatalog

from .client import LLMGateway
from .ledger import AssistantResult, ToolTrace
from .pha_research import run_research_pha
from .pha_standard import StageCallback, run_standard_pha
from .policy import all_canonical_refusal_messages, classify_prohibited_intent, refusal_message
from .research_loop import _run_research_preview_loop
from .scrubber import scrub
from .structured import (
    MEDICAL_DISCLAIMERS,
    RELIABILITY_WARNINGS,
    RESEARCH_PREVIEW_NOTICES,
    DataQueryAnswer,
    build_slot_map,
)
from .tools import _build_evidence_rows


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
    on_stage: StageCallback = None,
) -> AssistantResult:
    """Execute one conversational turn with Gate 1 refusal, PHA pipeline, Gate 2 firewall & fallback."""
    lang = "es" if language == "es" else "en"
    clean_q = scrub(question).text

    # Gate 1: classify the question AND every non-canonical-refusal history turn.
    canonical_refusals = all_canonical_refusal_messages()
    history_lines: list[str] = []
    for turn in history:
        cleaned_turn = scrub(str(turn.get("content") or "")).text.strip()
        if cleaned_turn and cleaned_turn not in canonical_refusals:
            history_lines.append(cleaned_turn)
    history_user_text = "\n".join(history_lines)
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
        return await run_research_pha(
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
            on_stage=on_stage,
        )

    return await run_standard_pha(
        clean_q=clean_q,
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
        on_stage=on_stage,
    )


__all__ = [
    "AssistantResult",
    "ToolTrace",
    "_build_evidence_rows",
    "_run_research_preview_loop",
    "run_assistant_chat",
]
