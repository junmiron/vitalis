"""Shared file-import connector protocol, report dataclasses, and hashing helpers."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from vitalis.canonical import Catalog, DuckDBStore


def payload_hash(obj: Any) -> str:
    encoded = json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


@dataclass(slots=True)
class QuarantineEntry:
    reason: str
    source_code: str
    count: int = 1
    example_payload_hash: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "reason": self.reason,
            "source_code": self.source_code,
            "count": int(self.count),
            "example_payload_hash": self.example_payload_hash,
        }


@dataclass(slots=True)
class ImportReport:
    source_id: str
    input_name: str
    input_sha256: str
    records_total: int = 0
    observations_written: int = 0
    daily_rows_written: int = 0
    skipped_existing: int = 0
    skipped_duplicate_file: bool = False
    quarantined: list[QuarantineEntry] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime | None = None

    def summary(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "input_name": self.input_name,
            "input_sha256": self.input_sha256,
            "records_total": self.records_total,
            "observations_written": self.observations_written,
            "daily_rows_written": self.daily_rows_written,
            "skipped_existing": self.skipped_existing,
            "skipped_duplicate_file": self.skipped_duplicate_file,
            "quarantined_count": sum(q.count for q in self.quarantined),
            "quarantined": [q.as_dict() for q in self.quarantined],
            "warnings": list(self.warnings),
        }


@runtime_checkable
class FileImportConnector(Protocol):
    source_id: str
    accepted_extensions: tuple[str, ...]
    max_file_bytes: int

    def import_file(
        self, path: str | Path, store: DuckDBStore, catalog: Catalog
    ) -> ImportReport: ...


__all__ = [
    "FileImportConnector",
    "ImportReport",
    "QuarantineEntry",
    "payload_hash",
]
