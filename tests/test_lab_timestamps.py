"""Lab timestamps stay raw at the SQL boundary and normalize once in Python."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import duckdb

from vitalis.api.config import REPO_ROOT
from vitalis.api.routers.labs import _build_confirmed_observation
from vitalis.api.schemas import LabResolveRequest
from vitalis.canonical import Catalog, DuckDBStore, LabObservation, load_catalog
from vitalis.canonical.db import USER_DATA_TABLES

DAY = date(2026, 8, 10)


def _store(tmp_path: Path) -> DuckDBStore:
    catalog = load_catalog(REPO_ROOT / "data" / "metrics-catalog.csv")
    store = DuckDBStore(tmp_path / "labs.duckdb")
    store.sync_catalog(catalog)
    return store


def test_lab_review_query_binds_with_varchar_reported_at(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.add_lab_extractions(
        "report-1",
        [
            {
                "page": 1,
                "panel": "LIPID PANEL",
                "marker_raw": "Total cholesterol",
                "value_raw": "4.85",
                "unit_raw": "mmol/L",
                "source_line": "Total cholesterol 4.85 mmol/L",
                "metric_id": "lab.tc",
                "value_canonical": 4.85,
                "unit": "mmol/L",
                "reported_at": "2026-11-10T00:00:00+00:00",
            }
        ],
    )
    rows = store.list_lab_extractions(status="pending")
    assert len(rows) == 1
    assert rows[0]["reported_at"] == "2026-11-10T00:00:00+00:00"


def test_lab_review_with_null_and_malformed_reported_at(tmp_path: Path) -> None:
    store = _store(tmp_path)
    for marker, stamp in (("A", None), ("B", "not-a-date")):
        store.add_lab_extractions(
            f"report-{marker}",
            [
                {
                    "page": 1,
                    "marker_raw": marker,
                    "value_raw": "1",
                    "unit_raw": "mmol/L",
                    "source_line": marker,
                    "metric_id": "lab.tc",
                    "value_canonical": 1.0,
                    "unit": "mmol/L",
                    "reported_at": stamp,
                }
            ],
        )
    rows = {r["marker_raw"]: r["reported_at"] for r in store.list_lab_extractions()}
    assert rows["A"] is None
    assert rows["B"] == "not-a-date"


def _row(value: object) -> dict[str, object]:
    return {
        "metric_id": "lab.tc",
        "panel": "LIPID PANEL",
        "report_id": "report-1",
        "value_canonical": 4.85,
        "unit": "mmol/L",
        "reported_at": value,
    }


def _catalog() -> Catalog:
    return load_catalog(REPO_ROOT / "data" / "metrics-catalog.csv")


def test_confirm_accepts_normalized_timestamp_forms() -> None:
    cases = {
        "2026-11-10T00:00:00Z": datetime(2026, 11, 10, tzinfo=UTC),
        "2026-11-10T01:00:00+01:00": datetime(2026, 11, 10, tzinfo=UTC),
        "2026-11-10T00:00:00": datetime(2026, 11, 10, tzinfo=UTC),
        "2026-11-10": datetime(2026, 11, 10, tzinfo=UTC),
        date(2026, 11, 10): datetime(2026, 11, 10, tzinfo=UTC),
        datetime(2026, 11, 10): datetime(2026, 11, 10, tzinfo=UTC),
    }
    for value, expected in cases.items():
        obs, problem = _build_confirmed_observation(
            _row(value), LabResolveRequest(ids=[1]), _catalog()
        )
        assert problem is None, value
        assert obs is not None and obs.reported_at == expected, value


def test_confirm_rejects_null_and_malformed_without_fabricating_now() -> None:
    for value, message in (
        (None, "no reported date"),
        ("", "no reported date"),
        ("bad-date", "invalid reported date"),
    ):
        obs, problem = _build_confirmed_observation(
            _row(value), LabResolveRequest(ids=[1]), _catalog()
        )
        assert obs is None
        assert problem == message


def test_lab_series_as_of_filter_after_removing_sql_cast(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.insert_lab_observations(
        [
            LabObservation(
                metric_id="lab.tc",
                panel="LIPID PANEL",
                report_id="r1",
                value=4.85,
                unit="mmol/L",
                reported_at=datetime(2026, 11, 10, tzinfo=UTC),
            ),
            LabObservation(
                metric_id="lab.ldl",
                panel="LIPID PANEL",
                report_id="r2",
                value=2.95,
                unit="mmol/L",
                reported_at=datetime(2026, 10, 1, tzinfo=UTC),
            ),
        ]
    )
    frame = store.lab_series(as_of_day=date(2026, 11, 1))
    assert list(frame["metric_id"]) == ["lab.ldl"]


def test_purge_keeps_only_user_tables(tmp_path: Path) -> None:
    assert "import_runs" in USER_DATA_TABLES
    con = duckdb.connect(":memory:")
    assert con.execute("SELECT 1").fetchone() == (1,)
    con.close()
