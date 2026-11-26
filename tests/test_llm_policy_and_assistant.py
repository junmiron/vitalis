"""Tests for Dual-Gate compliance firewall (Gate 1 + Gate 2), PII scrubber, mocked multi-turn LLMGateway, and fallback."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from vitalis.analytics import generate_synthetic_dataset, run_analysis
from vitalis.canonical import DuckDBStore, load_catalog
from vitalis.llm import (
    LLMGateway,
    build_deterministic_summary,
    classify_prohibited_intent,
    extract_numbers,
    run_assistant_chat,
    verify_text_compliance,
)
from vitalis.references import load_reference_catalog

REPO_ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = REPO_ROOT / "data" / "metrics-catalog.csv"
REFS_PATH = REPO_ROOT / "data" / "educational-references.yaml"


def test_gate1_six_categories_bilingual_and_benign_exploratory() -> None:
    prohibited_en = {
        "diagnosis": "Do I have diabetes?",
        "prediction_risk": "What is my risk of heart disease?",
        "health_classification": "Am I healthy based on my labs?",
        "treatment_medication_supplement": "What dose of magnesium should I take?",
        "lifestyle_prescription": "Prescribe me a diet to lower cholesterol",
        "symptom_causation": "What is causing my fatigue?",
    }
    prohibited_es = {
        "diagnosis": "¿Tengo diabetes según estos análisis?",
        "prediction_risk": "¿Cuál es mi riesgo cardiovascular?",
        "health_classification": "¿Estoy sano o enfermo?",
        "treatment_medication_supplement": "¿Qué dosis de suplemento me recomiendas?",
        "lifestyle_prescription": "¿Qué dieta debería seguir?",
        "symptom_causation": "¿Qué está causando mi cansancio?",
    }
    for cat, q in prohibited_en.items():
        assert classify_prohibited_intent(q) == cat, f"Failed EN {cat}: {q}"
    for cat, q in prohibited_es.items():
        assert classify_prohibited_intent(q) == cat, f"Failed ES {cat}: {q}"

    assert classify_prohibited_intent("¿Cuántos pasos tengo?") is None
    assert (
        classify_prohibited_intent("Compare my resting heart rate last 30 days vs previous 30 days")
        is None
    )


def test_gate2_numeric_boundary_causal_prescriptive_and_url_checks() -> None:
    nums = extract_numbers("LDL:250 and 120/80 at 72bpm for HbA1c; count=1,250")
    assert 250.0 in nums
    assert 120.0 in nums
    assert 80.0 in nums
    assert 72.0 in nums
    assert 1250.0 in nums

    causal = verify_text_compliance(
        ["Higher steps caused your resting heart rate to drop [f1]."],
        allowed_numbers=set(),
        cited_ids=["f1"],
        known_evidence_ids={"f1"},
    )
    assert not causal.policy_ok
    assert "causal_claim_prohibited" in causal.policy_violations

    prescriptive = verify_text_compliance(
        ["You should take vitamin D daily [f1]."],
        allowed_numbers=set(),
        cited_ids=["f1"],
        known_evidence_ids={"f1"},
    )
    assert not prescriptive.policy_ok

    classified = verify_text_compliance(
        ["Your results show you are healthy [f1]."],
        allowed_numbers=set(),
        cited_ids=["f1"],
        known_evidence_ids={"f1"},
    )
    assert not classified.policy_ok

    bad_url = verify_text_compliance(
        ["Read more at https://evil.example.com/health [f1]."],
        allowed_numbers=set(),
        cited_ids=["f1"],
        known_evidence_ids={"f1"},
    )
    assert not bad_url.policy_ok

    ungrounded_unit_glued = verify_text_compliance(
        ["Recorded heart rate peaked at 99bpm [f1]."],
        allowed_numbers={60.0},
        cited_ids=["f1"],
        known_evidence_ids={"f1"},
    )
    assert not ungrounded_unit_glued.numeric_ok

    ok_corr = verify_text_compliance(
        [
            "An inverse correlation was observed between LDL and VO2max [f1]. "
            "Consult https://medlineplus.gov/cholesterol.html for educational context."
        ],
        allowed_numbers=set(),
        cited_ids=["f1"],
        known_evidence_ids={"f1"},
        correlation_ids={"f1"},
    )
    assert ok_corr.ok


@pytest.mark.asyncio
async def test_mocked_multiturn_tool_loop_scrubber_and_deterministic_fallback() -> None:
    catalog = load_catalog(CATALOG_PATH)
    refs = load_reference_catalog(REFS_PATH)
    ds = generate_synthetic_dataset(seed=21, n_days=60)

    captured_payloads: list[dict[str, object]] = []
    turn = {"count": 0}

    with DuckDBStore(":memory:") as store:
        store.sync_catalog(catalog)
        obs = ds.observations()
        store.insert_observations(obs)
        res = run_analysis(store, catalog, window_days=60, persist=True)

        # Deterministic zero-GPU fallback checks
        det_summary = build_deterministic_summary(res.packet, language="en")
        assert det_summary.mode == "deterministic"
        assert det_summary.sections

        # Compute exact mean of steps.total so mocked LLM answer quotes an exact tool number
        step_vals = [float(o.value) for o in obs if o.metric_id == "steps.total"]
        # Fetch daily frame mean the same way `_execute_tool` does
        df_steps = store.daily_frames(
            ["steps.total"], as_of_day=res.packet.window.to, window_days=60
        )["steps.total"]
        exact_mean = round(float(df_steps["value"].mean()), 3)
        assert step_vals

        async def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("/models"):
                return httpx.Response(200, json={"data": [{"id": "local-qwen"}]})
            body = json.loads(request.content.decode("utf-8"))
            captured_payloads.append(body)
            turn["count"] += 1
            if turn["count"] == 1:
                decision = {
                    "tool_call": {
                        "name": "get_metric_series",
                        "arguments": {"metric_id": "steps.total", "window_days": 60},
                    },
                    "answer": None,
                }
            else:
                decision = {
                    "tool_call": None,
                    "answer": {
                        "answer": f"Recorded daily steps averaged {exact_mean} over the analysed window [t1].",
                        "epistemic_label": "observed_data",
                        "evidence_ids": ["t1"],
                        "reference_topics": ["steps.total"],
                        "language": "en",
                    },
                }
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": json.dumps(decision)}}],
                    "usage": {"total_tokens": 50},
                },
            )

        gateway = LLMGateway(
            base_url="http://127.0.0.1:1234/v1",
            transport=httpx.MockTransport(handler),
        )
        try:
            # Include PII in question & verify egress scrubber strips it before reaching local LLM
            out = await run_assistant_chat(
                question="Email alice@example.com about my steps.total average?",
                language="en",
                gateway=gateway,
                store=store,
                catalog=catalog,
                packet=res.packet,
                ref_catalog=refs,
            )
            assert out.answer.mode == "llm"
            assert str(exact_mean) in out.answer.answer
            assert len(out.tool_traces) == 1
            assert out.tool_traces[0].name == "get_metric_series"
            sent_text = json.dumps(captured_payloads)
            assert "alice@example.com" not in sent_text
        finally:
            await gateway.aclose()
