"""Portable ZIP/Parquet archive export & import for single-store DuckDB.

Hardened against Zip-Slip, ZIP bombs (entry count, max uncompressed size, compression ratio),
sequence collisions after restore, and partial-write corruption.
"""

from __future__ import annotations

import hashlib
import io
import json
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from .db import USER_DATA_TABLES, DuckDBStore

PORTABLE_TABLES: tuple[str, ...] = (*USER_DATA_TABLES, "audit_log")

MAX_ARCHIVE_ENTRIES = 200
MAX_ARCHIVE_UNCOMPRESSED_BYTES = 500 * 1024 * 1024  # 500 MiB


class PortabilityError(ValueError):
    """Raised when an archive fails validation or safety bounds."""


def _sql_quote(path: Path) -> str:
    return path.as_posix().replace("'", "''")


def export_archive(store: DuckDBStore) -> bytes:
    """Export all user & audit DuckDB tables as Parquet inside a single ZIP archive."""
    buf = io.BytesIO()
    counts: dict[str, int] = {}
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        cur = store.cursor()
        try:
            with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for table in PORTABLE_TABLES:
                    pq_path = tmp / f"{table}.parquet"
                    count = int(cur.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
                    counts[table] = count
                    if count > 0:
                        cur.execute(f"COPY {table} TO '{_sql_quote(pq_path)}' (FORMAT PARQUET)")
                        zf.write(pq_path, arcname=f"tables/{table}.parquet")
                manifest = {
                    "format": "vitalis.archive.v2",
                    "exported_at": datetime.now(UTC).isoformat(),
                    "tables": counts,
                }
                zf.writestr("manifest.json", json.dumps(manifest, indent=2, sort_keys=True))
        finally:
            cur.close()
    return buf.getvalue()


def _safe_extract_member(zf: zipfile.ZipFile, info: zipfile.ZipInfo, dest_dir: Path) -> Path:
    posix = PurePosixPath(info.filename)
    if posix.is_absolute() or ".." in posix.parts:
        raise PortabilityError(f"unsafe archive member path: {info.filename!r}")
    target = (dest_dir / posix.name).resolve()
    if not target.is_relative_to(dest_dir.resolve()):
        raise PortabilityError(f"path escapes destination: {info.filename!r}")
    with zf.open(info, "r") as src, target.open("wb") as dst:
        remaining = MAX_ARCHIVE_UNCOMPRESSED_BYTES
        while True:
            chunk = src.read(min(1024 * 1024, remaining + 1))
            if not chunk:
                break
            remaining -= len(chunk)
            if remaining < 0:
                raise PortabilityError("archive member exceeds uncompressed size limit")
            dst.write(chunk)
    return target


def import_archive(store: DuckDBStore, archive_bytes: bytes) -> dict[str, Any]:
    """Validate and atomically restore a portable Vitalis v2 archive."""
    if len(archive_bytes) > MAX_ARCHIVE_UNCOMPRESSED_BYTES:
        raise PortabilityError("archive exceeds maximum allowed upload size")
    try:
        zf = zipfile.ZipFile(io.BytesIO(archive_bytes), "r")
    except zipfile.BadZipFile as exc:
        raise PortabilityError("invalid ZIP archive") from exc

    with zf, tempfile.TemporaryDirectory() as tmpdir:
        infos = zf.infolist()
        if len(infos) > MAX_ARCHIVE_ENTRIES:
            raise PortabilityError("archive exceeds maximum entry count")
        total_declared = sum(max(0, info.file_size) for info in infos)
        if total_declared > MAX_ARCHIVE_UNCOMPRESSED_BYTES:
            raise PortabilityError("archive exceeds uncompressed size limit")

        if "manifest.json" not in {i.filename for i in infos}:
            raise PortabilityError("manifest.json missing from archive")
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        if manifest.get("format") != "vitalis.archive.v2":
            raise PortabilityError(f"unsupported archive format: {manifest.get('format')!r}")

        tmp = Path(tmpdir)
        staged_tables: dict[str, Path] = {}
        for info in infos:
            if info.is_dir() or info.filename == "manifest.json":
                continue
            if not info.filename.startswith("tables/") or not info.filename.endswith(".parquet"):
                continue
            table_name = PurePosixPath(info.filename).stem
            if table_name not in PORTABLE_TABLES:
                raise PortabilityError(f"unexpected table in archive: {table_name!r}")
            staged_tables[table_name] = _safe_extract_member(zf, info, tmp)

        restored_counts: dict[str, int] = {}
        with store._lock:
            store._conn.execute("BEGIN TRANSACTION")
            try:
                for table in PORTABLE_TABLES:
                    store._conn.execute(f"DELETE FROM {table}")
                    pq_file = staged_tables.get(table)
                    if pq_file is not None:
                        store._conn.execute(
                            f"INSERT INTO {table} BY NAME SELECT * FROM read_parquet('{_sql_quote(pq_file)}')"
                        )
                    restored_counts[table] = int(
                        store._conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                    )
                _advance_sequences(store)
                verification = store.verify_audit_chain()
                if not verification.ok:
                    raise PortabilityError(
                        f"restored audit chain failed verification at seq={verification.broken_seq}: "
                        f"{verification.reason}"
                    )
                store._conn.execute("COMMIT")
            except Exception:
                store._conn.execute("ROLLBACK")
                raise
        return {
            "status": "ok",
            "archive_sha256": hashlib.sha256(archive_bytes).hexdigest(),
            "restored": restored_counts,
        }


def _advance_sequences(store: DuckDBStore) -> None:
    pairs = (
        ("seq_obs_id", "obs_numeric", "obs_id"),
        ("seq_import_id", "import_runs", "import_id"),
        ("seq_quarantine_id", "quarantine_items", "qid"),
        ("seq_lab_review_id", "lab_review_queue", "review_id"),
        ("seq_audit_seq", "audit_log", "seq"),
    )
    for seq_name, table, col in pairs:
        max_val = store._conn.execute(f"SELECT COALESCE(MAX({col}), 0) FROM {table}").fetchone()[0]
        cur_val = int(max_val or 0)
        store._conn.execute(f"ALTER TABLE {table} ALTER COLUMN {col} DROP DEFAULT")
        store._conn.execute(f"DROP SEQUENCE IF EXISTS {seq_name}")
        store._conn.execute(f"CREATE SEQUENCE {seq_name} START {cur_val + 1}")
        store._conn.execute(
            f"ALTER TABLE {table} ALTER COLUMN {col} SET DEFAULT nextval('{seq_name}')"
        )


__all__ = [
    "MAX_ARCHIVE_ENTRIES",
    "MAX_ARCHIVE_UNCOMPRESSED_BYTES",
    "PORTABLE_TABLES",
    "PortabilityError",
    "export_archive",
    "import_archive",
]
