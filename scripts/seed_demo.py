"""Seed zero-PHI synthetic portfolio demo data and optional export pack files.

Usage:
    python scripts/seed_demo.py --generate-examples
    python scripts/seed_demo.py --db var/vitalis.duckdb
"""

from __future__ import annotations

import argparse
from pathlib import Path

from vitalis.analytics import build_synthetic_export_pack, run_analysis
from vitalis.canonical import DuckDBStore, LabObservation, load_catalog
from vitalis.importers import (
    AppleExportImporter,
    GoogleExportImporter,
    RenphoCsvImporter,
    extract_lab_report,
)


def seed_database(
    *,
    db_path: Path = Path("var/vitalis.duckdb"),
    catalog_path: Path = Path("data/metrics-catalog.csv"),
    examples_dir: Path = Path("examples/synthetic-exports"),
    generate_examples: bool = False,
) -> dict[str, int]:
    catalog = load_catalog(catalog_path)
    if generate_examples or not (examples_dir / "apple_health_export.zip").is_file():
        files = build_synthetic_export_pack(examples_dir, catalog=catalog)
    else:
        files = {
            "apple_export": examples_dir / "apple_health_export.zip",
            "google_export": examples_dir / "google_takeout_health.zip",
            "renpho_csv": examples_dir / "renpho_scale.csv",
            "lab_pdf": examples_dir / "sample_lab_panel.pdf",
        }

    with DuckDBStore(db_path) as store:
        store.sync_catalog(catalog)
        apple_rep = AppleExportImporter().import_file(files["apple_export"], store, catalog)
        google_rep = GoogleExportImporter().import_file(files["google_export"], store, catalog)
        renpho_rep = RenphoCsvImporter().import_file(files["renpho_csv"], store, catalog)

        pdf_bytes = files["lab_pdf"].read_bytes()
        extraction = extract_lab_report(pdf_bytes, catalog)
        confirmed = [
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
        lab_written = store.insert_lab_observations(confirmed)
        analysis = run_analysis(store, catalog, window_days=90, persist=True)
        return {
            "apple_daily_rows": apple_rep.daily_rows_written,
            "google_daily_rows": google_rep.daily_rows_written,
            "renpho_daily_rows": renpho_rep.daily_rows_written,
            "lab_rows": lab_written,
            "metrics_analyzed": analysis.summary()["metrics_analyzed"],
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path("var/vitalis.duckdb"))
    parser.add_argument("--examples-dir", type=Path, default=Path("examples/synthetic-exports"))
    parser.add_argument("--generate-examples", action="store_true")
    args = parser.parse_args(argv)
    summary = seed_database(
        db_path=args.db,
        examples_dir=args.examples_dir,
        generate_examples=args.generate_examples,
    )
    print(f"Seeded {args.db}: {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
