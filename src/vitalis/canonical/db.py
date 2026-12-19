"""Single-store DuckDB canonical persistence, hash-chained audit log, and query helpers."""

from __future__ import annotations

import hashlib
import json
import math
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from vitalis.runtime_paths import bundle_root

from .catalog import Catalog

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
if not SCHEMA_PATH.is_file():
    SCHEMA_PATH = bundle_root() / "vitalis" / "canonical" / "schema.sql"

SOURCE_PRECEDENCE: dict[str, int] = {
    "lab_pdf": 10,
    "fhir_bundle": 15,
    "apple_export": 20,
    "garmin_export": 22,
    "google_export": 25,
    "renpho_csv": 30,
    "manual": 50,
    "synthetic": 80,
}

USER_DATA_TABLES: tuple[str, ...] = (
    "obs_numeric",
    "lab_observation",
    "lab_panel",
    "import_runs",
    "quarantine_items",
    "lab_review_queue",
    "analysis_snapshot",
    "twin_body_state",
    "twin_solution",
)


@dataclass(frozen=True, slots=True)
class Observation:
    metric_id: str
    ts: datetime
    value: float
    unit: str
    granularity: str = "day"
    source_system: str = "manual"
    device_id: str | None = None
    quality: int = 100


@dataclass(frozen=True, slots=True)
class LabObservation:
    metric_id: str
    panel: str
    report_id: str
    value: float
    unit: str
    ref_low: float | None = None
    ref_high: float | None = None
    ref_text: str | None = None
    method: str | None = None
    flag_raw: str | None = None
    mapping_confidence: float | None = None
    extract_confidence: float | None = None
    reported_at: datetime | None = None
    lab_id: str | None = None
    source_name: str = "lab_pdf"


@dataclass(frozen=True, slots=True)
class AuditVerification:
    ok: bool
    checked: int
    broken_seq: int | None = None
    reason: str = ""


def source_rank(source_system: str) -> int:
    """Precedence rank for a source system (lower wins); unknown sources rank 99."""
    return SOURCE_PRECEDENCE.get(source_system, 99)


def _utc_ts(dt: datetime | None = None) -> datetime:
    val = dt or datetime.now(UTC)
    if val.tzinfo is None:
        return val.replace(tzinfo=UTC)
    return val.astimezone(UTC)


def _hash_audit_row(
    *,
    seq: int,
    ts_iso: str,
    event_type: str,
    actor: str,
    entity: str,
    detail_json: str,
    prev_hash: str,
) -> str:
    payload = json.dumps(
        {
            "seq": seq,
            "ts": ts_iso,
            "event_type": event_type,
            "actor": actor,
            "entity": entity,
            "detail": detail_json,
            "prev_hash": prev_hash,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class DuckDBStore:
    """Single-writer, cursor-per-read DuckDB store for all Vitalis tables."""

    def __init__(self, path: str | Path = ":memory:") -> None:
        self._path = str(path)
        if self._path != ":memory:":
            Path(self._path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = duckdb.connect(self._path)
        self.init_schema()

    def init_schema(self) -> None:
        with self._lock:
            self._migrate_legacy_schema()
            self._conn.execute(SCHEMA_PATH.read_text(encoding="utf-8"))

    def _migrate_legacy_schema(self) -> None:
        """Upgrade legacy v1 schemas or drop obsolete/stale tables cleanly."""
        try:
            tables = {row[0] for row in self._conn.execute("SHOW TABLES").fetchall()}
        except Exception:
            return

        if not tables:
            return

        # 1. Reference tables: source_alias & metric (safe to drop/recreate; sync_catalog repopulates)
        if "source_alias" in tables:
            cols = {row[0] for row in self._conn.execute("DESCRIBE source_alias").fetchall()}
            if "source_code" not in cols:
                self._conn.execute("DROP TABLE source_alias")

        if "metric" in tables:
            cols = {row[0] for row in self._conn.execute("DESCRIBE metric").fetchall()}
            if "domains" in cols or "priority" in cols:
                self._conn.execute("DROP TABLE metric")

        # 2. Legacy v1 lab tables migration
        if "lab_observation" in tables:
            cols = {row[0] for row in self._conn.execute("DESCRIBE lab_observation").fetchall()}
            if "lab_id" not in cols:
                self._conn.execute("""
                    CREATE TABLE IF NOT EXISTS lab_observation_v2 (
                        lab_id             VARCHAR PRIMARY KEY,
                        metric_id          VARCHAR NOT NULL,
                        panel              VARCHAR NOT NULL DEFAULT 'labs',
                        report_id          VARCHAR NOT NULL,
                        value              DOUBLE NOT NULL,
                        unit               VARCHAR NOT NULL,
                        ref_low            DOUBLE,
                        ref_high           DOUBLE,
                        ref_text           VARCHAR,
                        method             VARCHAR,
                        flag_raw           VARCHAR,
                        mapping_confidence DOUBLE,
                        extract_confidence DOUBLE,
                        reported_at        TIMESTAMPTZ NOT NULL
                    );
                """)
                self._conn.execute("""
                    INSERT OR IGNORE INTO lab_observation_v2
                    SELECT
                        COALESCE(report_id || '-' || metric_id || '-' || strftime(reported_at, '%Y%m%d%H%M%S'), 'lab-' || CAST(obs_id AS VARCHAR)) AS lab_id,
                        metric_id,
                        COALESCE(panel, 'labs'),
                        report_id,
                        value,
                        unit,
                        ref_low,
                        ref_high,
                        ref_text,
                        method,
                        flag_raw,
                        mapping_confidence,
                        extract_confidence,
                        reported_at
                    FROM lab_observation;
                """)
                self._conn.execute("DROP TABLE lab_observation")
                self._conn.execute("ALTER TABLE lab_observation_v2 RENAME TO lab_observation")

        if "lab_panel" in tables:
            cols = {row[0] for row in self._conn.execute("DESCRIBE lab_panel").fetchall()}
            if "panel_name" not in cols:
                self._conn.execute("""
                    CREATE TABLE IF NOT EXISTS lab_panel_v2 (
                        report_id   VARCHAR PRIMARY KEY,
                        panel_name  VARCHAR NOT NULL,
                        reported_at TIMESTAMPTZ NOT NULL,
                        source_name VARCHAR
                    );
                """)
                self._conn.execute("""
                    INSERT OR IGNORE INTO lab_panel_v2
                    SELECT
                        report_id,
                        COALESCE(lab_name, 'labs') AS panel_name,
                        reported_at,
                        'lab_pdf' AS source_name
                    FROM lab_panel;
                """)
                self._conn.execute("DROP TABLE lab_panel")
                self._conn.execute("ALTER TABLE lab_panel_v2 RENAME TO lab_panel")

        # 3. Clean up obsolete v1 prohibited clinical / legacy tables
        legacy_tables = (
            "anomaly_event",
            "change_point",
            "correlation_finding",
            "daily_features",
            "evidence_packet",
            "score_snapshot",
            "trend_artifact",
            "triage_event",
        )
        for lt in legacy_tables:
            if lt in tables:
                self._conn.execute(f"DROP TABLE IF EXISTS {lt}")

        if "lab_review_queue" in tables:
            self._conn.execute(
                "ALTER TABLE lab_review_queue ADD COLUMN IF NOT EXISTS "
                "extraction_method VARCHAR DEFAULT 'pymupdf_table'"
            )
            self._conn.execute(
                "ALTER TABLE lab_review_queue ADD COLUMN IF NOT EXISTS loinc_code VARCHAR"
            )
            self._conn.execute(
                "ALTER TABLE lab_review_queue ADD COLUMN IF NOT EXISTS "
                "suggested_mappings_json VARCHAR DEFAULT '[]'"
            )

    def cursor(self) -> duckdb.DuckDBPyConnection:
        """Return a thread-safe cursor clone sharing the single database instance."""
        return self._conn.cursor()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> DuckDBStore:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------ reference sync

    def sync_catalog(self, catalog: Catalog) -> None:
        """Upsert catalogue metrics and aliases so SQL queries have rich metadata."""
        metric_rows = [
            (
                m.metric_id,
                m.label_en or m.metric_id,
                m.label_es or m.label_en or m.metric_id,
                m.category or "other",
                m.loinc_code or None,
                m.ucum_unit,
                int(m.baseline_window_days),
            )
            for m in catalog.iter_rows()
        ]
        alias_rows = [
            (system, code, metric_id) for (system, code), metric_id in catalog.alias_index().items()
        ]
        with self._lock:
            self._conn.execute("BEGIN TRANSACTION")
            try:
                self._conn.execute("DELETE FROM metric")
                self._conn.executemany(
                    "INSERT INTO metric (metric_id, label_en, label_es, category, loinc_code, "
                    "ucum_unit, baseline_window_days) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    metric_rows,
                )
                self._conn.execute("DELETE FROM source_alias")
                if alias_rows:
                    self._conn.executemany(
                        "INSERT OR IGNORE INTO source_alias (source_system, source_code, metric_id) "
                        "VALUES (?, ?, ?)",
                        alias_rows,
                    )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    # ------------------------------------------------------------------ numeric observations

    def insert_observations(self, observations: Sequence[Observation]) -> int:
        rows = [
            (
                o.metric_id,
                _utc_ts(o.ts),
                o.granularity,
                float(o.value),
                o.unit,
                o.source_system,
                o.device_id,
                int(o.quality),
            )
            for o in observations
            if math.isfinite(o.value)
        ]
        if not rows:
            return 0
        with self._lock:
            self._conn.execute("BEGIN TRANSACTION")
            try:
                self._conn.executemany(
                    "INSERT INTO obs_numeric (metric_id, ts, granularity, value, unit, "
                    "source_system, device_id, quality) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    rows,
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
        return len(rows)

    def replace_source_days(
        self,
        source_system: str,
        observations: Sequence[Observation],
        *,
        full_source_replace: bool = False,
    ) -> int:
        """Atomically replace observations for touched `(metric_id, day)` pairs (or full source)."""
        valid = [o for o in observations if math.isfinite(o.value)]
        with self._lock:
            self._conn.execute("BEGIN TRANSACTION")
            try:
                if full_source_replace:
                    self._conn.execute(
                        "DELETE FROM obs_numeric WHERE source_system = ?", [source_system]
                    )
                else:
                    touched = {(o.metric_id, _utc_ts(o.ts).date()) for o in valid}
                    for metric_id, day in touched:
                        self._conn.execute(
                            "DELETE FROM obs_numeric WHERE source_system = ? "
                            "AND metric_id = ? AND CAST(ts AT TIME ZONE 'UTC' AS DATE) = ?",
                            [source_system, metric_id, day],
                        )
                rows = [
                    (
                        o.metric_id,
                        _utc_ts(o.ts),
                        o.granularity,
                        float(o.value),
                        o.unit,
                        o.source_system,
                        o.device_id,
                        int(o.quality),
                    )
                    for o in valid
                ]
                if rows:
                    self._conn.executemany(
                        "INSERT INTO obs_numeric (metric_id, ts, granularity, value, unit, "
                        "source_system, device_id, quality) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        rows,
                    )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
        return len(valid)

    def daily_frames(
        self,
        metric_ids: Sequence[str] | None = None,
        *,
        as_of_day: date | None = None,
        window_days: int | None = None,
        preferred_only: bool = True,
    ) -> dict[str, pd.DataFrame]:
        table = "obs_numeric_preferred" if preferred_only else "obs_numeric"
        clauses = ["granularity = 'day'"]
        params: list[Any] = []
        if metric_ids:
            placeholders = ", ".join("?" for _ in metric_ids)
            clauses.append(f"metric_id IN ({placeholders})")
            params.extend(metric_ids)
        if as_of_day is not None:
            clauses.append("CAST(ts AT TIME ZONE 'UTC' AS DATE) <= ?")
            params.append(as_of_day)
            if window_days is not None:
                start_day = as_of_day - timedelta(days=max(window_days - 1, 0))
                clauses.append("CAST(ts AT TIME ZONE 'UTC' AS DATE) >= ?")
                params.append(start_day)
        sql = (
            f"SELECT metric_id, CAST(ts AT TIME ZONE 'UTC' AS TIMESTAMP) AS ts, value, unit, source_system "
            f"FROM {table} WHERE {' AND '.join(clauses)} ORDER BY metric_id, ts"
        )
        cur = self.cursor()
        try:
            df = cur.execute(sql, params).df()
        finally:
            cur.close()
        if df.empty:
            return {}
        df["ts"] = pd.to_datetime(df["ts"], utc=True)
        out: dict[str, pd.DataFrame] = {}
        for mid, group in df.groupby("metric_id", sort=True):
            out[str(mid)] = group[["ts", "value", "unit", "source_system"]].reset_index(drop=True)
        return out

    def latest_values(
        self,
        metric_ids: Sequence[str] | None = None,
        *,
        as_of_day: date | None = None,
        lookback_days: int = 7,
    ) -> dict[str, float]:
        end_day = as_of_day or date.today()
        start_day = end_day - timedelta(days=max(lookback_days - 1, 0))
        clauses = ["granularity = 'day'", "CAST(ts AT TIME ZONE 'UTC' AS DATE) BETWEEN ? AND ?"]
        params: list[Any] = [start_day, end_day]
        if metric_ids:
            placeholders = ", ".join("?" for _ in metric_ids)
            clauses.append(f"metric_id IN ({placeholders})")
            params.extend(metric_ids)
        sql = (
            "SELECT metric_id, MEDIAN(value) AS med FROM obs_numeric_preferred "
            f"WHERE {' AND '.join(clauses)} GROUP BY metric_id"
        )
        cur = self.cursor()
        try:
            rows = cur.execute(sql, params).fetchall()
        finally:
            cur.close()
        return {str(mid): float(val) for mid, val in rows if val is not None and math.isfinite(val)}

    def source_counts(self) -> dict[str, int]:
        cur = self.cursor()
        try:
            rows = cur.execute(
                "SELECT source_system, COUNT(*) FROM obs_numeric GROUP BY source_system"
            ).fetchall()
        finally:
            cur.close()
        return {str(src): int(cnt) for src, cnt in rows}

    def max_observation_day(self) -> date | None:
        cur = self.cursor()
        try:
            obs_max = cur.execute(
                "SELECT MAX(CAST(ts AT TIME ZONE 'UTC' AS DATE)) FROM obs_numeric"
            ).fetchone()[0]
            lab_max = cur.execute(
                "SELECT MAX(CAST(reported_at AT TIME ZONE 'UTC' AS DATE)) FROM lab_observation"
            ).fetchone()[0]
        finally:
            cur.close()
        candidates = [d for d in (obs_max, lab_max) if d is not None]
        return max(candidates) if candidates else None

    # ------------------------------------------------------------------ lab observations & review

    def insert_lab_observations(self, labs: Sequence[LabObservation]) -> int:
        rows = []
        panels: dict[str, tuple[str, datetime, str | None]] = {}
        for item in labs:
            if not math.isfinite(item.value):
                continue
            rep = _utc_ts(item.reported_at)
            lid = (
                item.lab_id
                or hashlib.sha256(
                    f"{item.report_id}|{item.metric_id}|{rep.isoformat()}".encode()
                ).hexdigest()[:24]
            )
            rows.append(
                (
                    lid,
                    item.metric_id,
                    item.panel or "labs",
                    item.report_id,
                    float(item.value),
                    item.unit,
                    item.ref_low,
                    item.ref_high,
                    item.ref_text,
                    item.method,
                    item.flag_raw,
                    item.mapping_confidence,
                    item.extract_confidence,
                    rep,
                )
            )
            panels.setdefault(item.report_id, (item.panel or "labs", rep, item.source_name))
        if not rows:
            return 0
        with self._lock:
            self._conn.execute("BEGIN TRANSACTION")
            try:
                for report_id, (panel_name, rep, src) in panels.items():
                    self._conn.execute(
                        "INSERT OR REPLACE INTO lab_panel (report_id, panel_name, reported_at, source_name) "
                        "VALUES (?, ?, ?, ?)",
                        [report_id, panel_name, rep, src],
                    )
                self._conn.executemany(
                    "INSERT OR REPLACE INTO lab_observation "
                    "(lab_id, metric_id, panel, report_id, value, unit, ref_low, ref_high, "
                    "ref_text, method, flag_raw, mapping_confidence, extract_confidence, reported_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    rows,
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
        return len(rows)

    def lab_series(
        self,
        metric_ids: Sequence[str] | None = None,
        *,
        as_of_day: date | None = None,
    ) -> pd.DataFrame:
        clauses = ["1=1"]
        params: list[Any] = []
        if metric_ids:
            placeholders = ", ".join("?" for _ in metric_ids)
            clauses.append(f"metric_id IN ({placeholders})")
            params.extend(metric_ids)
        sql = (
            "SELECT lab_id, metric_id, panel, report_id, value, unit, ref_low, ref_high, "
            "ref_text, method, flag_raw, reported_at "
            f"FROM lab_observation WHERE {' AND '.join(clauses)} ORDER BY reported_at, metric_id"
        )
        cur = self.cursor()
        try:
            df = cur.execute(sql, params).df()
        finally:
            cur.close()
        if not df.empty:
            df["reported_at"] = pd.to_datetime(df["reported_at"], utc=True)
            if as_of_day is not None:
                cutoff = pd.Timestamp(as_of_day, tzinfo=UTC)
                df = df[df["reported_at"] <= cutoff].reset_index(drop=True)
        return df

    def add_lab_extractions(self, report_id: str, rows: Sequence[dict[str, Any]]) -> list[int]:
        now = _utc_ts()
        inserted_ids: list[int] = []
        with self._lock:
            self._conn.execute("BEGIN TRANSACTION")
            try:
                for row in rows:
                    rid = self._conn.execute(
                        "INSERT INTO lab_review_queue ("
                        "report_id, page, panel, marker_raw, value_raw, unit_raw, source_line, "
                        "metric_id, value_parsed, value_canonical, unit_canonical, "
                        "ref_low, ref_high, ref_text, flag_raw, extract_confidence, "
                        "mapping_confidence, extraction_method, loinc_code, "
                        "suggested_mappings_json, reasons_json, reported_at, status, created_at"
                        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?) "
                        "RETURNING review_id",
                        [
                            report_id,
                            int(row.get("page", 1)),
                            str(row.get("panel") or "labs"),
                            str(row.get("marker_raw") or ""),
                            str(row.get("value_raw") or ""),
                            str(row.get("unit_raw") or ""),
                            str(row.get("source_line") or ""),
                            row.get("metric_id"),
                            row.get("value"),
                            row.get("value_canonical"),
                            row.get("unit"),
                            row.get("ref_low"),
                            row.get("ref_high"),
                            row.get("ref_text"),
                            row.get("flag_raw"),
                            float(row.get("extract_confidence") or 0.0),
                            row.get("mapping_confidence"),
                            str(row.get("extraction_method") or "pymupdf_table"),
                            row.get("loinc_code"),
                            json.dumps(
                                list(row.get("suggested_mappings") or []), ensure_ascii=False
                            ),
                            json.dumps(list(row.get("reasons") or []), ensure_ascii=False),
                            row.get("reported_at"),
                            now,
                        ],
                    ).fetchone()[0]
                    inserted_ids.append(int(rid))
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
        return inserted_ids

    def list_lab_extractions(
        self, *, status: str | None = "pending", ids: Sequence[int] | None = None
    ) -> list[dict[str, Any]]:
        clauses = ["1=1"]
        params: list[Any] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        if ids is not None:
            if not ids:
                return []
            placeholders = ", ".join("?" for _ in ids)
            clauses.append(f"review_id IN ({placeholders})")
            params.extend(int(i) for i in ids)
        sql = (
            "SELECT review_id, report_id, page, panel, marker_raw, value_raw, unit_raw, "
            "source_line, metric_id, value_parsed, value_canonical, unit_canonical, "
            "ref_low, ref_high, ref_text, flag_raw, extract_confidence, mapping_confidence, "
            "extraction_method, loinc_code, suggested_mappings_json, "
            "reasons_json, reported_at, status, "
            "CAST(created_at AT TIME ZONE 'UTC' AS TIMESTAMP), "
            "CAST(resolved_at AT TIME ZONE 'UTC' AS TIMESTAMP) "
            f"FROM lab_review_queue WHERE {' AND '.join(clauses)} ORDER BY review_id"
        )
        cur = self.cursor()
        try:
            rows = cur.execute(sql, params).fetchall()
        finally:
            cur.close()
        out: list[dict[str, Any]] = []
        for r in rows:
            try:
                suggested_mappings = json.loads(r[20] or "[]")
            except json.JSONDecodeError:
                suggested_mappings = []
            try:
                reasons = json.loads(r[21] or "[]")
            except json.JSONDecodeError:
                reasons = []
            out.append(
                {
                    "id": int(r[0]),
                    "report_id": r[1],
                    "page": int(r[2]),
                    "panel": r[3],
                    "marker_raw": r[4],
                    "value_raw": r[5],
                    "unit_raw": r[6],
                    "source_line": r[7],
                    "metric_id": r[8],
                    "value": r[9],
                    "value_canonical": r[10],
                    "unit": r[11],
                    "ref_low": r[12],
                    "ref_high": r[13],
                    "ref_text": r[14],
                    "flag_raw": r[15],
                    "extract_confidence": float(r[16]),
                    "mapping_confidence": r[17],
                    "extraction_method": r[18] or "pymupdf_table",
                    "loinc_code": r[19],
                    "suggested_mappings": suggested_mappings,
                    "reasons": reasons,
                    "reported_at": r[22]
                    if isinstance(r[22], str) or r[22] is None
                    else _utc_ts(r[22]).isoformat(),
                    "status": r[23],
                    "created_at": None if r[24] is None else _utc_ts(r[24]),
                    "resolved_at": None if r[25] is None else _utc_ts(r[25]),
                }
            )
        return out

    def resolve_lab_extractions(self, ids: Sequence[int], status: str) -> int:
        if not ids:
            return 0
        now = _utc_ts()
        placeholders = ", ".join("?" for _ in ids)
        with self._lock:
            self._conn.execute(
                f"UPDATE lab_review_queue SET status = ?, resolved_at = ? "
                f"WHERE review_id IN ({placeholders}) AND status = 'pending'",
                [status, now, *(int(i) for i in ids)],
            )
        return len(ids)

    # ------------------------------------------------------------------ import runs & quarantine

    def has_successful_import(self, source_id: str, input_sha256: str) -> dict[str, Any] | None:
        cur = self.cursor()
        try:
            row = cur.execute(
                "SELECT import_id, input_name, records_total, observations_written, "
                "daily_rows_written, CAST(imported_at AT TIME ZONE 'UTC' AS TIMESTAMP) FROM import_runs "
                "WHERE source_id = ? AND input_sha256 = ? AND status = 'ok' "
                "ORDER BY import_id DESC LIMIT 1",
                [source_id, input_sha256],
            ).fetchone()
        finally:
            cur.close()
        if row is None:
            return None
        return {
            "import_id": int(row[0]),
            "input_name": str(row[1]),
            "records_total": int(row[2]),
            "observations_written": int(row[3]),
            "daily_rows_written": int(row[4]),
            "imported_at": _utc_ts(row[5]),
        }

    def record_import_run(
        self,
        *,
        source_id: str,
        input_name: str,
        input_sha256: str,
        status: str,
        records_total: int,
        observations_written: int,
        daily_rows_written: int,
        skipped_existing: int,
        quarantined: Sequence[dict[str, Any]],
        detail: dict[str, Any] | None = None,
    ) -> int:
        now = _utc_ts()
        q_total = sum(int(item.get("count", 1)) for item in quarantined)
        with self._lock:
            self._conn.execute("BEGIN TRANSACTION")
            try:
                import_id = int(
                    self._conn.execute(
                        "INSERT INTO import_runs ("
                        "source_id, input_name, input_sha256, status, records_total, "
                        "observations_written, daily_rows_written, skipped_existing, "
                        "quarantined_count, detail_json, imported_at"
                        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING import_id",
                        [
                            source_id,
                            input_name,
                            input_sha256,
                            status,
                            int(records_total),
                            int(observations_written),
                            int(daily_rows_written),
                            int(skipped_existing),
                            q_total,
                            json.dumps(detail or {}, sort_keys=True, ensure_ascii=False),
                            now,
                        ],
                    ).fetchone()[0]
                )
                for q in quarantined:
                    self._conn.execute(
                        "INSERT INTO quarantine_items ("
                        "import_id, source_id, reason, source_code, count, "
                        "example_payload_hash, recorded_at"
                        ") VALUES (?, ?, ?, ?, ?, ?, ?)",
                        [
                            import_id,
                            source_id,
                            str(q.get("reason") or "unknown"),
                            str(q.get("source_code") or ""),
                            int(q.get("count") or 1),
                            q.get("example_payload_hash"),
                            now,
                        ],
                    )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
        return import_id

    def list_import_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        cur = self.cursor()
        try:
            rows = cur.execute(
                "SELECT import_id, source_id, input_name, input_sha256, status, "
                "records_total, observations_written, daily_rows_written, skipped_existing, "
                "quarantined_count, CAST(imported_at AT TIME ZONE 'UTC' AS TIMESTAMP) "
                "FROM import_runs ORDER BY import_id DESC LIMIT ?",
                [int(limit)],
            ).fetchall()
        finally:
            cur.close()
        return [
            {
                "import_id": int(r[0]),
                "source_id": str(r[1]),
                "input_name": str(r[2]),
                "input_sha256": str(r[3]),
                "status": str(r[4]),
                "records_total": int(r[5]),
                "observations_written": int(r[6]),
                "daily_rows_written": int(r[7]),
                "skipped_existing": int(r[8]),
                "quarantined_count": int(r[9]),
                "imported_at": _utc_ts(r[10]),
            }
            for r in rows
        ]

    def list_quarantine(self, limit: int = 200) -> list[dict[str, Any]]:
        cur = self.cursor()
        try:
            rows = cur.execute(
                "SELECT qid, import_id, source_id, reason, source_code, count, "
                "example_payload_hash, CAST(recorded_at AT TIME ZONE 'UTC' AS TIMESTAMP) "
                "FROM quarantine_items ORDER BY qid DESC LIMIT ?",
                [int(limit)],
            ).fetchall()
        finally:
            cur.close()
        return [
            {
                "id": int(r[0]),
                "import_id": None if r[1] is None else int(r[1]),
                "source_id": str(r[2]),
                "reason": str(r[3]),
                "source_code": str(r[4]),
                "count": int(r[5]),
                "example_payload_hash": r[6],
                "recorded_at": _utc_ts(r[7]),
            }
            for r in rows
        ]

    # ------------------------------------------------------------------ hash-chained audit log

    def append_audit(
        self,
        event_type: str,
        *,
        actor: str,
        entity: str,
        detail: dict[str, Any] | None = None,
        ts: datetime | None = None,
    ) -> int:
        moment = _utc_ts(ts)
        ts_iso = moment.isoformat()
        detail_json = json.dumps(
            detail or {}, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        with self._lock:
            self._conn.execute("BEGIN TRANSACTION")
            try:
                prev_row = self._conn.execute(
                    "SELECT row_hash FROM audit_log ORDER BY seq DESC LIMIT 1"
                ).fetchone()
                prev_hash = str(prev_row[0]) if prev_row else ("0" * 64)
                seq = int(self._conn.execute("SELECT nextval('seq_audit_seq')").fetchone()[0])
                row_hash = _hash_audit_row(
                    seq=seq,
                    ts_iso=ts_iso,
                    event_type=event_type,
                    actor=actor,
                    entity=entity,
                    detail_json=detail_json,
                    prev_hash=prev_hash,
                )
                self._conn.execute(
                    "INSERT INTO audit_log (seq, ts, event_type, actor, entity, detail, prev_hash, row_hash) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [seq, moment, event_type, actor, entity, detail_json, prev_hash, row_hash],
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
        return seq

    def audit_events(
        self, *, event_type: str | None = None, limit: int = 200
    ) -> list[dict[str, Any]]:
        clauses = ["1=1"]
        params: list[Any] = []
        if event_type:
            clauses.append("event_type = ?")
            params.append(event_type)
        params.append(int(limit))
        cur = self.cursor()
        try:
            rows = cur.execute(
                "SELECT seq, CAST(ts AT TIME ZONE 'UTC' AS TIMESTAMP), event_type, actor, entity, "
                "detail, prev_hash, row_hash "
                f"FROM audit_log WHERE {' AND '.join(clauses)} ORDER BY seq DESC LIMIT ?",
                params,
            ).fetchall()
        finally:
            cur.close()
        out: list[dict[str, Any]] = []
        for r in rows:
            try:
                parsed_detail = json.loads(r[5] or "{}")
            except json.JSONDecodeError:
                parsed_detail = {"_corrupt_detail": str(r[5])}
            out.append(
                {
                    "seq": int(r[0]),
                    "ts": _utc_ts(r[1]),
                    "event_type": str(r[2]),
                    "actor": str(r[3]),
                    "entity": str(r[4]),
                    "detail": parsed_detail,
                    "prev_hash": str(r[6]),
                    "row_hash": str(r[7]),
                }
            )
        return out

    def verify_audit_chain(self) -> AuditVerification:
        # Use the primary connection: a cursor clone cannot see an open transaction's
        # uncommitted rows, which made archive restore verification a no-op.
        with self._lock:
            rows = self._conn.execute(
                "SELECT seq, CAST(ts AT TIME ZONE 'UTC' AS TIMESTAMP), event_type, actor, entity, "
                "detail, prev_hash, row_hash "
                "FROM audit_log ORDER BY seq ASC"
            ).fetchall()
        expected_prev = "0" * 64
        for idx, r in enumerate(rows):
            seq = int(r[0])
            ts_val = (
                _utc_ts(r[1]) if isinstance(r[1], datetime) else datetime.fromisoformat(str(r[1]))
            )
            detail_raw = str(r[5] or "{}")
            try:
                json.loads(detail_raw)
            except json.JSONDecodeError:
                return AuditVerification(
                    ok=False, checked=idx + 1, broken_seq=seq, reason="corrupt detail JSON"
                )
            prev_hash = str(r[6])
            row_hash = str(r[7])
            if prev_hash != expected_prev:
                return AuditVerification(
                    ok=False, checked=idx + 1, broken_seq=seq, reason="prev_hash mismatch"
                )
            expected_row = _hash_audit_row(
                seq=seq,
                ts_iso=ts_val.isoformat(),
                event_type=str(r[2]),
                actor=str(r[3]),
                entity=str(r[4]),
                detail_json=detail_raw,
                prev_hash=prev_hash,
            )
            if row_hash != expected_row:
                return AuditVerification(
                    ok=False, checked=idx + 1, broken_seq=seq, reason="row_hash mismatch"
                )
            expected_prev = row_hash
        return AuditVerification(ok=True, checked=len(rows))

    # ------------------------------------------------------------------ analysis snapshots

    def save_analysis_snapshot(
        self,
        *,
        snapshot_id: str,
        as_of_day: date,
        window_days: int,
        inputs_hash: str,
        packet_json: str,
    ) -> None:
        now = _utc_ts()
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO analysis_snapshot "
                "(snapshot_id, as_of_day, window_days, inputs_hash, created_at, packet_json) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [snapshot_id, as_of_day, int(window_days), inputs_hash, now, packet_json],
            )

    def latest_analysis_snapshot(
        self, *, as_of_day: date | None = None, window_days: int | None = None
    ) -> dict[str, Any] | None:
        clauses = ["1=1"]
        params: list[Any] = []
        if as_of_day is not None:
            clauses.append("as_of_day = ?")
            params.append(as_of_day)
        if window_days is not None:
            clauses.append("window_days = ?")
            params.append(int(window_days))
        cur = self.cursor()
        try:
            row = cur.execute(
                "SELECT snapshot_id, as_of_day, window_days, inputs_hash, "
                "CAST(created_at AT TIME ZONE 'UTC' AS TIMESTAMP), packet_json "
                f"FROM analysis_snapshot WHERE {' AND '.join(clauses)} "
                "ORDER BY created_at DESC LIMIT 1",
                params,
            ).fetchone()
        finally:
            cur.close()
        if row is None:
            return None
        return {
            "snapshot_id": str(row[0]),
            "as_of_day": row[1],
            "window_days": int(row[2]),
            "inputs_hash": str(row[3]),
            "created_at": _utc_ts(row[4]),
            "packet_json": str(row[5]),
        }

    # ------------------------------------------------------------------ digital twin persistence

    def upsert_twin_body_states(
        self,
        rows: Sequence[tuple[date, str, str, str, str, str]],
    ) -> int:
        """Upsert `(day, presentation, inputs_hash, composition_tier, geometry_tier, state_json)`."""
        if not rows:
            return 0
        now = _utc_ts()
        payload = [
            (day, presentation, inputs_hash, comp_tier, geom_tier, state_json, now)
            for day, presentation, inputs_hash, comp_tier, geom_tier, state_json in rows
        ]
        with self._lock:
            self._conn.execute("BEGIN TRANSACTION")
            try:
                self._conn.executemany(
                    "INSERT OR REPLACE INTO twin_body_state "
                    "(day, presentation, inputs_hash, composition_tier, geometry_tier, "
                    "state_json, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    payload,
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
        return len(payload)

    def get_twin_body_states(
        self,
        presentation: str,
        *,
        start_day: date | None = None,
        end_day: date | None = None,
    ) -> list[dict[str, Any]]:
        clauses = ["presentation = ?"]
        params: list[Any] = [presentation]
        if start_day is not None:
            clauses.append("day >= ?")
            params.append(start_day)
        if end_day is not None:
            clauses.append("day <= ?")
            params.append(end_day)
        cur = self.cursor()
        try:
            rows = cur.execute(
                "SELECT day, presentation, inputs_hash, composition_tier, geometry_tier, "
                "state_json, CAST(updated_at AT TIME ZONE 'UTC' AS TIMESTAMP) "
                f"FROM twin_body_state WHERE {' AND '.join(clauses)} ORDER BY day ASC",
                params,
            ).fetchall()
        finally:
            cur.close()
        return [
            {
                "day": r[0],
                "presentation": str(r[1]),
                "inputs_hash": str(r[2]),
                "composition_tier": str(r[3]),
                "geometry_tier": str(r[4]),
                "state": json.loads(str(r[5])),
                "updated_at": _utc_ts(r[6]),
            }
            for r in rows
        ]

    def upsert_twin_solutions(
        self,
        rows: Sequence[
            tuple[
                date,
                str,
                str,
                str,
                str,
                str,
                str,
                str,
                str,
                float,
                int,
                int,
                bool,
            ]
        ],
    ) -> int:
        """Upsert solved Digital Twin parameters and quantized delta metadata."""
        if not rows:
            return 0
        now = _utc_ts()
        payload = [
            (
                day,
                presentation,
                model_version,
                solver_version,
                inputs_hash,
                theta_json,
                achieved_json,
                uncertainty_json,
                delta_key,
                float(delta_scale),
                int(delta_bytes),
                int(vertex_count),
                bool(out_of_envelope),
                now,
            )
            for (
                day,
                presentation,
                model_version,
                solver_version,
                inputs_hash,
                theta_json,
                achieved_json,
                uncertainty_json,
                delta_key,
                delta_scale,
                delta_bytes,
                vertex_count,
                out_of_envelope,
            ) in rows
        ]
        with self._lock:
            self._conn.execute("BEGIN TRANSACTION")
            try:
                self._conn.executemany(
                    "INSERT OR REPLACE INTO twin_solution "
                    "(day, presentation, model_version, solver_version, inputs_hash, "
                    "theta_json, achieved_json, uncertainty_json, delta_key, delta_scale, "
                    "delta_bytes, vertex_count, out_of_envelope, solved_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    payload,
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
        return len(payload)

    def get_twin_solutions(
        self,
        presentation: str,
        *,
        model_version: str,
        solver_version: str,
        start_day: date | None = None,
        end_day: date | None = None,
    ) -> dict[date, dict[str, Any]]:
        clauses = ["presentation = ?", "model_version = ?", "solver_version = ?"]
        params: list[Any] = [presentation, model_version, solver_version]
        if start_day is not None:
            clauses.append("day >= ?")
            params.append(start_day)
        if end_day is not None:
            clauses.append("day <= ?")
            params.append(end_day)
        cur = self.cursor()
        try:
            rows = cur.execute(
                "SELECT day, inputs_hash, theta_json, achieved_json, uncertainty_json, "
                "delta_key, delta_scale, delta_bytes, vertex_count, out_of_envelope, "
                "CAST(solved_at AT TIME ZONE 'UTC' AS TIMESTAMP) "
                f"FROM twin_solution WHERE {' AND '.join(clauses)} ORDER BY day ASC",
                params,
            ).fetchall()
        finally:
            cur.close()
        out: dict[date, dict[str, Any]] = {}
        for r in rows:
            out[r[0]] = {
                "day": r[0],
                "inputs_hash": str(r[1]),
                "theta": json.loads(str(r[2])),
                "achieved": json.loads(str(r[3])),
                "uncertainty": json.loads(str(r[4])),
                "delta_key": str(r[5]),
                "delta_scale": float(r[6]),
                "delta_bytes": int(r[7]),
                "vertex_count": int(r[8]),
                "out_of_envelope": bool(r[9]),
                "solved_at": _utc_ts(r[10]),
            }
        return out

    # ------------------------------------------------------------------ purge

    def get_demo_idempotency(self, key: str) -> dict[str, Any] | None:
        cur = self.cursor()
        try:
            row = cur.execute(
                "SELECT request_hash, status, response_json, operation_id "
                "FROM demo_idempotency WHERE source_id = ? AND input_name = ?",
                ["demo_reset", key],
            ).fetchone()
        finally:
            cur.close()
        if row is None:
            return None
        return {
            "request_hash": str(row[0]),
            "status": str(row[1]),
            "response_json": str(row[2]),
            "operation_id": str(row[3]),
        }

    def save_demo_idempotency(
        self, key: str, request_hash: str, response: dict[str, Any], operation_id: str
    ) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO demo_idempotency "
                "(source_id, input_name, request_hash, status, response_json, operation_id, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    "demo_reset",
                    key,
                    request_hash,
                    "ok",
                    json.dumps(response, ensure_ascii=False),
                    operation_id,
                    _utc_ts(),
                ],
            )

    def purge_all(self) -> dict[str, int]:
        """Delete all user data across every non-reference DuckDB table atomically."""
        deleted: dict[str, int] = {}
        with self._lock:
            self._conn.execute("BEGIN TRANSACTION")
            try:
                for table in USER_DATA_TABLES:
                    count = int(self._conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                    self._conn.execute(f"DELETE FROM {table}")
                    deleted[table] = count
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
        return deleted


__all__ = [
    "AuditVerification",
    "DuckDBStore",
    "LabObservation",
    "Observation",
    "SOURCE_PRECEDENCE",
    "USER_DATA_TABLES",
    "source_rank",
]
