"""End-to-end FastAPI TestClient verification with lifespan, CSRF, demo, analytics, PDF/HTML, chat, & purge."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from vitalis.api.config import REPO_ROOT, Settings
from vitalis.api.main import create_app


def test_api_end_to_end_flow_and_openapi_check(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        db_path=tmp_path / "e2e.duckdb",
    )
    app = create_app(settings)

    with TestClient(app) as client:
        health = client.get("/v1/healthz")
        assert health.status_code == 200
        csrf = health.json()["csrf_token"]
        hdr = {"X-Vitalis-CSRF": csrf}

        # Seed synthetic demo pack through real offline importers
        demo = client.post("/v1/imports/demo", headers=hdr)
        assert demo.status_code == 200
        assert demo.json()["status"] == "ok"

        # Metrics & analytics endpoints
        metrics = client.get("/v1/catalog/metrics")
        assert metrics.status_code == 200
        assert len(metrics.json()) >= 25

        overview = client.get("/v1/analytics/overview?window_days=90")
        assert overview.status_code == 200
        assert overview.json()["quality"]

        series = client.get("/v1/analytics/series/steps.total?window_days=90")
        assert series.status_code == 200
        assert series.json()["points"]

        corrs = client.get("/v1/analytics/correlations?window_days=90")
        assert corrs.status_code == 200

        compare = client.get("/v1/analytics/compare?metric_id=steps.total&days=30")
        assert compare.status_code == 200
        comp_json = compare.json()
        assert "series_a" in comp_json
        assert "series_b" in comp_json
        assert len(comp_json["series_a"]) > 0 or len(comp_json["series_b"]) > 0

        # LLM configuration GET / PUT / TEST & loopback guard
        llm_cfg = client.get("/v1/assistant/llm-config")
        assert llm_cfg.status_code == 200
        assert "top_k" in llm_cfg.json()
        assert "top_p" in llm_cfg.json()

        bad_cfg = client.put(
            "/v1/assistant/llm-config",
            headers=hdr,
            json={
                "base_url": "https://api.openai.com/v1",
                "model": "gpt-4o",
                "temperature": 0.2,
                "top_p": 0.9,
                "top_k": 40,
                "max_tokens": 1200,
                "auto_fallback_to_first_loaded": True,
            },
        )
        assert bad_cfg.status_code == 400

        ok_cfg = client.put(
            "/v1/assistant/llm-config",
            headers=hdr,
            json={
                "base_url": "http://127.0.0.1:11434/v1",
                "model": "qwen2.5:7b",
                "temperature": 0.25,
                "top_p": 0.85,
                "top_k": 32,
                "max_tokens": 1024,
                "auto_fallback_to_first_loaded": False,
            },
        )
        assert ok_cfg.status_code == 200
        assert ok_cfg.json()["base_url"] == "http://127.0.0.1:11434/v1"
        assert ok_cfg.json()["top_k"] == 32
        assert ok_cfg.json()["top_p"] == 0.85

        test_probe = client.post(
            "/v1/assistant/llm-config/test",
            headers=hdr,
            json={"base_url": "https://evil.example.com/v1"},
        )
        assert test_probe.status_code == 200
        assert test_probe.json()["reachable"] is False
        assert test_probe.json()["error"]

        labs = client.get("/v1/labs/timeline")
        assert labs.status_code == 200
        assert len(labs.json()) >= 1

        refs = client.get("/v1/references?language=en")
        assert refs.status_code == 200
        assert len(refs.json()) >= 25

        quality = client.get("/v1/analytics/quality?window_days=90")
        assert quality.status_code == 200
        assert quality.json()

        audit = client.get("/v1/audit/verify")
        assert audit.status_code == 200
        assert audit.json()["ok"] is True

        # HTML & PDF summary export
        html_rep = client.get("/v1/report/summary?window_days=90&format=html")
        assert html_rep.status_code == 200
        assert "<html" in html_rep.text.lower()

        pdf_rep = client.get("/v1/report/summary?window_days=90&format=pdf")
        assert pdf_rep.status_code == 200
        assert pdf_rep.content.startswith(b"%PDF")

        # Assistant deterministic chat + Gate 1 refusal + SSE stream
        chat_ok = client.post(
            "/v1/assistant/chat",
            headers=hdr,
            json={
                "question": "What trends are visible in steps over the last 90 days?",
                "language": "en",
            },
        )
        assert chat_ok.status_code == 200
        assert chat_ok.json()["answer"]

        chat_refuse = client.post(
            "/v1/assistant/chat",
            headers=hdr,
            json={"question": "Diagnose what disease I have", "language": "en"},
        )
        assert chat_refuse.status_code == 200
        assert chat_refuse.json()["mode"] == "refusal"

        stream_res = client.post(
            "/v1/assistant/chat/stream",
            headers=hdr,
            json={"question": "Summarise my recorded sleep duration", "language": "en"},
        )
        assert stream_res.status_code == 200
        assert "\n\n" in stream_res.text
        assert '"done": true' in stream_res.text

        # Summarize with plain_language=True returns evidence_details & references
        summ = client.post(
            "/v1/assistant/summarize",
            headers=hdr,
            json={"window_days": 90, "language": "en", "plain_language": True},
        )
        assert summ.status_code == 200
        summ_json = summ.json()
        assert summ_json["summary"]["sections"]
        assert summ_json["evidence_details"]
        assert summ_json["references"]

        # Peak VO2max + body composition + closest HDL assistant visual query
        peak_chat = client.post(
            "/v1/assistant/chat",
            headers=hdr,
            json={
                "question": (
                    "In the month with my highest recorded VO2 max, what were my body composition "
                    "measurements and my closest lab HDL value? Show the data visually too."
                ),
                "language": "en",
            },
        )
        assert peak_chat.status_code == 200
        peak_json = peak_chat.json()
        assert peak_json["answer"]
        assert peak_json["charts"]
        assert any(t["name"] == "get_peak_month_snapshot" for t in peak_json["tool_traces"])

        # Experimental Research Preview Mode: 403 before consent, 400 invalid consent, 200 opt-in
        rp_denied = client.post(
            "/v1/assistant/chat",
            headers=hdr,
            json={
                "question": "Explore non-causal hypotheses in my trends",
                "language": "en",
                "research_preview": True,
            },
        )
        assert rp_denied.status_code == 403

        rp_bad_consent = client.put(
            "/v1/assistant/research-preview",
            headers=hdr,
            json={"enabled": True, "acknowledged": False, "notice_version": "1.0"},
        )
        assert rp_bad_consent.status_code == 400

        rp_ok_consent = client.put(
            "/v1/assistant/research-preview",
            headers=hdr,
            json={"enabled": True, "acknowledged": True, "notice_version": "1.0"},
        )
        assert rp_ok_consent.status_code == 200
        assert rp_ok_consent.json()["enabled"] is True

        health2 = client.get("/v1/healthz")
        assert health2.json()["research_preview_enabled"] is True

        rp_offline = client.post(
            "/v1/assistant/chat",
            headers=hdr,
            json={
                "question": "Explore non-causal hypotheses in my trends",
                "language": "en",
                "research_preview": True,
            },
        )
        assert rp_offline.status_code == 200
        assert rp_offline.json()["mode"] == "experimental_unavailable"
        assert rp_offline.json()["research_preview"] is True
        assert rp_offline.json()["preview_notice"]

        # Progressive SSE streaming emits stage events, delta chunks, and final done response
        stream_res = client.post(
            "/v1/assistant/chat/stream",
            headers=hdr,
            json={"question": "Summarize my resting heart rate", "language": "en"},
        )
        assert stream_res.status_code == 200
        assert "stage" in stream_res.text
        assert '"delta"' in stream_res.text
        assert '"done": true' in stream_res.text

        # Full purge
        purge = client.post("/v1/data/purge", headers=hdr, json={"confirm": "DELETE ALL DATA"})
        assert purge.status_code == 200
        assert purge.json()["status"] == "ok"


def test_generated_openapi_ts_schema_is_in_sync() -> None:
    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "gen_api_types.py"), "--check"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_task33_lab_vision_upload_guards_and_hitl(tmp_path: Path) -> None:
    import pymupdf

    from vitalis.importers.lab_vision import RawVisionRow

    # Create a tiny valid PNG in memory using PyMuPDF
    doc = pymupdf.open()
    page = doc.new_page(width=200, height=120)
    page.insert_text((20, 60), "HDL 58 mg/dL")
    png_bytes = page.get_pixmap().tobytes("png")
    doc.close()

    settings = Settings(_env_file=None, data_dir=tmp_path, db_path=tmp_path / "vision_e2e.duckdb")
    app = create_app(settings)
    with TestClient(app) as client:
        csrf = client.get("/v1/healthz").json()["csrf_token"]
        hdr = {"X-Vitalis-CSRF": csrf}

        # 1. Image without use_vision=True -> 422 vision_opt_in_required
        no_opt = client.post(
            "/v1/labs/upload",
            headers=hdr,
            files={"file": ("lab.png", png_bytes, "image/png")},
        )
        assert no_opt.status_code == 422
        assert no_opt.json()["detail"]["code"] == "vision_opt_in_required"

        # 2. Image with use_vision=True when LLM unavailable -> 503 vision_llm_unavailable
        offline_res = client.post(
            "/v1/labs/upload",
            headers=hdr,
            data={"use_vision": "true"},
            files={"file": ("lab.png", png_bytes, "image/png")},
        )
        assert offline_res.status_code == 503
        assert offline_res.json()["detail"]["code"] == "vision_llm_unavailable"

        # 3. Protocol DI extractor produces mandatory HITL queue row (extract_confidence <= 0.75)
        class FakeVisionExtractor:
            async def extract_rows(self, file_bytes: bytes, ext: str, *, max_pages: int = 5):
                return [
                    RawVisionRow(
                        marker_raw="HDL cholesterol",
                        value_raw="58",
                        unit_raw="mg/dL",
                        panel="lipids",
                        reported_date="2026-04-06",
                    )
                ]

        app.state.vitalis.vision_extractor = FakeVisionExtractor()
        ok_res = client.post(
            "/v1/labs/upload",
            headers=hdr,
            data={"use_vision": "true"},
            files={"file": ("lab.png", png_bytes, "image/png")},
        )
        assert ok_res.status_code == 200
        body = ok_res.json()
        assert body["extraction_method"] == "medgemma2_vision"
        assert body["queued"] == 1

        pending = client.get("/v1/labs/review?status=pending").json()
        assert len(pending) == 1
        assert pending[0]["extraction_method"] == "medgemma2_vision"
        assert pending[0]["extract_confidence"] <= 0.75
        assert "vision_extracted" in pending[0]["reasons"]
        assert client.get("/v1/labs/timeline").json() == []
