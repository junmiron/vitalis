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
