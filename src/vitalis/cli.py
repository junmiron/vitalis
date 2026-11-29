"""CLI entrypoints for Vitalis v2."""

from __future__ import annotations

from pathlib import Path

from vitalis.analytics import build_synthetic_export_pack, run_analysis
from vitalis.canonical import DuckDBStore, LabObservation, load_catalog
from vitalis.importers import (
    AppleExportImporter,
    GoogleExportImporter,
    RenphoCsvImporter,
    extract_lab_report,
)


def seed_demo_cli() -> None:
    catalog = load_catalog(Path("data/metrics-catalog.csv"))
    files = build_synthetic_export_pack(Path("examples/synthetic-exports"), catalog=catalog)
    with DuckDBStore(Path("var/vitalis.duckdb")) as store:
        store.sync_catalog(catalog)
        AppleExportImporter().import_file(files["apple_export"], store, catalog)
        GoogleExportImporter().import_file(files["google_export"], store, catalog)
        RenphoCsvImporter().import_file(files["renpho_csv"], store, catalog)
        extraction = extract_lab_report(files["lab_pdf"].read_bytes(), catalog)
        labs = [
            LabObservation(
                metric_id=c.metric_id,
                panel=c.panel,
                report_id=extraction.report_id,
                value=float(c.value_canonical),
                unit=str(c.unit),
                ref_low=c.ref_low,
                ref_high=c.ref_high,
                ref_text=c.ref_text,
                reported_at=extraction.reported_at,
            )
            for c in extraction.candidates
            if c.metric_id and c.value_canonical is not None and c.unit
        ]
        store.insert_lab_observations(labs)
        run_analysis(store, catalog, window_days=90, persist=True)
