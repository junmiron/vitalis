"""Unit conversions, DuckDB precedence views, hash-chained audit verification, and portability."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from vitalis.canonical import (
    DuckDBStore,
    Observation,
    UnitError,
    export_archive,
    import_archive,
    load_catalog,
    to_canonical_value,
)

CATALOG_PATH = Path(__file__).resolve().parents[1] / "data" / "metrics-catalog.csv"


def test_unit_conversions_and_incompatible_unit_guard() -> None:
    # HDL molecular weight factor: 1 mmol/L == 38.67 mg/dL (not 35.495)
    hdl, unit = to_canonical_value("lab.hdl", 1.0, "mmol/L", "mg/dL")
    assert unit == "mmol/L"
    assert abs(hdl - 38.67) < 0.05

    # ng/mL -> nmol/L must not collide on generic ug/L alias across different MWs
    vitd, vitd_unit = to_canonical_value("lab.vitd", 30.0, "ng/mL", "nmol/L")
    assert vitd_unit == "ng/mL"
    assert abs(vitd - 30.0 * 2.496) < 0.2

    folate, folate_unit = to_canonical_value("lab.folate", 10.0, "ng/mL", "nmol/L")
    assert folate_unit == "ng/mL"
    assert abs(folate - 10.0 * 2.266) < 0.2
    assert abs(vitd / 30.0 - folate / 10.0) > 0.1

    with pytest.raises(UnitError):
        to_canonical_value("steps.total", 42.0, "mmol/L", "count")


def test_obs_numeric_preferred_multi_day_and_source_precedence() -> None:
    catalog = load_catalog(CATALOG_PATH)
    day1 = datetime(2026, 5, 1, 12, 0, tzinfo=UTC)
    day2 = day1 + timedelta(days=1)

    with DuckDBStore(":memory:") as store:
        store.sync_catalog(catalog)
        store.insert_observations(
            [
                Observation("weight.kg", day1, value=75.4, unit="kg", source_system="renpho_csv"),
                Observation("weight.kg", day1, value=75.1, unit="kg", source_system="apple_export"),
                Observation("weight.kg", day2, value=75.2, unit="kg", source_system="renpho_csv"),
            ]
        )
        df = store.daily_frames(["weight.kg"], as_of_day=day2.date(), window_days=30)["weight.kg"]
        assert df.shape[0] == 2
        row_day1 = df.loc[df["ts"].dt.date == day1.date()].iloc[0]
        # apple_export (rank 20) takes precedence over renpho_csv (rank 30)
        assert abs(float(row_day1["value"]) - 75.1) < 1e-6


def test_audit_log_hash_chain_tamper_and_corrupt_json_detection() -> None:
    with DuckDBStore(":memory:") as store:
        store.append_audit("import_started", actor="user", entity="apple.zip", detail={"rows": 10})
        store.append_audit("import_finished", actor="user", entity="apple.zip", detail={"rows": 10})
        ok_res = store.verify_audit_chain()
        assert ok_res.ok is True
        assert ok_res.checked == 2

        # Tamper with detail -> corrupt JSON must be reported cleanly (not uncaught JSONDecodeError)
        store.cursor().execute("UPDATE audit_log SET detail = '{bad-json' WHERE seq = 2")
        corrupt_res = store.verify_audit_chain()
        assert corrupt_res.ok is False
        assert corrupt_res.broken_seq == 2


def test_portability_export_and_import_round_trip(tmp_path: Path) -> None:
    catalog = load_catalog(CATALOG_PATH)
    day1 = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)

    with DuckDBStore(tmp_path / "src.duckdb") as src:
        src.sync_catalog(catalog)
        src.insert_observations(
            [
                Observation(
                    "steps.total", day1, value=8200.0, unit="count", source_system="apple_export"
                ),
                Observation(
                    "hr.resting", day1, value=57.0, unit="bpm", source_system="apple_export"
                ),
            ]
        )
        src.append_audit("seed", actor="test", entity="demo")
        archive_bytes = export_archive(src)

    with DuckDBStore(tmp_path / "dst.duckdb") as dst:
        dst.sync_catalog(catalog)
        summary = import_archive(dst, archive_bytes)
        assert summary["restored"]["obs_numeric"] == 2
        # Verify sequence continues safely after restore without PK collision
        dst.insert_observations(
            [
                Observation(
                    "steps.total",
                    day1 + timedelta(days=1),
                    value=9100.0,
                    unit="count",
                    source_system="apple_export",
                )
            ]
        )
        assert dst.source_counts()["apple_export"] == 3


def test_late_utc_observation_preserves_utc_date() -> None:
    catalog = load_catalog(CATALOG_PATH)
    late_utc = datetime(2026, 5, 1, 23, 30, tzinfo=UTC)
    with DuckDBStore(":memory:") as store:
        store.sync_catalog(catalog)
        store.insert_observations(
            [Observation("weight.kg", late_utc, value=74.0, unit="kg", source_system="renpho_csv")]
        )
        df = store.daily_frames(["weight.kg"])["weight.kg"]
        assert df.shape[0] == 1
        assert df["ts"].dt.date.iloc[0] == late_utc.date()


def test_legacy_v1_schema_auto_migration(tmp_path: Path) -> None:
    """Ensure stores with legacy v1 schemas auto-migrate cleanly on initialization."""
    db_file = tmp_path / "legacy.duckdb"
    import duckdb

    conn = duckdb.connect(str(db_file))
    # Create legacy v1 table shapes
    conn.execute("""
        CREATE TABLE source_alias (
            alias VARCHAR NOT NULL,
            metric_id VARCHAR NOT NULL,
            source_system VARCHAR NOT NULL,
            PRIMARY KEY (source_system, alias)
        );
        CREATE TABLE metric (
            metric_id VARCHAR PRIMARY KEY,
            label_en VARCHAR NOT NULL,
            label_es VARCHAR NOT NULL,
            category VARCHAR NOT NULL,
            domains VARCHAR,
            loinc_code VARCHAR,
            ucum_unit VARCHAR NOT NULL,
            direction_of_good VARCHAR,
            mcid_abs DOUBLE,
            mcid_pct DOUBLE,
            baseline_window_days INTEGER NOT NULL DEFAULT 60,
            priority VARCHAR
        );
        CREATE TABLE lab_observation (
            obs_id UBIGINT PRIMARY KEY,
            metric_id VARCHAR NOT NULL,
            panel VARCHAR NOT NULL DEFAULT 'labs',
            report_id VARCHAR NOT NULL,
            reported_at TIMESTAMPTZ NOT NULL,
            value DOUBLE NOT NULL,
            unit VARCHAR NOT NULL,
            ref_low DOUBLE,
            ref_high DOUBLE,
            ref_text VARCHAR,
            method VARCHAR,
            flag_raw VARCHAR,
            loinc_chosen VARCHAR,
            mapping_confidence DOUBLE,
            extract_confidence DOUBLE,
            needs_review BOOLEAN,
            page INTEGER
        );
        CREATE TABLE lab_panel (
            report_id VARCHAR PRIMARY KEY,
            lab_name VARCHAR,
            collected_at TIMESTAMPTZ,
            reported_at TIMESTAMPTZ NOT NULL,
            source_file_hash VARCHAR,
            n_markers INTEGER,
            review_required BOOLEAN
        );
        CREATE TABLE triage_event (
            event_id UBIGINT PRIMARY KEY
        );
    """)
    conn.execute("INSERT INTO source_alias VALUES ('legacy_alias', 'weight.kg', 'renpho_csv')")
    conn.execute(
        "INSERT INTO lab_panel (report_id, lab_name, reported_at) VALUES ('REP1', 'Quest', '2026-01-01 10:00:00Z')"
    )
    conn.execute(
        "INSERT INTO lab_observation (obs_id, metric_id, panel, report_id, reported_at, value, unit) "
        "VALUES (1, 'lab.ldl', 'lipids', 'REP1', '2026-01-01 10:00:00Z', 2.8, 'mmol/L')"
    )
    conn.close()

    # Now open with DuckDBStore: it must auto-migrate without raising BinderException
    catalog = load_catalog(CATALOG_PATH)
    with DuckDBStore(db_file) as store:
        store.sync_catalog(catalog)
        labs = store.lab_series(["lab.ldl"])
        assert not labs.empty
        assert labs.iloc[0]["value"] == 2.8
        assert "lab_id" in labs.columns
        # triage_event should have been dropped
        tables = {t[0] for t in store.cursor().execute("SHOW TABLES").fetchall()}
        assert "triage_event" not in tables
        assert "source_alias" in tables


def test_legacy_lab_review_queue_migration_and_by_name_restore(tmp_path: Path) -> None:
    import duckdb

    from vitalis.canonical import export_archive, import_archive

    db_file = tmp_path / "legacy_queue.duckdb"
    conn = duckdb.connect(str(db_file))
    conn.execute("""
        CREATE SEQUENCE IF NOT EXISTS seq_lab_review_id START 1;
        CREATE TABLE lab_review_queue (
            review_id          UBIGINT PRIMARY KEY DEFAULT nextval('seq_lab_review_id'),
            report_id          VARCHAR NOT NULL,
            page               INTEGER NOT NULL DEFAULT 1,
            panel              VARCHAR NOT NULL DEFAULT 'labs',
            marker_raw         VARCHAR NOT NULL,
            value_raw          VARCHAR NOT NULL,
            unit_raw           VARCHAR NOT NULL DEFAULT '',
            source_line        VARCHAR NOT NULL,
            metric_id          VARCHAR,
            value_parsed       DOUBLE,
            value_canonical    DOUBLE,
            unit_canonical     VARCHAR,
            ref_low            DOUBLE,
            ref_high           DOUBLE,
            ref_text           VARCHAR,
            flag_raw           VARCHAR,
            extract_confidence DOUBLE NOT NULL DEFAULT 0.0,
            mapping_confidence DOUBLE,
            reasons_json       VARCHAR NOT NULL DEFAULT '[]',
            reported_at        VARCHAR,
            status             VARCHAR NOT NULL DEFAULT 'pending',
            created_at         TIMESTAMPTZ NOT NULL,
            resolved_at        TIMESTAMPTZ
        );
        INSERT INTO lab_review_queue (
            report_id, marker_raw, value_raw, source_line, created_at
        ) VALUES ('rep-1', 'HDL', '58', 'HDL | 58 | mg/dL', CURRENT_TIMESTAMP);
    """)
    conn.close()

    catalog = load_catalog(CATALOG_PATH)
    with DuckDBStore(db_file) as store:
        store.sync_catalog(catalog)
        rows = store.list_lab_extractions(status="pending")
        assert len(rows) == 1
        assert rows[0]["extraction_method"] == "pymupdf_table"
        assert rows[0]["loinc_code"] is None
        assert rows[0]["suggested_mappings"] == []
        archive_bytes = export_archive(store)

    with DuckDBStore(":memory:") as dst:
        dst.sync_catalog(catalog)
        import_archive(dst, archive_bytes)
        restored = dst.list_lab_extractions(status="pending")
        assert len(restored) == 1
        assert restored[0]["report_id"] == "rep-1"
