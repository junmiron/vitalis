"""Hardened offline file-export importers (zero network/cloud services)."""

from .apple_export import AppleExportImporter, ExportParseError
from .fhir_bundle import FhirBundleFileError, FhirBundleFileImporter
from .garmin_export import GarminExportError, GarminExportImporter
from .google_export import GoogleExportError, GoogleExportImporter
from .guards import IngestionSecurityError, sha256_file
from .lab_pdf import LabCandidate, LabExtraction, LabPdfError, extract_lab_report
from .lab_qc import LabQcIssue, LabQcResult, apply_lab_qc
from .lab_vision import LabVisionExtractor, RawVisionRow
from .protocol import FileImportConnector, ImportReport, QuarantineEntry
from .renpho_csv import RenphoCsvError, RenphoCsvImporter

IMPORTER_REGISTRY: dict[str, FileImportConnector] = {
    "apple_export": AppleExportImporter(),
    "google_export": GoogleExportImporter(),
    "garmin_export": GarminExportImporter(),
    "renpho_csv": RenphoCsvImporter(),
    "fhir_bundle": FhirBundleFileImporter(),
}

__all__ = [
    "AppleExportImporter",
    "ExportParseError",
    "FhirBundleFileError",
    "FhirBundleFileImporter",
    "FileImportConnector",
    "GarminExportError",
    "GarminExportImporter",
    "GoogleExportError",
    "GoogleExportImporter",
    "IMPORTER_REGISTRY",
    "ImportReport",
    "IngestionSecurityError",
    "LabCandidate",
    "LabExtraction",
    "LabPdfError",
    "LabQcIssue",
    "LabQcResult",
    "LabVisionExtractor",
    "QuarantineEntry",
    "RawVisionRow",
    "RenphoCsvError",
    "RenphoCsvImporter",
    "apply_lab_qc",
    "extract_lab_report",
    "sha256_file",
]
