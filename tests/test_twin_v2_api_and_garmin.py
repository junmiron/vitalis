"""E2E tests for Garmin offline export importer, DuckDB twin tables, and /v1/twins/* API."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from vitalis.api.config import REPO_ROOT, Settings
from vitalis.api.main import create_app
from vitalis.canonical import DuckDBStore, load_catalog
from vitalis.importers import GarminExportImporter
from vitalis.twin.deltas import decode_int16_delta


def _client(tmp_path: Path) -> TestClient:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        db_path=tmp_path / "vitalis.duckdb",
        twin_assets_dir=REPO_ROOT / "apps" / "web" / "src" / "assets",
    )
    return TestClient(create_app(settings))


def test_garmin_offline_csv_and_json_importer(tmp_path: Path) -> None:
    store = DuckDBStore(tmp_path / "garmin.duckdb")
    catalog = load_catalog(
        REPO_ROOT / "data" / "metrics-catalog.csv",
        loinc_seed_path=REPO_ROOT / "data" / "loinc-seed.csv",
    )
    store.sync_catalog(catalog)

    csv_path = tmp_path / "garmin_body.csv"
    csv_path.write_text(
        "Date,Weight,BMI,Body Fat %,Skeletal Muscle Mass,Bone Mass,Body Water %,VO2 Max\n"
        "2026-07-01,180.0 lbs,25.5,19.2%,35.4 kg,3.2 kg,58.1%,49\n"
        "2026-07-08,79.5 kg,24.8,18.5%,35.6 kg,3.2 kg,58.6%,50\n",
        encoding="utf-8",
    )
    importer = GarminExportImporter()
    report = importer.import_file(csv_path, store, catalog)
    assert report.records_total == 2
    assert report.observations_written == 14
    assert report.daily_rows_written == 14

    frames = store.daily_frames(["weight.kg", "vo2max.est"], window_days=90)
    assert len(frames["weight.kg"]) == 2
    assert abs(float(frames["weight.kg"].iloc[0]["value"]) - 81.6466) < 0.05
    assert float(frames["vo2max.est"].iloc[1]["value"]) == 50.0

    # JSON export with grams weight
    json_path = tmp_path / "garmin_scale.json"
    json_path.write_text(
        json.dumps(
            {
                "dateWeightList": [
                    {
                        "calendarDate": "2026-07-15",
                        "weight": 78800,
                        "bodyFat": 18.0,
                        "muscleMass": 35800,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    jrep = importer.import_file(json_path, store, catalog)
    assert jrep.daily_rows_written == 3
    store.close()


def test_twins_v2_api_base_mesh_deltas_etag_and_purge(tmp_path: Path) -> None:
    with _client(tmp_path) as client:
        # Import synthetic Garmin data via the offline connector endpoint
        health = client.get("/v1/healthz").json()
        csrf = health["csrf_token"]

        csv_bytes = (
            b"Date,Weight,Body Fat %,Skeletal Muscle Mass,Body Water %\n"
            b"2026-06-01,94.0 kg,28.0%,36.0 kg,52.0%\n"
            b"2026-07-01,85.0 kg,22.0%,36.5 kg,56.0%\n"
            b"2026-08-01,78.0 kg,16.5%,37.0 kg,59.5%\n"
        )
        imp = client.post(
            "/v1/imports/garmin_export",
            files={"file": ("garmin.csv", csv_bytes, "text/csv")},
            headers={"X-Vitalis-CSRF": csrf},
        )
        assert imp.status_code == 200, imp.text

        # Solve & retrieve timeline via POST /v1/twins/solve
        solve_resp = client.post(
            "/v1/twins/solve",
            json={
                "presentation": "masculine",
                "height_cm": 178.0,
                "age_years": 35.0,
                "waist_cm": 92.0,
                "engine": "studio_morph",
            },
            headers={"X-Vitalis-CSRF": csrf},
        )
        assert solve_resp.status_code == 200, solve_resp.text
        assert "etag" in {k.lower() for k in solve_resp.headers}
        body = solve_resp.json()
        assert body["engine"] == "studio_morph"
        assert len(body["points"]) == 3
        assert body["points"][0]["state"]["composition_tier"] == "C2"
        assert body["points"][0]["state"]["geometry_tier"] == "G0"
        assert body["points"][-1]["state"]["geometry_tier"] == "G1"

        # GET /v1/twins/timeline returns identical ETag (cache hit in DuckDB + disk)
        tl_resp = client.get(
            "/v1/twins/timeline?presentation=masculine&height_cm=178&age_years=35&waist_cm=92&engine=studio_morph"
        )
        assert tl_resp.status_code == 200
        assert tl_resp.json()["etag"] == body["etag"]

        # Fetch canonical Base GLB
        glb_resp = client.get("/v1/twins/base-mesh?presentation=masculine&engine=studio_morph")
        assert glb_resp.status_code == 200
        assert glb_resp.content[:4] == b"glTF"

        # Fetch quantized Int16 delta buffer and decode
        pt0 = body["points"][0]
        delta_resp = client.get(f"/v1/twins/deltas/{pt0['delta_key']}")
        assert delta_resp.status_code == 200
        decoded = decode_int16_delta(delta_resp.content, pt0["delta_scale"], body["vertex_count"])
        assert decoded.shape == (body["vertex_count"], 3)

        # Path traversal / bad key rejected cleanly
        bad_delta = client.get("/v1/twins/deltas/..%2Fsecret")
        assert bad_delta.status_code in (404, 422)

        # DELETE ALL DATA purges twin_body_state and twin_solution too
        purge = client.post(
            "/v1/data/purge",
            json={"confirm": "DELETE ALL DATA"},
            headers={"X-Vitalis-CSRF": csrf},
        )
        assert purge.status_code == 200
        deleted = purge.json()["deleted"]
        assert deleted["twin_body_state"] == 3
        assert deleted["twin_solution"] == 3
