# Architecture Decision Log (v2)

## ADR-001: Single Embedded DuckDB Store
- **Decision**: Consolidate all time-series observations, lab review queues, catalog metadata, cached analysis snapshots, and audit trails into one DuckDB file (`vitalis.duckdb`).
- **Rationale**: Eliminates dual-database sync bugs, enables analytical window functions (`QUALIFY ROW_NUMBER()` for source precedence), and supports portable Parquet/ZIP export without external DB infrastructure.

## ADR-002: Single Python Package with Enforced Layering
- **Decision**: Unify backend code under `src/vitalis/` (`canonical`, `importers`, `analytics`, `references`, `llm`, `api`) and verify module boundaries with AST unit tests.
- **Rationale**: Keeps statistical pipelines pure (`vitalis.analytics` cannot import `api` or `llm`) and isolates optional HTTP loopback code strictly inside `vitalis.llm`.

## ADR-003: Offline File Exports Only (Zero Cloud Connectors)
- **Decision**: Accept user data solely through local file exports, manual entry, and synthetic fixtures; forbid outbound network APIs outside loopback LLM calls.
- **Rationale**: Protects user privacy, guarantees reproducibility without vendor API keys or OAuth tokens, and lets anyone evaluate the full stack offline in under 60 seconds.

## ADR-004: Dual-Gate Compliance Firewall & Optional Loopback LLM
- **Decision**: Support conversational multi-turn Q&A via an optional loopback OpenAI-compatible server wrapped in Gate 1 intent screening, PII scrubbing, tool-grounded `ScopedEvidenceLedger` number verification (Gate 2), and deterministic fallback.
- **Rationale**: Enables natural-language exploration of recorded trends and correlations while preventing hallucinations, fabricated numbers, causal claims, or medical advice.

## ADR-005: Mandatory Lab Review Queue & Static Reference Catalog
- **Decision**: Route extracted PDF lab values through an explicit pending review table (`lab_review_queue`) with unit compatibility checks, and serve educational links exclusively from `data/educational-references.yaml`.
- **Rationale**: PDF table OCR/text parsing is inherently error-prone; requiring human review plus static allowlisted educational URLs ensures data fidelity and strict non-medical boundaries.

## ADR-006: Two Digital Twin Presets with Per-Preset Calibration
- **Decision**: Ship a procedural MIT mesh for Study and a MakeHuman-derived CC0 mesh for Studio, each with its own calibration file and 14 shared morph names. The legacy single calibration path remains a deprecated Study alias.
- **Rationale**: Geometry-derived coefficients are mesh-specific; equal height and morph names do not make one calibration valid for two meshes. Per-preset calibration keeps morph influences meaningful and lets the two presets differ visually.

## ADR-007: Fresh Demo Packs and Idempotent Reset
- **Decision**: Generate the demo export pack in a temporary directory on each request. A confirmed reset purges user data under an operation lock, with retry records kept outside `USER_DATA_TABLES`.
- **Rationale**: Committed fixtures can drift from the generator; generating at request time exercises the current metric mapping. Idempotency protects a destructive operation from network retries.

## ADR-008: User-Selected Body Presentation
- **Decision**: Offer masculine and feminine Digital Twin presentations as a visual profile choice, with four calibrated assets and no inference from health data.
- **Rationale**: Different body geometries need their own morph calibration; presentation is a user preference, not a clinical classification. Per-presentation assets keep the distinction explicit and safe.

## ADR-009: Offline Inverse-Fitted Digital Twin with Canonical Base GLB + Per-Date Vertex Deltas
- **Decision**: Keep the redesigned Anny-based Digital Twin engine inside Vitalis's offline-first embedded DuckDB and single-package (`src/vitalis/`) architecture (offline file imports only; optional local solver extra `vitalis[twin]` with lightweight/precomputed fallback for the static DuckDB-WASM demo), and deliver timelines via **one canonical Base GLB + quantized `Int16` per-date vertex deltas** rather than per-date baked GLBs.
- **Rationale**: Preserves Vitalis's offline and privacy invariants (ADR-001 to ADR-003) and is backed by the local 3-model male comparison experiment (`1.18 MB` total for Base + 9 deltas vs. `4.26 MB` for 9 baked GLBs; `2.20–6.30 ms` continuous vertex LERP + live normal-displacement diff heatmap vs. `13.90–78.90 ms` discrete GLB swap; eliminates the `10/14` morph saturation observed in the existing 14-morph Studio model at `104 kg`).

