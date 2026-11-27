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
