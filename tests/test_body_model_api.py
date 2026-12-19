"""Digital Twin endpoint: consistent source families, validation and generated types."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from vitalis.analytics import ALL_MORPH_NAMES, load_twin_calibration
from vitalis.api.config import REPO_ROOT
from vitalis.api.main import create_app
from vitalis.canonical import DuckDBStore, Observation

DAY = datetime(2026, 8, 10, 12, tzinfo=UTC)
REFERENCE = load_twin_calibration(REPO_ROOT / "data" / "twin-calibration.json").reference


def _obs(metric: str, value: float, source: str = "renpho_csv", day: datetime = DAY) -> Observation:
    return Observation(metric_id=metric, ts=day, value=value, unit="", source_system=source)


def _app(
    tmp_path: Path,
    *,
    calibration: Path | None = None,
    regression: Path | None = None,
):
    from vitalis.api.config import Settings

    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        db_path=tmp_path / "twin.duckdb",
        twin_calibration_path=calibration or REPO_ROOT / "data" / "twin-calibration.json",
        twin_shape_regression_path=regression or REPO_ROOT / "data" / "twin-shape-regression.json",
    )
    app = create_app(settings)
    return app


@contextmanager
def app_context(
    directory: Path,
    observations: list[Observation],
    *,
    regression: Path | None = None,
) -> Iterator[TestClient]:
    directory.mkdir(parents=True, exist_ok=True)
    with TestClient(_app(directory, regression=regression)) as client:
        store: DuckDBStore = client.app.state.vitalis.store
        store.insert_observations(observations)
        yield client


def _day_point(client: TestClient, query: str = "/v1/analytics/body-model?window_days=90") -> dict:
    response = client.get(query)
    assert response.status_code == 200, response.text
    return next(point for point in response.json()["points"] if point["date"] == "2026-08-10")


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


def test_metabolic_age_proxy_does_not_change_source_family(tmp_path: Path) -> None:
    observations = [
        _obs("weight.kg", 75.8, source="apple_export"),
        _obs("body.fat.pct", 13.7, source="apple_export"),
        _obs("body.fat_mass.kg", 14.22, source="renpho_csv"),
        _obs("body.muscle.kg", 38.93, source="renpho_csv"),
        _obs("weight.kg", 70.53, source="renpho_csv"),
    ]
    with app_context(tmp_path / "plain", observations) as plain:
        baseline = _day_point(plain)
    with app_context(
        tmp_path / "age",
        observations + [_obs("metabolic.age.years", 31.0, source="apple_export")],
    ) as aged:
        point = _day_point(aged)
    assert point["inputs"]["source_system"] == baseline["inputs"]["source_system"]
    assert point["inputs"]["weight_kg"] == baseline["inputs"]["weight_kg"]
    assert point["inputs"]["fat_mass_kg"] == baseline["inputs"]["fat_mass_kg"]
    assert point["inputs"]["mixed_source"] == baseline["inputs"]["mixed_source"]
    assert point["inputs"]["height_cm"] == baseline["inputs"]["height_cm"]
    assert point["inputs"]["age_years"] == 31.0
    assert "age_years" in point["estimated"]


def test_regression_table_changes_returned_morphs(tmp_path: Path) -> None:
    observations = [
        _obs("weight.kg", REFERENCE.weight_kg),
        _obs("height.cm", REFERENCE.height_cm),
        _obs("body.fat_mass.kg", REFERENCE.fat_mass_kg + 2.0),
        _obs("body.muscle.kg", REFERENCE.muscle_kg + 2.0),
        _obs("body.fat.pct", 22.0),
        _obs("waist.circumference", 82.0),
    ]
    query = "/v1/analytics/body-model?window_days=90&sex=feminine&age_years=65&hip_cm=108"
    with app_context(tmp_path / "with", observations, regression=None) as with_table:
        with_morphs = _day_point(with_table, query)["morphs"]
    with app_context(
        tmp_path / "without", observations, regression=tmp_path / "absent.json"
    ) as without_table:
        without_morphs = _day_point(without_table, query)["morphs"]
    assert with_morphs != without_morphs
    assert set(with_morphs) == set(ALL_MORPH_NAMES)


def test_body_model_waist_override_and_chest_input(tmp_path: Path) -> None:
    observations = [
        _obs("weight.kg", REFERENCE.weight_kg),
        _obs("height.cm", REFERENCE.height_cm),
        _obs("body.fat_mass.kg", REFERENCE.fat_mass_kg + 2.0),
        _obs("body.muscle.kg", REFERENCE.muscle_kg + 2.0),
        _obs("body.fat.pct", 22.0),
        _obs("waist.circumference", 82.0),
    ]
    query = "/v1/analytics/body-model?window_days=90&waist_cm=110&chest_cm=120"
    with app_context(tmp_path, observations) as client:
        recorded = _day_point(client)
        overridden = _day_point(client, query)
    assert recorded["inputs"]["waist_cm"] == 82.0
    assert recorded["inputs"]["chest_cm"] is None
    assert overridden["inputs"]["waist_cm"] == 110.0
    assert overridden["inputs"]["chest_cm"] == 120.0
    assert overridden["morphs"]["waist_taper"] != recorded["morphs"]["waist_taper"]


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


def test_body_model_single_date_calibration_scales_other_dates(tmp_path: Path) -> None:
    d_heavy = datetime(2026, 7, 25, 12, tzinfo=UTC)
    d_anchor = datetime(2026, 9, 20, 12, tzinfo=UTC)
    d_slim = datetime(2026, 11, 21, 12, tzinfo=UTC)
    observations = [
        _obs("weight.kg", 88.0, day=d_heavy),
        _obs("height.cm", 175.0, day=d_heavy),
        _obs("body.fat_mass.kg", 25.5, day=d_heavy),
        _obs("body.muscle.kg", 34.5, day=d_heavy),
        _obs("body.fat.pct", 29.0, day=d_heavy),
        _obs("weight.kg", 78.0, day=d_anchor),
        _obs("height.cm", 175.0, day=d_anchor),
        _obs("body.fat_mass.kg", 15.6, day=d_anchor),
        _obs("body.muscle.kg", 35.0, day=d_anchor),
        _obs("body.fat.pct", 20.0, day=d_anchor),
        _obs("weight.kg", 74.0, day=d_slim),
        _obs("height.cm", 175.0, day=d_slim),
        _obs("body.fat_mass.kg", 11.8, day=d_slim),
        _obs("body.muscle.kg", 35.5, day=d_slim),
        _obs("body.fat.pct", 16.0, day=d_slim),
    ]
    query = (
        "/v1/analytics/body-model?window_days=365&as_of=2026-12-01"
        "&calibration_date=2026-09-20&waist_cm=85&hip_cm=98&chest_cm=102"
    )
    with app_context(tmp_path, observations) as client:
        res = client.get(query)
        assert res.status_code == 200, res.text
        pts = {p["date"]: p for p in res.json()["points"]}

    anchor = pts["2026-09-20"]
    heavy = pts["2026-07-25"]
    slim = pts["2026-11-21"]
    assert anchor["inputs"]["waist_cm"] == 85.0
    assert anchor["inputs"]["hip_cm"] == 98.0
    assert anchor["inputs"]["chest_cm"] == 102.0
    assert "waist_cm" not in anchor["estimated"]

    assert heavy["inputs"]["waist_cm"] > 90.0
    assert heavy["inputs"]["hip_cm"] > 101.0
    assert heavy["inputs"]["chest_cm"] > 105.0
    assert {"waist_cm", "hip_cm", "chest_cm"}.issubset(set(heavy["estimated"]))

    assert slim["inputs"]["waist_cm"] < 85.0
    assert slim["inputs"]["hip_cm"] < 98.0
