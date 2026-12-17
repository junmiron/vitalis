# Architecture

Vitalis v2 is an **offline-first, non-medical personal data exploration platform** packaged as a single Python distribution (`src/vitalis/`) paired with a React + TypeScript frontend (`apps/web/`).

## Design Principles

1. **Offline File Exports Only**: Data enters exclusively from local user-exported files (Apple Health XML/ZIP, Google Takeout / Health Connect ZIP/JSON/CSV, Renpho scale CSV, local Lab PDF reports, local FHIR R4/R5 Bundles, or manual entry) and synthetic demo fixtures (`examples/synthetic-exports/`). The demo endpoint regenerates an equivalent zero-PHI pack in a temporary directory on each request instead of relying on the committed files. There are no cloud vendor OAuth flows, webhooks, or external API sync jobs.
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
- `lab_review_queue` & `lab_observation`: Extracted PDF lab rows remain in `pending` state until explicitly reviewed and confirmed by the user. `reported_at` is kept as raw text in the queue and normalized once in Python, so date-only, naive, `Z`, and offset-bearing values are handled consistently.
- `analysis_snapshot`: Cached `EvidencePacket` JSON snapshots keyed by window and timestamp so repeated dashboard views avoid unnecessary recomputation.
- `audit_log`: Append-only table chaining `prev_hash` -> `row_hash` via SHA-256 for tamper detection (`/v1/audit/verify`).
- `demo_idempotency`: Stores reset responses outside `USER_DATA_TABLES` so a purge cannot erase retry state.
- `portability.py`: Portable ZIP/Parquet export and atomic restore with Zip-Slip and decompression-ratio guards.

## Digital Twin (`vitalis.analytics.body_model`)

`GET /v1/analytics/body-model` returns an illustrative body shape timeline. The endpoint deliberately allows `window_days` up to 3650, unlike the other analytics endpoints.

- The endpoint assembles one input vector per recorded UTC day. It reads every source row (`preferred_only=False`), picks the source system with the most body-composition metrics that day, and marks any value taken from a different source as `mixed_source`.
- Missing height is derived from `bmi` and weight, or falls back to the calibration reference; a user-supplied `height_cm` from the Digital Twin shape profile overrides both. Missing fat mass, muscle, BMI and body-fat percentage follow documented fallbacks. Renpho `metabolic.age.years` is read through a separate proxy lookup, never affects source-family selection or coverage, and is marked `estimated` when used. Every derived value appears in the point's `estimated` list. `waist.circumference` is never fabricated.
- `solve_morphs` is pure and deterministic. It scales mass by `(height / reference.height)^3`, splits fat and muscle mass into regional fractions, optionally applies the committed Anny-derived sex/age/hip/tone/chest coefficients from `data/twin-shape-regression.json` and renormalises those fractions to preserve mass, then clamps influences to `[-1, 1]`. A user-supplied profile waist overrides the recorded `waist.circumference` for the twin visualisation only; recorded waist remains the fallback and is never fabricated. Chest is a visual-fit input with no recorded metric and is never stored as a health measurement. Waist drives the separate `waist_taper` target; `waist_taper` clamps to [-1, 1] and saturates within ~`waist_per_unit` cm of `predicted_waist`; `tape_signals` returns (`hip_signal`, `chest_signal`); waist applies via `waist_taper`/`predicted_waist`; `muscle_chest` is removed (no chest muscle morph). Fat influences stay monotonic in recorded fat mass. Hip adds a bounded illustrative offset to `fat_abdomen`, `fat_trunk`, `fat_thigh_*` and `muscle_thigh_*`; a bounded chest signal (measured `chest_reference` chest and `chest_cm_per_unit` from `data/twin-shape-regression.json`, no per-presentation factor) adds a bounded factor on `fat_trunk`; this is a visualisation choice, not a measurement. Any clamp sets `model_approximate`. If the regression file is missing or invalid, the base calibration is used unchanged.
- `GET /v1/analytics/body-model?preset=study|studio&presentation=masculine|feminine` also accepts optional `height_cm`, `sex`, `age_years`, `hip_cm`, `waist_cm` and `chest_cm` from the local shape profile. The resolved presentation is `presentation`, kept in sync with `sex`. It selects one of four calibrated meshes: procedural MIT Study and MakeHuman CC0 Studio, each in masculine and feminine presentations. Calibration files are `data/twin-calibration-<preset>-<presentation>.json`; the legacy `twin_calibration_path` remains a deprecated masculine Study alias. Each file is loaded independently into `AppState.twin_calibrations`; a missing file yields a preset/presentation-specific 503.
- `scripts/build_twin_asset_blender.py` regenerates the Studio variants offline from the MakeHuman basemesh with Blender and MPFB2. It bakes gender targets (female/male verified before baking), captures eye sockets before helper removal, fits MakeHuman Community pack garments (male swim trunks, female shorts and top), embeds a locally generated tintable skin albedo, sculpts conservative pectorals, uses continuous regional morph weights and transfers all 14 morph targets onto garments by nearest-surface interpolation. Studio eyes are layered sclera/iris/pupil meshes; only the iris material is tinted. `scripts/build_twin_hair_blender.py` generates separate CC0 hair01 overlay GLBs (short/long) with the same 14 morphs. `scripts/build_twin_asset.py` generates the Study variants with NumPy only, as body-and-eyes meshes with no clothing or hair, rotated so the face points at the default camera. `scripts/calibrate_twin_glb.py` measures each calibration table from the body mesh. None runs in CI. Studio regeneration needs locally extracted asset packs passed as `--assets-dir`; packs are resolved by filename, so no pack is committed to the repository.
- `src/vitalis/analytics/body_targets.py` and `scripts/twin_models/` are build-time-only layers for model-neutral fitting targets, measurement definitions and swappable adapters. The Anny adapter uses a local `ANNY_CACHE_DIR`; optional SMPL-X, STAR and SUPR adapters require user-supplied model files and licence acknowledgement, and neither their weights nor derived GLBs are committed or published. `scripts/evaluate_twin_models.py` reports fit error, volume consistency, monotonic sweeps, temporal stability and a blind visual manifest. `scripts/check_anny_studio_feasibility.py` records whether direct garment correspondence is possible or whether Anny deltas must be mapped onto the MPFB shell via `transfer_morphs()`; it selects the transfer route (14,517 Studio vertices versus 19,158 Anny vertices, mean mapping error under 1.2% of height). `scripts/build_anny_studio_deltas.py` and `scripts/build_anny_studio_candidate.py` produce the candidate and front/side/rear approval renders. The committed Studio GLBs now carry Anny-derived morphs on the MPFB shell after visual approval; the shell, eyes, garments, hair and skin remain MPFB-derived.
- The frontend selects `body-<preset>-<presentation>.glb` from the resolved presentation, uses a Three.js renderer with a request-generation guard, and stores preset, presentation, optional shape profile and appearance in `vitalis.twin` in `localStorage`. It is never added to archive exports or sent to the LLM.
- `POST /v1/imports/demo` always generates a fresh zero-PHI pack in a temporary directory. A body of `{reset:true, confirm:"DELETE ALL DATA"}` purges local user data before loading; an `Idempotency-Key` makes retry safe and its records live outside `USER_DATA_TABLES` so purge cannot erase them. An operation lock serializes concurrent demo/reset runs.

Regional splits and morph deltas are fixed visualisation heuristics, not measurements. The twin is not a medical image, diagnosis or health assessment. `lab_observation` rows are outside the v1 input set.

See [docs/digital-twin-status.md](digital-twin-status.md) for the full completed + pending Digital Twin status list.
