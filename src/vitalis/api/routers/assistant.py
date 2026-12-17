"""Optional local-LLM exploratory summary & multi-turn ChatGPT-style assistant endpoints."""

from __future__ import annotations

import asyncio
import contextlib
import json
from dataclasses import asdict

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from vitalis.analytics import narrative_input, run_analysis
from vitalis.llm import (
    GatewayError,
    LLMGateway,
    build_deterministic_summary,
    ensure_loopback_url,
    render_narrative_prompt,
    run_assistant_chat,
)
from vitalis.references import build_pair_educational_links

from ..schemas import (
    AssistantChart,
    AssistantChatRequest,
    AssistantChatResponse,
    ComplianceAuditOut,
    LLMConfigResponse,
    LLMConfigUpdateRequest,
    LLMTestRequest,
    LLMTestResponse,
    PhaStageTraceOut,
    ResearchPreviewConfigRequest,
    ResearchPreviewConfigResponse,
    ResearchPreviewPayload,
    SummarizeRequest,
)
from ..state import RESEARCH_PREVIEW_NOTICE_VERSION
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
                    state.gateway,
                    bundle,
                    language=body.language,
                    plain_language=body.plain_language,
                )
                summary = outcome.summary
                model_id = outcome.model_id
            except GatewayError:
                summary = None

    if summary is None:
        summary = build_deterministic_summary(
            res.packet,
            language=body.language,
            plain_language=body.plain_language,
            catalog=state.catalog,
        )

    lang = body.language
    finding_by_id = {f.id: f for f in res.packet.findings}
    cited_ids = {eid for sec in summary.sections for eid in sec.evidence_ids}

    def _label(mid: str | None) -> str:
        if not mid:
            return ""
        if mid in state.catalog:
            m = state.catalog.get(mid)
            return (m.label_es if lang == "es" else m.label_en) or mid
        return mid

    evidence_details: dict[str, dict[str, object]] = {}
    extra_topics: set[str] = set(summary.reference_topics)
    pair_refs: list[dict[str, object]] = []
    seen_pair_keys: set[str] = set()

    for eid in sorted(cited_ids):
        f = finding_by_id.get(eid)
        if f is None:
            continue
        if f.metric_id:
            extra_topics.add(f.metric_id)
        if f.type == "correlation" and f.a and f.b:
            extra_topics.add(f.a)
            extra_topics.add(f.b)
            pair_key = "+".join(sorted((f.a, f.b)))
            if pair_key not in seen_pair_keys:
                seen_pair_keys.add(pair_key)
                curated = state.ref_catalog.for_pair(f.a, f.b)
                if curated is not None:
                    pair_refs.append(curated.as_dict(lang))
                else:
                    pair_refs.append(
                        build_pair_educational_links(_label(f.a), _label(f.b), language=lang)
                    )
            evidence_details[eid] = {
                "id": eid,
                "type": f.type,
                "title": f"{_label(f.a)} ↔ {_label(f.b)}",
                "detail": (
                    f"rho={f.rho_partial:g}, lag={f.lag_days}d, q={f.q_value:g}"
                    if f.rho_partial is not None and f.q_value is not None
                    else f"lag={f.lag_days}d"
                ),
                "link": "/explorer?tab=correlations",
            }
        elif f.type == "trend" and f.metric_id:
            evidence_details[eid] = {
                "id": eid,
                "type": f.type,
                "title": _label(f.metric_id),
                "detail": (
                    f"{f.verdict} (slope {f.slope_per_30d:g}/30d)"
                    if f.slope_per_30d is not None
                    else str(f.verdict or "trend")
                ),
                "link": f"/explorer?tab=trends&metric={f.metric_id}",
            }
        elif f.type == "change_point" and f.metric_id:
            evidence_details[eid] = {
                "id": eid,
                "type": f.type,
                "title": _label(f.metric_id),
                "detail": f"{f.shape} on {f.cp_date} (delta {f.delta:g})",
                "link": f"/explorer?tab=trends&metric={f.metric_id}",
            }
        else:
            evidence_details[eid] = {
                "id": eid,
                "type": f.type,
                "title": _label(f.metric_id) or eid,
                "detail": f.type,
                "link": "/explorer",
            }

    metric_refs = [e.as_dict(lang) for e in state.ref_catalog.for_metrics(sorted(extra_topics))]
    refs = [*pair_refs, *metric_refs]
    return {
        "summary": summary.model_dump(mode="json"),
        "references": refs,
        "evidence_details": evidence_details,
        "model_id": model_id,
    }


async def _run_chat_turn(
    request: Request,
    body: AssistantChatRequest,
    *,
    on_stage=None,
) -> AssistantChatResponse:
    state = state_of(request)
    if body.research_preview and not state.research_preview_enabled:
        raise HTTPException(
            403,
            detail={
                "code": "research_preview_consent_required",
                "message": "Explicit consent is required to use Experimental AI Research Preview Mode.",
            },
        )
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
        research_preview=body.research_preview,
        on_stage=on_stage,
    )
    if body.research_preview:
        state.store.append_audit(
            "research_preview_turn",
            actor="user",
            entity=result.model_id,
            detail={
                "mode": result.answer.mode,
                "epistemic_label": result.answer.epistemic_label,
            },
        )
    preview_payload = (
        ResearchPreviewPayload.model_validate(result.research_preview.model_dump())
        if result.research_preview is not None
        else None
    )
    audit_out = (
        ComplianceAuditOut.model_validate(result.compliance_audit.model_dump())
        if result.compliance_audit is not None
        else None
    )
    stage_traces_out = [
        PhaStageTraceOut.model_validate(s.model_dump()) for s in result.stage_traces
    ]
    return AssistantChatResponse(
        answer=result.answer.answer,
        epistemic_label=result.answer.epistemic_label,
        evidence_ids=result.answer.evidence_ids,
        reference_topics=result.answer.reference_topics,
        references=result.references,
        tool_traces=[asdict(t) for t in result.tool_traces],
        stage_traces=stage_traces_out,
        charts=[AssistantChart.model_validate(c) for c in result.charts],
        reliability_warning=result.answer.reliability_warning,
        medical_disclaimer=result.answer.medical_disclaimer,
        language=result.answer.language,
        mode=result.answer.mode,
        model_id=result.model_id,
        research_preview=result.answer.research_preview,
        preview_notice=result.answer.preview_notice,
        research_preview_payload=preview_payload,
        compliance_audit=audit_out,
    )


@router.put("/research-preview", response_model=ResearchPreviewConfigResponse)
async def update_research_preview(
    request: Request, body: ResearchPreviewConfigRequest
) -> ResearchPreviewConfigResponse:
    state = state_of(request)
    try:
        state.set_research_preview(
            body.enabled,
            acknowledged=body.acknowledged,
            notice_version=body.notice_version,
        )
    except ValueError as exc:
        raise HTTPException(400, detail={"code": "consent_required", "message": str(exc)}) from exc
    return ResearchPreviewConfigResponse(
        enabled=state.research_preview_enabled,
        acknowledged_at=state.research_preview_acknowledged_at,
        notice_version=state.research_preview_notice_version or RESEARCH_PREVIEW_NOTICE_VERSION,
    )


@router.get("/llm-config", response_model=LLMConfigResponse)
async def get_llm_config(request: Request) -> LLMConfigResponse:
    state = state_of(request)
    chat_cfg = state.router.get("chat")
    reachable, models = await state.probe_llm()
    base_url = state.gateway.base_url if state.gateway is not None else state.router.base_url
    return LLMConfigResponse(
        base_url=base_url,
        model=chat_cfg.model,
        available_models=models,
        reachable=reachable,
        temperature=chat_cfg.temperature,
        top_p=0.9 if chat_cfg.top_p is None else chat_cfg.top_p,
        top_k=40 if chat_cfg.top_k is None else chat_cfg.top_k,
        max_tokens=chat_cfg.max_tokens,
        auto_fallback_to_first_loaded=state.router.auto_fallback_to_first_loaded,
    )


@router.put("/llm-config", response_model=LLMConfigResponse)
async def update_llm_config(request: Request, body: LLMConfigUpdateRequest) -> LLMConfigResponse:
    state = state_of(request)
    try:
        await state.update_llm_config(
            base_url=body.base_url,
            model=body.model,
            temperature=body.temperature,
            top_p=body.top_p,
            top_k=body.top_k,
            max_tokens=body.max_tokens,
            auto_fallback_to_first_loaded=body.auto_fallback_to_first_loaded,
        )
    except GatewayError as exc:
        raise HTTPException(
            400, detail={"code": "invalid_llm_config", "message": str(exc)}
        ) from exc

    chat_cfg = state.router.get("chat")
    reachable, models = await state.probe_llm()
    return LLMConfigResponse(
        base_url=state.gateway.base_url if state.gateway is not None else state.router.base_url,
        model=chat_cfg.model,
        available_models=models,
        reachable=reachable,
        temperature=chat_cfg.temperature,
        top_p=0.9 if chat_cfg.top_p is None else chat_cfg.top_p,
        top_k=40 if chat_cfg.top_k is None else chat_cfg.top_k,
        max_tokens=chat_cfg.max_tokens,
        auto_fallback_to_first_loaded=state.router.auto_fallback_to_first_loaded,
    )


@router.post("/llm-config/test", response_model=LLMTestResponse)
async def test_llm_config(request: Request, body: LLMTestRequest) -> LLMTestResponse:
    state = state_of(request)
    raw_url = (
        body.base_url.strip()
        if body.base_url and body.base_url.strip()
        else (state.gateway.base_url if state.gateway is not None else state.router.base_url)
    )
    try:
        clean_url = ensure_loopback_url(raw_url)
    except GatewayError as exc:
        return LLMTestResponse(reachable=False, base_url=raw_url, models=[], error=str(exc))

    probe_api_key = (
        state.settings.lms_api_key
        if clean_url.rstrip("/") == state.settings.lms_base_url.rstrip("/")
        else None
    )
    probe_gw = LLMGateway(
        base_url=clean_url,
        api_key=probe_api_key,
        router=state.router,
        timeout_s=5.0,
    )
    try:
        models = await probe_gw.inventory()
        return LLMTestResponse(reachable=True, base_url=clean_url, models=models)
    except GatewayError as exc:
        return LLMTestResponse(reachable=False, base_url=clean_url, models=[], error=str(exc))
    finally:
        await probe_gw.aclose()


@router.post("/chat", response_model=AssistantChatResponse)
async def chat(request: Request, body: AssistantChatRequest) -> AssistantChatResponse:
    return await _run_chat_turn(request, body)


@router.post("/chat/stream")
async def chat_stream(request: Request, body: AssistantChatRequest) -> StreamingResponse:
    """Stream live PHA stage events, keepalives, and grounded SSE deltas immediately."""
    state = state_of(request)
    if body.research_preview and not state.research_preview_enabled:
        raise HTTPException(
            403,
            detail={
                "code": "research_preview_consent_required",
                "message": "Explicit consent is required to use Experimental AI Research Preview Mode.",
            },
        )

    queue: asyncio.Queue[tuple[str, object]] = asyncio.Queue()

    async def _on_stage(trace_ev: dict[str, object]) -> None:
        await queue.put(("stage", trace_ev))

    async def _worker() -> None:
        try:
            resp = await _run_chat_turn(request, body, on_stage=_on_stage)
            await queue.put(("result", resp))
        except Exception as exc:
            await queue.put(("error", exc))

    task = asyncio.create_task(_worker())

    async def event_stream():
        try:
            while True:
                if await request.is_disconnected():
                    return
                try:
                    kind, item = await asyncio.wait_for(queue.get(), timeout=10.0)
                except TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                if kind == "stage":
                    assert isinstance(item, dict)
                    yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"
                    continue
                if kind == "error":
                    err_msg = str(item)
                    err_payload = {
                        "event": "error",
                        "code": "assistant_error",
                        "message": err_msg,
                    }
                    yield f"data: {json.dumps(err_payload, ensure_ascii=False)}\n\n"
                    return
                response = item
                assert isinstance(response, AssistantChatResponse)
                text = response.answer
                for i in range(0, len(text), 24):
                    chunk = text[i : i + 24]
                    yield f"data: {json.dumps({'delta': chunk}, ensure_ascii=False)}\n\n"
                done_payload = {"done": True, "response": response.model_dump(mode="json")}
                yield f"data: {json.dumps(done_payload, ensure_ascii=False)}\n\n"
                return
        finally:
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
