"""Optional local-LLM exploratory summary & multi-turn ChatGPT-style assistant endpoints."""

from __future__ import annotations

import json
from dataclasses import asdict

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from vitalis.analytics import narrative_input, run_analysis
from vitalis.llm import (
    GatewayError,
    build_deterministic_summary,
    render_narrative_prompt,
    run_assistant_chat,
)

from ..schemas import AssistantChatRequest, AssistantChatResponse, SummarizeRequest
from .health import state_of

router = APIRouter(prefix="/assistant", tags=["assistant"])


@router.post("/summarize", response_model=dict[str, object])
async def summarize_data(request: Request, body: SummarizeRequest) -> dict[str, object]:
    state = state_of(request)
    res = run_analysis(
        state.store,
        state.catalog,
        subject_id=state.settings.subject_id,
        window_days=body.window_days,
        language=body.language,
    )
    bundle = narrative_input(res.packet)
    summary = None
    model_id = "deterministic"

    if state.gateway is not None and res.packet.findings:
        llm_ok, _ = await state.probe_llm()
        if llm_ok:
            try:
                outcome = await render_narrative_prompt(
                    state.gateway, bundle, language=body.language
                )
                summary = outcome.summary
                model_id = outcome.model_id
            except GatewayError:
                summary = None

    if summary is None:
        summary = build_deterministic_summary(res.packet, language=body.language)

    refs = [
        e.as_dict(body.language) for e in state.ref_catalog.for_metrics(summary.reference_topics)
    ]
    return {
        "summary": summary.model_dump(mode="json"),
        "references": refs,
        "model_id": model_id,
    }


async def _run_chat_turn(request: Request, body: AssistantChatRequest) -> AssistantChatResponse:
    state = state_of(request)
    counts = state.store.source_counts()
    labs = state.store.lab_series()
    packet = None
    if sum(counts.values()) > 0 or not labs.empty:
        analysis = run_analysis(
            state.store,
            state.catalog,
            subject_id=state.settings.subject_id,
            window_days=body.window_days,
            language=body.language,
        )
        packet = analysis.packet

    llm_ok, _ = await state.probe_llm()
    gateway = state.gateway if llm_ok else None

    result = await run_assistant_chat(
        question=body.question,
        history=[{"role": m.role, "content": m.content} for m in body.history],
        language=body.language,
        gateway=gateway,
        store=state.store,
        catalog=state.catalog,
        packet=packet,
        ref_catalog=state.ref_catalog,
    )
    return AssistantChatResponse(
        answer=result.answer.answer,
        epistemic_label=result.answer.epistemic_label,
        evidence_ids=result.answer.evidence_ids,
        reference_topics=result.answer.reference_topics,
        references=result.references,
        tool_traces=[asdict(t) for t in result.tool_traces],
        reliability_warning=result.answer.reliability_warning,
        medical_disclaimer=result.answer.medical_disclaimer,
        language=result.answer.language,
        mode=result.answer.mode,
        model_id=result.model_id,
    )


@router.post("/chat", response_model=AssistantChatResponse)
async def chat(request: Request, body: AssistantChatRequest) -> AssistantChatResponse:
    return await _run_chat_turn(request, body)


@router.post("/chat/stream")
async def chat_stream(request: Request, body: AssistantChatRequest) -> StreamingResponse:
    """Stream compliant, verified assistant chunks via standard SSE (`\\n\\n` framing)."""
    response = await _run_chat_turn(request, body)

    async def event_stream():
        text = response.answer
        for i in range(0, len(text), 24):
            chunk = text[i : i + 24]
            yield f"data: {json.dumps({'delta': chunk}, ensure_ascii=False)}\n\n"
        done_payload = {"done": True, "response": response.model_dump(mode="json")}
        yield f"data: {json.dumps(done_payload, ensure_ascii=False)}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")
