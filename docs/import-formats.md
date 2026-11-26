# Supported Offline Import Formats

All user data enters Vitalis v2 exclusively through **local files** parsed on-device (`vitalis.importers`). Zero external web requests are made during ingestion.

## Formats

| Source ID | Input Format | Notes & Security Guards |
|---|---|---|
| `apple_export` | Apple Health `export.zip` or `export.xml` | Streaming `lxml.etree` parser (`resolve_entities=False`, DTD/network disabled) aggregating records directly into daily buckets; supports both iOS 16+ string sleep enums and legacy integer sleep values with overlap-safe merging. |
| `google_export` | Google Takeout / Health Connect `.zip`, `.json`, or `.csv` | Local archive extraction with Zip-Slip path traversal checks, uncompressed size limits, and compression-ratio bounds (`validate_zip_archive`). |
| `renpho_csv` | Renpho smart-scale `.csv` | Supports both English (`Date`, `Time`, `Weight(kg)`, ...) and Spanish (`Fecha`, `Hora`, `Peso(kg)`, ...) headers, UTF-8-SIG / Latin-1 decoding, and non-destructive per-day updates (`replace_source_days`). |
| `lab_pdf` | Digital text laboratory `.pdf` | Extracts table/line candidates into `lab_review_queue` with `needs_review = true`. Handles European/US numeric formatting (`1,250` vs `1,25`), preserves panel metadata, and blocks confirmation if units cannot convert cleanly to the canonical metric unit. |
| `fhir_bundle` | Local FHIR R4/R5 Bundle `.json` or `.ndjson` | Resolves standard LOINC codes via `data/loinc-seed.csv` offline. |
| `manual` | Direct UI / API entry | Validated against `data/metrics-catalog.csv` and UCUM unit rules before insertion. |

## Quarantine & Provenance

- Unmapped codes, out-of-bounds malformed entries, and unparseable rows are logged to `quarantine_items` with SHA-256 file provenance in `import_runs` rather than silently discarded or guessed.
- Binary archive extraction enforces `BoundedStream`, `MAX_ARCHIVE_UNCOMPRESSED_BYTES`, entry count limits, and canonical path containment inside temporary workspaces.

## Instant Demo Export Pack

Repository fixture generation (`scripts/seed_demo.py --generate-examples`) builds a `< 200 KB` synthetic multi-source export pack under `examples/synthetic-exports/` containing zero real user data so reviewers can test all importers end-to-end in under 60 seconds.
