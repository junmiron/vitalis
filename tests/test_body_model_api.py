"""Digital Twin endpoint: consistent source families, validation and generated types."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from vitalis.analytics import load_twin_calibration
from vitalis.api.config import REPO_ROOT
from vitalis.api.main import create_app
from vitalis.canonical import DuckDBStore, Observation

DAY = datetime(2026, 8, 10, 12, tzinfo=UTC)
REFERENCE = load_twin_calibration(REPO_ROOT / "data" / "twin-calibration.json").reference


def _obs(metric: str, value: float, source: str = "renpho_csv", day: datetime = DAY) -> Observation:
    return Observation(metric_id=metric, ts=day, value=value, unit="", source_system=source)


def _app(tmp_path: Path, *, calibration: Path | None = None):
    from vitalis.api.config import Settings

    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        db_path=tmp_path / "twin.duckdb",
        twin_calibration_path=calibration or REPO_ROOT / "data" / "twin-calibration.json",
    )
    app = create_app(settings)
    return app


def test_body_model_endpoint_returns_timeline_and_14_morphs(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        store: DuckDBStore = client.app.state.vitalis.store
        store.insert_observations(
            [
                _obs("weight.kg", REFERENCE.weight_kg),
                _obs("height.cm", REFERENCE.height_cm),
                _obs("body.fat_mass.kg", REFERENCE.fat_mass_kg),
                _obs("body.muscle.kg", REFERENCE.muscle_kg),
                _obs("body.fat.pct", 18.0),
                _obs("bmi", 22.9),
                _obs("body.visceral.fat", 6.0),
                _obs("weight.kg", REFERENCE.weight_kg + 1.0, day=DAY - timedelta(days=1)),
                _obs("body.fat_mass.kg", REFERENCE.fat_mass_kg + 0.4, day=DAY - timedelta(days=1)),
                _obs("body.muscle.kg", REFERENCE.muscle_kg - 0.4, day=DAY - timedelta(days=1)),
            ]
        )
        response = client.get("/v1/analytics/body-model?window_days=90")
        assert response.status_code == 200
        body = response.json()
        assert body["preset_default"] == "study"
        assert body["window_days"] == 90
        assert body["coverage"]["dates"] == 2
        assert len(body["points"][0]["morphs"]) == 14
        assert body["points"][0]["inputs"]["height_cm"] == REFERENCE.height_cm
        assert body["points"][0]["model_approximate"] is False


def test_body_model_prefers_one_source_family_per_day(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        store: DuckDBStore = client.app.state.vitalis.store
        store.insert_observations(
            [
                _obs("weight.kg", 75.8, source="apple_export"),
                _obs("body.fat.pct", 13.7, source="apple_export"),
                _obs("body.fat_mass.kg", 14.22, source="renpho_csv"),
                _obs("body.muscle.kg", 38.93, source="renpho_csv"),
                _obs("weight.kg", 70.53, source="renpho_csv"),
            ]
        )
        body = client.get("/v1/analytics/body-model?window_days=90").json()
        point = next(p for p in body["points"] if p["date"] == "2026-08-10")
        assert point["inputs"]["source_system"] == "renpho_csv"
        assert point["inputs"]["weight_kg"] == 70.53
        assert point["inputs"]["fat_mass_kg"] == 14.22
        assert point["inputs"]["mixed_source"] is True


def test_body_model_rejects_overlong_window_and_missing_calibration(tmp_path: Path) -> None:
    app = _app(tmp_path)
    with TestClient(app) as client:
        assert client.get("/v1/analytics/body-model?window_days=3651").status_code == 422

    missing = _app(tmp_path, calibration=tmp_path / "absent.json")
    with TestClient(missing) as client:
        response = client.get("/v1/analytics/body-model")
        assert response.status_code == 503
        assert response.json()["detail"]["code"] == "twin_calibration_unavailable"


def test_body_model_generated_schema_is_current() -> None:
    script = REPO_ROOT / "scripts" / "gen_api_types.py"
    result = __import__("subprocess").run(
        [__import__("sys").executable, str(script), "--check"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
