"""Synthetic demo pack covers every importer-mapped body-composition metric and six labs."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

from vitalis.analytics import build_synthetic_export_pack, generate_synthetic_dataset
from vitalis.api.config import REPO_ROOT
from vitalis.canonical import DuckDBStore, Observation, load_catalog
from vitalis.importers import AppleExportImporter, RenphoCsvImporter, extract_lab_report

RENPHO_METRICS = {
    "weight.kg",
    "bmi",
    "body.fat.pct",
    "body.fat_mass.kg",
    "body.muscle.pct",
    "body.muscle.kg",
    "body.skeletal_muscle.pct",
    "body.total_muscle.kg",
    "body.bone.pct",
    "bone.mass.kg",
    "body.protein.pct",
    "body.protein_mass.kg",
    "body.water.pct",
    "body.water_mass.kg",
    "body.lean.kg",
    "body.subcutaneous_fat.pct",
    "body.visceral.fat",
    "bmr",
    "metabolic.age.years",
}
LAB_METRICS = {"lab.tc", "lab.ldl", "lab.hdl", "lab.tg", "lab.hba1c", "lab.glucose_fasting"}
CATALOG = load_catalog(REPO_ROOT / "data" / "metrics-catalog.csv")


def test_generated_pack_imports_all_body_composition_metrics(tmp_path: Path) -> None:
    files = build_synthetic_export_pack(tmp_path / "pack", catalog=CATALOG)
    store = DuckDBStore(tmp_path / "demo.duckdb")
    store.sync_catalog(CATALOG)
    AppleExportImporter().import_file(files["apple_export"], store, CATALOG)
    RenphoCsvImporter().import_file(files["renpho_csv"], store, CATALOG)
    rows = store.cursor().execute("SELECT DISTINCT metric_id FROM obs_numeric").fetchall()
    imported = {str(row[0]) for row in rows}
    assert imported >= RENPHO_METRICS
    assert "height.cm" in imported
    assert "waist.circumference" in imported


def test_generated_lab_pdf_maps_six_canonical_metrics(tmp_path: Path) -> None:
    files = build_synthetic_export_pack(tmp_path / "pack", catalog=CATALOG)
    extraction = extract_lab_report(files["lab_pdf"].read_bytes(), CATALOG)
    mapped = {c.metric_id for c in extraction.candidates if c.metric_id}
    assert mapped >= LAB_METRICS


def test_demo_reset_idempotency_survives_purge(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from vitalis.api.config import Settings
    from vitalis.api.main import create_app

    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        db_path=tmp_path / "demo.duckdb",
        examples_dir=tmp_path / "examples",
        twin_calibration_path=REPO_ROOT / "data" / "twin-calibration.json",
        twin_calibration_study_path=REPO_ROOT / "data" / "twin-calibration-study-masculine.json",
        twin_calibration_studio_path=REPO_ROOT / "data" / "twin-calibration-studio-masculine.json",
    )
    with TestClient(create_app(settings)) as client:
        csrf = client.get("/v1/healthz").json()["csrf_token"]
        base = {"X-Vitalis-CSRF": csrf}
        payload = {"reset": True, "confirm": "DELETE ALL DATA"}
        first = client.post(
            "/v1/imports/demo", json=payload, headers={**base, "Idempotency-Key": "A"}
        )
        assert first.status_code == 200, first.text
        second = client.post(
            "/v1/imports/demo", json=payload, headers={**base, "Idempotency-Key": "B"}
        )
        assert second.status_code == 200, second.text
        replay = client.post(
            "/v1/imports/demo", json=payload, headers={**base, "Idempotency-Key": "A"}
        )
        assert replay.status_code == 200
        assert replay.json() == first.json()
        invalid = client.post(
            "/v1/imports/demo",
            json={"reset": True, "confirm": "wrong"},
            headers={**base, "Idempotency-Key": "C"},
        )
        assert invalid.status_code == 422

        # Without Idempotency-Key header, reset=True must execute fresh and purge prior data.
        stale1 = Observation(
            metric_id="weight.kg",
            ts=datetime(2025, 1, 1, tzinfo=UTC),
            value=140.0,
            unit="kg",
            source_system="manual",
        )
        client.app.state.vitalis.store.insert_observations([stale1])
        fresh1 = client.post("/v1/imports/demo", json=payload, headers=base)
        assert fresh1.status_code == 200
        assert fresh1.json()["status"] == "ok"
        frames1 = client.app.state.vitalis.store.daily_frames(
            ("weight.kg",), as_of_day=date(2026, 12, 31), window_days=3650
        )
        assert 140.0 not in frames1["weight.kg"]["value"].tolist()

        stale2 = Observation(
            metric_id="weight.kg",
            ts=datetime(2025, 1, 2, tzinfo=UTC),
            value=145.0,
            unit="kg",
            source_system="manual",
        )
        client.app.state.vitalis.store.insert_observations([stale2])
        fresh2 = client.post("/v1/imports/demo", json=payload, headers=base)
        assert fresh2.status_code == 200
        assert fresh2.json()["status"] == "ok"
        frames2 = client.app.state.vitalis.store.daily_frames(
            ("weight.kg",), as_of_day=date(2026, 12, 31), window_days=3650
        )
        weights = frames2["weight.kg"]["value"].tolist()
        assert 145.0 not in weights
        assert max(weights) - min(weights) >= 9.5


def test_generated_renpho_header_contains_water_mass(tmp_path: Path) -> None:
    files = build_synthetic_export_pack(tmp_path / "pack", catalog=CATALOG)
    header = files["renpho_csv"].read_text(encoding="utf-8").splitlines()[0]
    assert "Body Water Mass(kg)" in header


def test_synthetic_dataset_has_wide_weight_and_waist_variance() -> None:
    ds = generate_synthetic_dataset(n_days=120, seed=42)
    weights = [v for _, v in ds.series["weight.kg"]]
    waists = [v for _, v in ds.series["waist.circumference"]]
    total_muscles = [v for _, v in ds.series["body.total_muscle.kg"]]
    water_masses = [v for _, v in ds.series["body.water_mass.kg"]]
    leans = [v for _, v in ds.series["body.lean.kg"]]
    assert max(weights) - min(weights) >= 9.5
    assert max(waists) - min(waists) >= 10.0
    for weight, total_muscle, water_mass, lean in zip(
        weights, total_muscles, water_masses, leans, strict=True
    ):
        assert total_muscle < weight
        assert water_mass < lean
