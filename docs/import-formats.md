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

`POST /v1/imports/demo` generates a fresh zero-PHI synthetic pack in a temporary directory on every request and imports it through the real Apple, Google, Renpho and lab-pdf importers. The pack covers every importer-mapped body-composition metric and six canonical lab markers (`lab.tc`, `lab.ldl`, `lab.hdl`, `lab.tg`, `lab.hba1c`, `lab.glucose_fasting`). The committed fixtures under `examples/synthetic-exports/` and `scripts/seed_demo.py --generate-examples` remain available for offline test runs; the runtime endpoint no longer reads them.

A reset body of `{reset:true, confirm:"DELETE ALL DATA"}` replaces existing local user data. Include an `Idempotency-Key` header to make retries safe; its records are stored outside `USER_DATA_TABLES` so purge cannot erase them.
