"""Configuration, host/CSRF middleware, XXE/ZIP-bomb, and purge security tests."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from vitalis.api.config import REPO_ROOT, Settings
from vitalis.api.main import create_app
from vitalis.canonical import DuckDBStore, LabObservation, Observation, load_catalog
from vitalis.importers import AppleExportImporter, IngestionSecurityError
from vitalis.importers.guards import validate_zip_archive


def test_env_example_loads_cleanly_and_enforces_loopback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in list(monkeypatch._setitem) if hasattr(monkeypatch, "_setitem") else []:
        _ = key
    import os

    for env_key in list(os.environ):
        if env_key.startswith("VITALIS_"):
            monkeypatch.delenv(env_key, raising=False)

    cfg = Settings(_env_file=REPO_ROOT / ".env.example")
    assert cfg.lms_base_url.startswith("http://127.0.0.1")

    with pytest.raises(ValidationError):
        Settings(_env_file=None, lms_base_url="http://192.168.1.50:1234/v1")

    with pytest.raises(ValidationError):
        Settings(_env_file=None, lms_base_url="https://api.openai.com/v1")


def test_trusted_host_and_csrf_enforcement(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        db_path=tmp_path / "sec.duckdb",
    )
    app = create_app(settings)
    with TestClient(app) as client:
        # Evil Host header must be rejected by host verification
        evil = client.get("/v1/healthz", headers={"Host": "evil.example.com"})
        assert evil.status_code == 403

        # Mutating POST and sensitive GET /v1/export blocked without CSRF token
        assert client.post("/v1/imports/demo").status_code == 403
        assert client.get("/v1/export").status_code == 403

        # Fetch CSRF cookie + token from healthz
        health = client.get("/v1/healthz")
        assert health.status_code == 200
        csrf = health.json()["csrf_token"]
        assert csrf

        # Now mutating POST and export succeed
        demo_res = client.post("/v1/imports/demo", headers={"X-Vitalis-CSRF": csrf})
        assert demo_res.status_code == 200

        export_res = client.get("/v1/export", headers={"X-Vitalis-CSRF": csrf})
        assert export_res.status_code == 200
        assert export_res.headers["content-type"].startswith("application/zip")


def test_apple_exporter_blocks_xxe_dtd(tmp_path: Path) -> None:
    xxe_xml = tmp_path / "export.xml"
    xxe_xml.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE HealthData [ <!ENTITY secret SYSTEM "file:///etc/passwd"> ]>\n'
        '<HealthData locale="en_US"><Record type="HKQuantityTypeIdentifierStepCount" '
        'unit="count" value="100" startDate="2026-01-01 08:00:00 +0000" '
        'endDate="2026-01-01 09:00:00 +0000"/></HealthData>\n',
        encoding="utf-8",
    )
    catalog = load_catalog(REPO_ROOT / "data" / "metrics-catalog.csv")
    with DuckDBStore(":memory:") as store:
        store.sync_catalog(catalog)
        with pytest.raises((IngestionSecurityError, ValueError)):
            AppleExportImporter().import_file(xxe_xml, store, catalog)


def test_validate_zip_rejects_zip_slip_and_zip_bomb(tmp_path: Path) -> None:
    slip_buf = io.BytesIO()
    with zipfile.ZipFile(slip_buf, "w") as zf:
        zf.writestr("../evil.txt", "owned")
    slip_buf.seek(0)
    with (
        zipfile.ZipFile(slip_buf, "r") as zf,
        pytest.raises(IngestionSecurityError, match="unsafe ZIP member"),
    ):
        validate_zip_archive(zf)

    bomb_buf = io.BytesIO()
    with zipfile.ZipFile(bomb_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("big.xml", b"A" * (3 * 1024 * 1024))
    bomb_buf.seek(0)
    with (
        zipfile.ZipFile(bomb_buf, "r") as zf,
        pytest.raises(IngestionSecurityError, match="compression ratio|size exceeds"),
    ):
        validate_zip_archive(zf, max_compression_ratio=20.0)


def test_purge_all_clears_all_user_tables() -> None:
    from datetime import UTC, datetime

    catalog = load_catalog(REPO_ROOT / "data" / "metrics-catalog.csv")
    with DuckDBStore(":memory:") as store:
        store.sync_catalog(catalog)
        now = datetime.now(UTC)
        store.insert_observations(
            [
                Observation(
                    metric_id="steps.total",
                    ts=now,
                    value=7500.0,
                    unit="count",
                    source_system="manual",
                )
            ]
        )
        store.insert_lab_observations(
            [
                LabObservation(
                    metric_id="lab.hdl",
                    panel="lipids",
                    report_id="rep-1",
                    value=52.0,
                    unit="mg/dL",
                    reported_at=now,
                )
            ]
        )
        store.record_import_run(
            source_id="manual",
            input_name="manual.json",
            input_sha256="abc123",
            status="ok",
            records_total=1,
            observations_written=1,
            daily_rows_written=1,
            skipped_existing=0,
            quarantined=[],
        )
        store.add_lab_extractions(
            "rep-2",
            [{"page": 1, "marker_raw": "HDL", "value_raw": "55", "unit_raw": "mg/dL"}],
        )
        store.save_analysis_snapshot(
            snapshot_id="snap-1",
            as_of_day=now.date(),
            window_days=90,
            inputs_hash="h1",
            packet_json='{"findings": []}',
        )
        store.append_audit("test_event", actor="test", entity="e1")

        deleted = store.purge_all()
        assert deleted["obs_numeric"] == 1
        assert deleted["lab_observation"] == 1

        from vitalis.canonical import USER_DATA_TABLES

        for table in USER_DATA_TABLES:
            count = store.cursor().execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            assert count == 0
        # Tamper-evident audit log remains intact across user data purge
        assert store.verify_audit_chain().ok is True


def test_export_subpath_requires_csrf(tmp_path: Path) -> None:
    from fastapi import HTTPException
    from starlette.requests import Request

    from vitalis.api.security import verify_request_origin_and_auth

    settings = Settings(
        _env_file=None,
        data_dir=tmp_path,
        db_path=tmp_path / "sec_sub.duckdb",
    )
    app = create_app(settings)
    with TestClient(app) as client:
        csrf = client.get("/v1/healthz").json()["csrf_token"]
        base_scope = {
            "type": "http",
            "method": "GET",
            "path": "/v1/export/subpath",
            "app": app,
            "scheme": "http",
            "server": ("127.0.0.1", 8777),
            "client": ("127.0.0.1", 54321),
        }
        req_no_csrf = Request({**base_scope, "headers": [(b"host", b"127.0.0.1:8777")]})
        with pytest.raises(HTTPException) as exc_info:
            verify_request_origin_and_auth(req_no_csrf)
        assert exc_info.value.status_code == 403
        assert exc_info.value.detail["code"] == "csrf_required"

        req_with_csrf = Request(
            {
                **base_scope,
                "headers": [
                    (b"host", b"127.0.0.1:8777"),
                    (b"x-vitalis-csrf", csrf.encode("ascii")),
                ],
            }
        )
        verify_request_origin_and_auth(req_with_csrf)


@pytest.mark.asyncio
async def test_llm_precedence_v2_yaml_and_vision_temp_pinning(tmp_path: Path) -> None:
    from vitalis.api.state import build_state
    from vitalis.llm.routing import load_model_router

    # 1. Backward compatibility with schema_version: 2 YAML
    v2_yaml = tmp_path / "models_v2.yaml"
    v2_yaml.write_text(
        "schema_version: 2\n"
        "server:\n"
        "  base_url: http://127.0.0.1:1234/v1\n"
        "roles:\n"
        "  chat:\n"
        "    model: custom-v2\n"
        "    temperature: 0.2\n",
        encoding="utf-8",
    )
    v2_router = load_model_router(v2_yaml)
    assert v2_router.base_url == "http://127.0.0.1:1234/v1"
    assert v2_router.get("chat").model == "custom-v2"

    # 2. Precedence: models.yaml > default, explicit lms_base_url > models.yaml, llm_settings.json > all
    state_yaml = build_state(
        Settings(
            _env_file=None,
            data_dir=tmp_path / "s1",
            models_config=v2_yaml,
        )
    )
    try:
        assert state_yaml.router.base_url == "http://127.0.0.1:1234/v1"
        assert state_yaml.gateway is not None
        assert state_yaml.gateway.base_url == "http://127.0.0.1:1234/v1"
    finally:
        await state_yaml.aclose()

    state_env = build_state(
        Settings(
            _env_file=None,
            data_dir=tmp_path / "s2",
            models_config=v2_yaml,
            lms_base_url="http://127.0.0.1:11434/v1",
        )
    )
    try:
        assert state_env.router.base_url == "http://127.0.0.1:11434/v1"
        await state_env.update_llm_config(
            base_url="http://127.0.0.1:9379/v1",
            model="medgemma-2-e4b-it",
            temperature=0.35,
            top_p=0.9,
            top_k=40,
            max_tokens=1536,
        )
        assert state_env.router.get("chat").temperature == 0.35
        assert state_env.router.get("synthesis").temperature == 0.35
        assert state_env.router.get("vision").temperature == 0.0
        assert state_env.router.get("vision").model == "medgemma-2-e4b-it"
    finally:
        await state_env.aclose()

    # Reload from persisted llm_settings.json overrides explicit Settings.lms_base_url
    state_reloaded = build_state(
        Settings(
            _env_file=None,
            data_dir=tmp_path / "s2",
            models_config=v2_yaml,
            lms_base_url="http://127.0.0.1:11434/v1",
        )
    )
    try:
        assert state_reloaded.router.base_url == "http://127.0.0.1:9379/v1"
        assert state_reloaded.router.get("vision").temperature == 0.0
    finally:
        await state_reloaded.aclose()


def test_export_fhir_requires_csrf_and_returns_fhir_json(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, data_dir=tmp_path, db_path=tmp_path / "fhir_sec.duckdb")
    app = create_app(settings)
    with TestClient(app) as client:
        assert client.get("/v1/export/fhir").status_code == 403
        csrf = client.get("/v1/healthz").json()["csrf_token"]
        client.post("/v1/imports/demo", headers={"X-Vitalis-CSRF": csrf})
        res = client.get("/v1/export/fhir", headers={"X-Vitalis-CSRF": csrf})
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("application/fhir+json")
        payload = res.json()
        assert payload["resourceType"] == "Bundle"
        assert payload["type"] == "collection"
        assert payload["entry"]
