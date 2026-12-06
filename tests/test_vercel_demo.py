"""Static Vercel demo fixtures must be synthetic, complete and safe."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "apps" / "web" / "public" / "demo"


def test_demo_fixtures_exist() -> None:
    responses = json.loads((DEMO / "responses.json").read_text(encoding="utf-8"))
    assert responses["/v1/catalog/metrics"]
    assert responses["/v1/analytics/overview?window_days=90"]["trends"]
    for table in ("obs_numeric", "metric", "source_precedence", "lab_observation", "lab_panel"):
        path = DEMO / "tables" / f"{table}.parquet"
        assert path.is_file(), path
        assert path.stat().st_size > 0


def test_staged_answers_are_complete_and_labelled() -> None:
    staged = json.loads((DEMO / "assistant.json").read_text(encoding="utf-8"))
    assert staged
    for entry in staged.values():
        response = entry["response"]
        assert entry["question"]
        assert response["answer"]
        assert response["reliability_warning"]
        assert response["medical_disclaimer"]
        assert isinstance(response["research_preview"], bool)
        if response["research_preview"]:
            assert response["mode"] in {"research_preview", "llm"}
            payload = response["research_preview_payload"]
            assert payload
            assert payload["observed_summary"]
            assert payload["preview_notice"]
            assert payload["reliability_warning"]
            assert payload["medical_disclaimer"]
            assert response["preview_notice"]
            assert response["compliance_audit"]
        else:
            assert response["mode"] == "deterministic"
            assert response["research_preview_payload"] is None
