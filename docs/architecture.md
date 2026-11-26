# Architecture

Vitalis v2 is an **offline-first, non-medical personal data exploration platform** packaged as a single Python distribution (`src/vitalis/`) paired with a React + TypeScript frontend (`apps/web/`).

## Design Principles

1. **Offline File Exports Only**: Data enters exclusively from local user-exported files (Apple Health XML/ZIP, Google Takeout / Health Connect ZIP/JSON/CSV, Renpho scale CSV, local Lab PDF reports, local FHIR R4/R5 Bundles, or manual entry) and synthetic demo fixtures (`examples/synthetic-exports/`). There are no cloud vendor OAuth flows, webhooks, or external API sync jobs.
2. **Single Embedded DuckDB Store**: All canonical observations, lab panels, import provenance, quarantine items, lab review items, cached analysis snapshots, and SHA-256 hash-chained audit logs live inside a single local DuckDB file (`var/vitalis.duckdb`).
3. **Clean Package Layering**: Backend modules follow a strict acyclic dependency structure verified in CI by AST tests:

```mermaid
flowchart TD
    UI["apps/web (React + Vite)"] -->|HTTP + CSRF| API["vitalis.api (FastAPI routers)"]
    API --> CAN["vitalis.canonical (DuckDBStore + Catalog + Units + Portability)"]
    API --> IMP["vitalis.importers (Apple / Google / Renpho / Lab PDF / FHIR)"]
    API --> ANA["vitalis.analytics (Trends / Changepoints / Correlations / Quality)"]
    API --> REF["vitalis.references (Static Allowlisted YAML Catalog)"]
    API --> LLM["vitalis.llm (Loopback Gateway + Dual-Gate Firewall + Fallback)"]
    IMP --> CAN
    ANA --> CAN
    LLM --> ANA
    LLM --> CAN
    LLM --> REF
```

4. **Strict Layer & Network Boundaries**:
   - `vitalis.analytics` never imports `vitalis.api` or `vitalis.llm`.
   - No module outside `vitalis.llm` may import any HTTP client library (`httpx`, `requests`, `urllib.request`, `aiohttp`).
   - `vitalis.llm` enforces loopback-only inference endpoints (`127.0.0.1`, `localhost`, `::1`).

## Canonical Data Model (`vitalis.canonical`)

- `obs_numeric`: Daily or sub-daily observations stored alongside UCUM canonical units (`to_canonical_value`, `convert`).
- `source_precedence` & `obs_numeric_preferred`: SQL view using `QUALIFY ROW_NUMBER()` per `(metric_id, ts)` so higher-precedence sources (e.g., lab reports or primary wearables) take display priority without discarding raw provenance rows.
- `lab_review_queue` & `lab_observation`: Extracted PDF lab rows remain in `pending` state until explicitly reviewed and confirmed by the user.
- `analysis_snapshot`: Cached `EvidencePacket` JSON snapshots keyed by window and timestamp so repeated dashboard views avoid unnecessary recomputation.
- `audit_log`: Append-only table chaining `prev_hash` -> `row_hash` via SHA-256 for tamper detection (`/v1/audit/verify`).
- `portability.py`: Portable ZIP/Parquet export and atomic restore with Zip-Slip and decompression-ratio guards.
