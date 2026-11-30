"""Synthetic demo pack covers every importer-mapped body-composition metric and six labs."""

from __future__ import annotations

from pathlib import Path

from vitalis.analytics import build_synthetic_export_pack
from vitalis.api.config import REPO_ROOT
from vitalis.canonical import DuckDBStore, load_catalog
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


def test_generated_renpho_header_contains_water_mass(tmp_path: Path) -> None:
    files = build_synthetic_export_pack(tmp_path / "pack", catalog=CATALOG)
    header = files["renpho_csv"].read_text(encoding="utf-8").splitlines()[0]
    assert "Body Water Mass(kg)" in header
