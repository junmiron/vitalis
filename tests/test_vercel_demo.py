"""Static Vercel demo fixtures must be synthetic, complete and safe."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from vitalis.twin.deltas import decode_int16_delta, read_glb_mesh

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


def test_demo_twin_v2_fixtures_exist_and_decode() -> None:
    responses = json.loads((DEMO / "responses.json").read_text(encoding="utf-8"))
    for presentation in ("masculine", "feminine"):
        base_path = DEMO / "twins" / f"base-{presentation}.glb"
        assert base_path.is_file(), base_path
        base_verts, _, _ = read_glb_mesh(base_path, mesh_name="body")
        assert len(base_verts) > 0
        for use_filtered in ("true", "false"):
            key = f"/v1/twins/timeline?presentation={presentation}&use_filtered={use_filtered}"
            timeline = responses.get(key)
            assert isinstance(timeline, dict), key
            points = timeline["points"]
            assert len(points) >= 2
            assert timeline["vertex_count"] == len(base_verts)
            expected_bytes = timeline["vertex_count"] * 3 * 2
            for pt in points:
                delta_path = DEMO / "twins" / "deltas" / f"{pt['delta_key']}.bin"
                assert delta_path.is_file(), delta_path
                assert delta_path.stat().st_size == expected_bytes
            for pt in (points[0], points[-1]):
                raw = (DEMO / "twins" / "deltas" / f"{pt['delta_key']}.bin").read_bytes()
                decoded = decode_int16_delta(raw, pt["delta_scale"], timeline["vertex_count"])
                assert decoded.shape == (timeline["vertex_count"], 3)
            d_first = decode_int16_delta(
                (DEMO / "twins" / "deltas" / f"{points[0]['delta_key']}.bin").read_bytes(),
                points[0]["delta_scale"],
                timeline["vertex_count"],
            )
            d_last = decode_int16_delta(
                (DEMO / "twins" / "deltas" / f"{points[-1]['delta_key']}.bin").read_bytes(),
                points[-1]["delta_scale"],
                timeline["vertex_count"],
            )
            max_disp = float(np.linalg.norm(d_last - d_first, axis=1).max())
            assert max_disp > 0.025, (key, max_disp)
