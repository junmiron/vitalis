"""Offline importer tests across Apple Health, Google Takeout, Renpho CSV, Lab PDF, FHIR, & demo pack."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import fitz
import pytest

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


def test_task31_fhir_components_labs_google_zero_renpho_es_and_mvpa_sum(tmp_path: Path) -> None:
    from vitalis.importers.aggregation import agg_rule

    assert agg_rule("mvpa.minutes", "activity") == "sum"

    # FHIR R4: BP component[] unpacking + entered-in-error skip + DiagnosticReport lab routing
    bundle = {
        "resourceType": "Bundle",
        "type": "collection",
        "entry": [
            {
                "resource": {
                    "resourceType": "Observation",
                    "id": "obs-bp-1",
                    "status": "final",
                    "effectiveDateTime": "2026-04-06T08:00:00Z",
                    "code": {"coding": [{"system": "http://loinc.org", "code": "85354-9"}]},
                    "component": [
                        {
                            "code": {"coding": [{"system": "http://loinc.org", "code": "8480-6"}]},
                            "valueQuantity": {"value": 122.0, "unit": "mm[Hg]"},
                        },
                        {
                            "code": {"coding": [{"system": "http://loinc.org", "code": "8462-4"}]},
                            "valueQuantity": {"value": 78.0, "unit": "mm[Hg]"},
                        },
                    ],
                }
            },
            {
                "resource": {
                    "resourceType": "Observation",
                    "id": "obs-bad-1",
                    "status": "entered-in-error",
                    "effectiveDateTime": "2026-04-06T08:30:00Z",
                    "code": {"coding": [{"system": "http://loinc.org", "code": "40450-8"}]},
                    "valueQuantity": {"value": 99.0, "unit": "/min"},
                }
            },
            {
                "resource": {
                    "resourceType": "DiagnosticReport",
                    "id": "dr-lipids-1",
                    "code": {"text": "Lipid Panel"},
                    "result": [{"reference": "Observation/obs-ldl-1"}],
                }
            },
            {
                "resource": {
                    "resourceType": "Observation",
                    "id": "obs-ldl-1",
                    "status": "final",
                    "effectiveDateTime": "2026-04-06T09:00:00Z",
                    "code": {"coding": [{"system": "http://loinc.org", "code": "2089-1"}]},
                    "valueQuantity": {"value": 100.0, "unit": "mg/dL"},
                }
            },
        ],
    }
    bp_json = tmp_path / "fhir_full.json"
    bp_json.write_text(json.dumps(bundle), encoding="utf-8")

    # Google Fit fpVal=0.0 must not be dropped as falsy
    g_json = tmp_path / "gfit_zero.json"
    g_json.write_text(
        json.dumps(
            {
                "Data Points": [
                    {
                        "dataTypeName": "com.google.step_count.delta",
                        "startTime": "2026-04-07T08:00:00Z",
                        "fitValue": [{"value": {"fpVal": 0.0}}],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    # Spanish Renpho CSV must prefer %d/%m/%Y -> 2026-04-06
    r_csv = tmp_path / "renpho_es.csv"
    r_csv.write_text("Fecha,Hora,Peso(kg),IMC\n06/04/2026,09:00:00,72.1,22.5\n", encoding="utf-8")

    catalog = load_catalog(CATALOG_PATH)
    with DuckDBStore(":memory:") as store:
        store.sync_catalog(catalog)
        rep = FhirBundleFileImporter().import_file(bp_json, store, catalog)
        assert rep.daily_rows_written == 3
        frames = store.daily_frames(["bp.systolic", "bp.diastolic", "hr.resting"])
        assert float(frames["bp.systolic"]["value"].iloc[0]) == 122.0
        assert float(frames["bp.diastolic"]["value"].iloc[0]) == 78.0
        assert "hr.resting" not in frames or frames["hr.resting"].empty
        labs = store.lab_series(["lab.ldl"])
        assert len(labs) == 1
        assert str(labs.iloc[0]["panel"]) == "Lipid Panel"
        assert str(labs.iloc[0]["report_id"]) == "dr-lipids-1"
        panels = (
            store.cursor()
            .execute("SELECT source_name FROM lab_panel WHERE report_id = 'dr-lipids-1'")
            .fetchone()
        )
        assert panels == ("fhir_bundle",)

        g_rep = GoogleExportImporter().import_file(g_json, store, catalog)
        assert g_rep.daily_rows_written == 1
        assert float(store.daily_frames(["steps.total"])["steps.total"]["value"].iloc[0]) == 0.0

        r_rep = RenphoCsvImporter().import_file(r_csv, store, catalog)
        assert r_rep.daily_rows_written == 2
        r_day = store.daily_frames(["weight.kg"])["weight.kg"]["ts"].iloc[0].strftime("%Y-%m-%d")
        assert r_day == "2026-04-06"


def test_task32_loinc_seed_and_three_stage_terminology_mapper() -> None:
    import csv

    from vitalis.canonical import map_marker

    seed_path = REPO_ROOT / "data" / "loinc-seed.csv"
    with seed_path.open(newline="", encoding="utf-8") as fh:
        seed_rows = list(csv.DictReader(fh))
    assert len(seed_rows) >= 120

    catalog = load_catalog(CATALOG_PATH, loinc_seed_path=seed_path)
    for row in seed_rows:
        assert row["metric_id"] in catalog

    # Stage 1: LOINC hint exact match
    m1 = map_marker("Unknown Printed Name", catalog, loinc_hint="2089-1")
    assert m1.metric_id == "lab.ldl"
    assert m1.match_stage == "loinc"
    assert m1.confidence == 1.0

    # Stage 2: Exact bilingual alias from expanded loinc-seed.csv
    m2 = map_marker("Glucèmia basal", catalog)
    assert m2.metric_id == "lab.glucose_fasting"
    assert m2.match_stage == "exact_alias"

    # Stage 3: Fuzzy candidate NEVER auto-assigns metric_id
    m3 = map_marker("Cholesterol Total Serum", catalog)
    assert m3.metric_id is None
    assert m3.match_stage == "fuzzy_suggestion"
    assert any(s["metric_id"] == "lab.tc" for s in m3.suggested_mappings)


@pytest.mark.asyncio
async def test_task33_vision_bomb_guard_and_pdf_pii_redaction() -> None:
    import httpx
    import pymupdf

    from vitalis.llm.client import LLMGateway
    from vitalis.llm.vision_extract import (
        LoopbackVisionLabExtractor,
        VisionImageTooLargeError,
    )

    # 1. Oversized PDF page (> 25 MP) must raise VisionImageTooLargeError BEFORE get_pixmap()
    bomb_doc = pymupdf.open()
    bomb_doc.new_page(width=6000, height=5000)
    bomb_bytes = bomb_doc.tobytes()
    bomb_doc.close()

    async def unused_handler(_req: httpx.Request) -> httpx.Response:
        raise AssertionError("LLM should never be called on bomb PDF")

    gw_bomb = LLMGateway(
        base_url="http://127.0.0.1:9379/v1", transport=httpx.MockTransport(unused_handler)
    )
    try:
        extractor = LoopbackVisionLabExtractor(gw_bomb)
        with pytest.raises(VisionImageTooLargeError):
            await extractor.extract_rows(bomb_bytes, "pdf")
    finally:
        await gw_bomb.aclose()

    # 2. Text-layer PDF PII redaction strips patient email/name before rasterization and calls vision @ temp=0.0
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text((50, 72), "Paciente: Alice Test  Email: alice@example.com")
    page.insert_text((50, 120), "Colesterol HDL   58   mg/dL   > 40")
    pdf_bytes = doc.tobytes()
    doc.close()

    captured: list[dict[str, object]] = []

    async def vision_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "medgemma-2-e4b-it"}]})
        body = json.loads(request.content.decode("utf-8"))
        captured.append(body)
        draft = {
            "reported_date": "2026-04-06",
            "rows": [
                {
                    "marker_raw": "Colesterol HDL (alice@example.com)",
                    "value_raw": "58",
                    "unit_raw": "mg/dL",
                    "ref_text": "> 40",
                    "panel": "lipids",
                }
            ],
        }
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(draft)}}]})

    gw = LLMGateway(
        base_url="http://127.0.0.1:9379/v1", transport=httpx.MockTransport(vision_handler)
    )
    try:
        rows = await LoopbackVisionLabExtractor(gw).extract_rows(pdf_bytes, "pdf")
        assert len(rows) == 1
        assert "alice@example.com" not in rows[0].marker_raw
        assert captured and float(captured[0]["temperature"]) == 0.0
    finally:
        await gw.aclose()


def test_task52_fhir_r4_export_round_trip_and_no_device_id(tmp_path: Path) -> None:
    from datetime import UTC, datetime

    from vitalis.canonical import LabObservation, Observation, export_fhir_json

    catalog = load_catalog(CATALOG_PATH)
    day = datetime(2026, 4, 10, tzinfo=UTC)
    with DuckDBStore(":memory:") as src:
        src.sync_catalog(catalog)
        src.insert_observations(
            [
                Observation(
                    metric_id="steps.total",
                    ts=day,
                    value=8150.0,
                    unit="{steps}",
                    source_system="apple_export",
                    device_id="watch-secret-serial-999",
                ),
                Observation(
                    metric_id="hr.resting",
                    ts=day,
                    value=56.0,
                    unit="/min",
                    source_system="apple_export",
                    device_id="watch-secret-serial-999",
                ),
            ]
        )
        src.insert_lab_observations(
            [
                LabObservation(
                    metric_id="lab.hdl",
                    panel="Lipid Panel",
                    report_id="rep-export-1",
                    value=1.52,
                    unit="mmol/L",
                    ref_low=1.0,
                    ref_high=2.2,
                    ref_text="> 1.0",
                    reported_at=day,
                    source_name="lab_pdf",
                )
            ]
        )
        raw_json = export_fhir_json(src, catalog)
        text = raw_json.decode("utf-8")
        assert "watch-secret-serial-999" not in text
        assert "device_id" not in text
        bundle = json.loads(text)
        assert bundle["resourceType"] == "Bundle"
        assert bundle["type"] == "collection"

    exported_file = tmp_path / "vitalis-fhir-r4.json"
    exported_file.write_bytes(raw_json)

    with DuckDBStore(":memory:") as dst:
        dst.sync_catalog(catalog)
        rep1 = FhirBundleFileImporter().import_file(exported_file, dst, catalog)
        assert rep1.daily_rows_written == 3
        assert float(dst.daily_frames(["steps.total"])["steps.total"]["value"].iloc[0]) == 8150.0
        assert float(dst.daily_frames(["hr.resting"])["hr.resting"]["value"].iloc[0]) == 56.0
        labs = dst.lab_series(["lab.hdl"])
        assert len(labs) == 1
        assert abs(float(labs.iloc[0]["value"]) - 1.52) < 1e-6

        # Re-importing identical FHIR bundle must skip duplicates cleanly
        rep2 = FhirBundleFileImporter().import_file(exported_file, dst, catalog)
        assert rep2.skipped_duplicate_file is True
