"""Canonical data layer: catalogue, units, single DuckDB store, and portability."""

from .catalog import Catalog, CatalogError, Metric, load_catalog, normalise_marker_name
from .db import (
    SOURCE_PRECEDENCE,
    USER_DATA_TABLES,
    AuditVerification,
    DuckDBStore,
    LabObservation,
    Observation,
    source_rank,
)
from .portability import (
    MAX_ARCHIVE_UNCOMPRESSED_BYTES,
    PortabilityError,
    export_archive,
    import_archive,
)
from .units import UnitError, convert, normalise_unit, to_canonical_value

__all__ = [
    "AuditVerification",
    "Catalog",
    "CatalogError",
    "DuckDBStore",
    "LabObservation",
    "MAX_ARCHIVE_UNCOMPRESSED_BYTES",
    "Metric",
    "Observation",
    "PortabilityError",
    "SOURCE_PRECEDENCE",
    "UnitError",
    "USER_DATA_TABLES",
    "convert",
    "export_archive",
    "import_archive",
    "load_catalog",
    "normalise_marker_name",
    "normalise_unit",
    "source_rank",
    "to_canonical_value",
]
