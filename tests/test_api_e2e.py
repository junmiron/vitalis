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

        compare = client.get("/v1/analytics/compare?metric_id=steps.total&window_days=30")
        assert compare.status_code == 200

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
