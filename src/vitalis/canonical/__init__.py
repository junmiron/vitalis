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
from .fhir_export import export_fhir_bundle, export_fhir_json
from .portability import (
    MAX_ARCHIVE_UNCOMPRESSED_BYTES,
    PortabilityError,
    export_archive,
    import_archive,
)
from .terminology import TerminologyMatch, map_marker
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
    "TerminologyMatch",
    "UnitError",
    "USER_DATA_TABLES",
    "convert",
    "export_archive",
    "export_fhir_bundle",
    "export_fhir_json",
    "import_archive",
    "load_catalog",
    "map_marker",
    "normalise_marker_name",
    "normalise_unit",
    "source_rank",
    "to_canonical_value",
]
