"""Offline importer tests across Apple Health, Google Takeout, Renpho CSV, Lab PDF, FHIR, & demo pack."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import fitz

from vitalis.canonical import DuckDBStore, load_catalog
from vitalis.importers import (
    AppleExportImporter,
    FhirBundleFileImporter,
    GoogleExportImporter,
    RenphoCsvImporter,
    apply_lab_qc,
    extract_lab_report,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = REPO_ROOT / "data" / "metrics-catalog.csv"


def _make_pdf(header_date: str, rows: list[tuple[str, str, str, str]]) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 48), header_date, fontsize=11)
    y = 74
    cols = (50, 250, 340, 430)
    for col_text, x in zip(("Marker", "Result", "Unit", "Reference"), cols, strict=True):
        page.insert_text((x, y), col_text, fontsize=10)
    y += 20
    for marker, result, unit, ref in rows:
        if not result and not unit and not ref:
            page.insert_text((50, y), marker, fontsize=10)
        else:
            for col_text, x in zip((marker, result, unit, ref), cols, strict=True):
                if col_text:
                    page.insert_text((x, y), col_text, fontsize=10)
        y += 18
    raw = doc.tobytes()
    doc.close()
    return raw


def test_apple_export_zip_with_ios16_string_and_integer_sleep(tmp_path: Path) -> None:
    xml_body = """<?xml version="1.0" encoding="UTF-8"?>
<HealthData locale="en_US">
  <Record type="HKQuantityTypeIdentifierStepCount" unit="count" value="3000" startDate="2026-04-01 08:00:00 +0000" endDate="2026-04-01 08:30:00 +0000"/>
  <Record type="HKQuantityTypeIdentifierStepCount" unit="count" value="4200" startDate="2026-04-01 18:00:00 +0000" endDate="2026-04-01 18:45:00 +0000"/>
  <Record type="HKQuantityTypeIdentifierRestingHeartRate" unit="count/min" value="58" startDate="2026-04-01 07:00:00 +0000" endDate="2026-04-01 07:01:00 +0000"/>
  <Record type="HKCategoryTypeIdentifierSleepAnalysis" value="HKCategoryValueSleepAnalysisAsleepDeep" startDate="2026-04-01 23:00:00 +0000" endDate="2026-04-02 01:00:00 +0000"/>
  <Record type="HKCategoryTypeIdentifierSleepAnalysis" value="HKCategoryValueSleepAnalysisAsleepREM" startDate="2026-04-02 01:00:00 +0000" endDate="2026-04-02 02:30:00 +0000"/>
  <Record type="HKCategoryTypeIdentifierSleepAnalysis" value="3" startDate="2026-04-02 02:00:00 +0000" endDate="2026-04-02 04:00:00 +0000"/>
</HealthData>
"""
    zip_path = tmp_path / "export.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("apple_health_export/export.xml", xml_body)

    catalog = load_catalog(CATALOG_PATH)
    with DuckDBStore(":memory:") as store:
        store.sync_catalog(catalog)
        rep = AppleExportImporter().import_file(zip_path, store, catalog)
        assert rep.observations_written >= 3
        frames = store.daily_frames(["steps.total", "sleep.duration_total", "sleep.deep_pct"])
        assert abs(float(frames["steps.total"]["value"].iloc[0]) - 7200.0) < 1e-6
        # Deep (2h) + REM (1.5h) + Core (2h) == 5.5 h canonical duration
        assert abs(float(frames["sleep.duration_total"]["value"].iloc[0]) - 5.5) < 1e-6
        assert float(frames["sleep.deep_pct"]["value"].iloc[0]) > 30.0


def test_google_export_zip_json_and_csv(tmp_path: Path) -> None:
    zip_path = tmp_path / "takeout.zip"
    records = [
        {
            "metric": "steps.total",
            "value": 6400,
            "unit": "count",
            "startTime": "2026-04-03T12:00:00Z",
        },
        {
            "dataType": "com.google.heart_rate.resting",
            "value": 60,
            "unit": "bpm",
            "startTime": "2026-04-03T07:00:00Z",
        },
    ]
    csv_text = "date,metric,value,unit\n2026-04-04,steps.total,8100,count\n"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("Health Connect/records.json", json.dumps(records))
        zf.writestr("Google Fit/daily.csv", csv_text)

    catalog = load_catalog(CATALOG_PATH)
    with DuckDBStore(":memory:") as store:
        store.sync_catalog(catalog)
        rep = GoogleExportImporter().import_file(zip_path, store, catalog)
        assert rep.daily_rows_written == 3


def test_renpho_csv_en_and_es_non_destructive_upsert(tmp_path: Path) -> None:
    es_csv = tmp_path / "renpho_es.csv"
    es_csv.write_text(
        "Fecha,Hora,Peso(kg),IMC,Porcentaje de grasa corporal(%)\n"
        "2026-04-01,08:00:00,74.5,23.2,18.4\n",
        encoding="utf-8",
    )
    en_csv = tmp_path / "renpho_en.csv"
    en_csv.write_text(
        "Date,Time,Weight(kg),BMI,Body Fat(%)\n2026-04-02,08:05:00,74.2,23.1,18.2\n",
        encoding="utf-8",
    )

    catalog = load_catalog(CATALOG_PATH)
    with DuckDBStore(":memory:") as store:
        store.sync_catalog(catalog)
        imp = RenphoCsvImporter()
        imp.import_file(es_csv, store, catalog)
        imp.import_file(en_csv, store, catalog)
        df = store.daily_frames(["weight.kg"])["weight.kg"]
        assert df.shape[0] == 2


def test_lab_pdf_numeric_formats_panel_and_qc_unit_guard() -> None:
    raw_pdf = _make_pdf(
        "Laboratory Report - Date: 2026-04-05",
        [
            ("LIPID PANEL", "", "", ""),
            ("HDL Cholesterol", "54,2", "mg/dL", "40 - 80"),
            ("LDL Cholesterol", "1,250", "mg/dL", "0 - 100"),
            ("Triglycerides", "1,25", "mmol/L", "0.4 - 1.7"),
            ("Glucose", "92", "unknown_unit", "70 - 99"),
        ],
    )
    catalog = load_catalog(CATALOG_PATH)
    extraction = extract_lab_report(raw_pdf, catalog)
    apply_lab_qc(extraction, catalog)

    by_raw = {c.marker_raw.lower(): c for c in extraction.candidates}
    assert extraction.candidates
    assert all(c.needs_review for c in extraction.candidates)

    hdl = next(c for k, c in by_raw.items() if "hdl" in k)
    assert abs(hdl.value - 54.2) < 1e-4
    assert hdl.panel == "LIPID PANEL"

    ldl = next(c for k, c in by_raw.items() if "ldl" in k)
    assert abs(ldl.value - 1250.0) < 1e-4

    tg = next(c for k, c in by_raw.items() if "triglycerides" in k)
    assert abs(tg.value - 1.25) < 1e-4

    glu = next(c for k, c in by_raw.items() if "glucose" in k)
    assert glu.value_canonical is None


def test_fhir_bundle_file_importer_and_synthetic_examples_pack(tmp_path: Path) -> None:
    bundle = {
        "resourceType": "Bundle",
        "type": "collection",
        "entry": [
            {
                "resource": {
                    "resourceType": "Observation",
                    "effectiveDateTime": "2026-04-06T09:00:00Z",
                    "code": {
                        "coding": [
                            {"system": "http://loinc.org", "code": "2085-9", "display": "HDL"}
                        ]
                    },
                    "valueQuantity": {"value": 58.0, "unit": "mg/dL"},
                }
            }
        ],
    }
    bundle_path = tmp_path / "fhir_bundle.json"
    bundle_path.write_text(json.dumps(bundle), encoding="utf-8")

    catalog = load_catalog(CATALOG_PATH)
    examples_dir = REPO_ROOT / "examples" / "synthetic-exports"
    assert (examples_dir / "apple_health_export.zip").is_file()
    total_bytes = sum(p.stat().st_size for p in examples_dir.iterdir() if p.is_file())
    assert total_bytes < 200 * 1024

    with DuckDBStore(":memory:") as store:
        store.sync_catalog(catalog)
        fhir_rep = FhirBundleFileImporter().import_file(bundle_path, store, catalog)
        assert fhir_rep.daily_rows_written == 1

        a_rep = AppleExportImporter().import_file(
            examples_dir / "apple_health_export.zip", store, catalog
        )
        g_rep = GoogleExportImporter().import_file(
            examples_dir / "google_takeout_health.zip", store, catalog
        )
        r_rep = RenphoCsvImporter().import_file(examples_dir / "renpho_scale.csv", store, catalog)
        assert a_rep.daily_rows_written > 100
        assert g_rep.daily_rows_written > 50
        assert r_rep.daily_rows_written > 50


def test_apple_localized_zip_and_middle_dot_units(tmp_path: Path) -> None:
    xml_body = """<?xml version="1.0" encoding="UTF-8"?>
<HealthData locale="es_ES">
  <Record type="HKQuantityTypeIdentifierVO2Max" unit="mL/min·kg" value="44.2" startDate="2026-04-01 08:00:00 +0000" endDate="2026-04-01 08:05:00 +0000"/>
  <Record type="HKQuantityTypeIdentifierWalkingSpeed" unit="km/hr" value="5.4" startDate="2026-04-01 09:00:00 +0000" endDate="2026-04-01 09:05:00 +0000"/>
</HealthData>
"""
    zip_path = tmp_path / "exportacion.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("apple_health_export/exportacion.xml", xml_body)
        zf.writestr("apple_health_export/export_cda.xml", "<ClinicalDocument/>")

    catalog = load_catalog(CATALOG_PATH)
    with DuckDBStore(":memory:") as store:
        store.sync_catalog(catalog)
        rep = AppleExportImporter().import_file(zip_path, store, catalog)
        assert rep.daily_rows_written == 2
        frames = store.daily_frames(["vo2max.est", "gait.speed"])
        assert abs(float(frames["vo2max.est"]["value"].iloc[0]) - 44.2) < 1e-4
        assert abs(float(frames["gait.speed"]["value"].iloc[0]) - 1.5) < 1e-4


def test_renpho_dot_date_same_day_latest_resolution(tmp_path: Path) -> None:
    dot_csv = tmp_path / "renpho_dots.csv"
    dot_csv.write_text(
        "Fecha,Hora,Peso(kg),IMC\n2026.05.01,20:00:00,74.8,23.3\n2026.05.01,08:00:00,73.5,22.9\n",
        encoding="utf-8",
    )
    catalog = load_catalog(CATALOG_PATH)
    with DuckDBStore(":memory:") as store:
        store.sync_catalog(catalog)
        RenphoCsvImporter().import_file(dot_csv, store, catalog)
        df = store.daily_frames(["weight.kg"])["weight.kg"]
        assert df.shape[0] == 1
        assert abs(float(df["value"].iloc[0]) - 74.8) < 1e-6
