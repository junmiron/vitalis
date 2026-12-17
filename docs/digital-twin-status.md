
## Digital Twin status

Synthetic, offline, read-only educational/research model. **Not a medical device.** Correlation is not causation. No clinical accuracy or diagnosis claims. `regional splits`/`morph deltas` are fixed visualisation heuristics.

### Completed (verified by `ruff check`, `ruff format --check`, `scripts/security_review.py`, `scripts/gen_api_types.py --check`, `pytest -q`, `scripts/evaluate_twin_models.py` EGM `pass`, `npm run typecheck`, `npm run build`)

- **14-morph model** `ALL_MORPH_NAMES`: 7 `fat_*` + 5 `muscle_*` + `waist_taper` + `hip_taper`. **`muscle_chest` removed.** No chest muscle morph. Committed `body-studio/study` + `hair` GLBs carry all 14 in exact order; `tests/test_twin_assets.py`.
- **Anchor semantics** `anchor_fat_mass`: fixed precedence (body-fat % → weight − lean → calibration fallback), clamped `(0, weight)`, `TwinPoint.inputs` verbatim. Measured weight/percentage override for morph solving only.
- **Age dampening** `age_offset`: `tanh`, anchor 30y, band 10y, ceiling 1.5; bounded, monotonic, 0 at anchor; tapers unaffected.
- **`hip_taper`** direct clamp `(hip/scale − hip_reference_cm)/hip_cm_per_unit`, clamped; needs `hip_cm>0`; no `waist_cm` requirement; `waist_taper` not moved by hip.
- **`waist_taper`** direct clamp `(waist/scale − predicted_waist)/waist_per_unit`, clamped `[-1,1]`. `waist_cm` user-override visualisation only; recorded fallback; never fabricated. **`waist_signal` removed**; `tape_signals` returns `(hip_signal, chest_signal)`.
- **`hip_signal`/`chest_signal`** bounded [-1,1]; need `hip_cm`/`chest_cm > 0`; **no `waist_cm` requirement**. `hip_signal`→`fat_abdomen`/`fat_trunk` + `fat_thigh_*`/`muscle_thigh_*`. `hip_reference_cm`, `hip_cm_per_unit`.
- **Chest** visual-fit only; never stored health measurement. `chest_signal`→`fat_trunk` `1 + TAPE_SIGNAL_GAIN*chest_signal`, clamp `[0.2, TAPE_FACTOR_CEILING]`. `chest_reference` **measured chest** (Anny 0.67 band; masc 80.762 / fem 133.5069); `chest_cm_per_unit=15.0`; **`chest_reference_factor` removed**; no `fat_chest`. `muscle_chest` removed.
- **Regression** `data/twin-shape-regression.json` regenerated via `scripts/build_twin_anny_fit.py` (Anny 0.6.2, `ANNY_CACHE_DIR`); `hip_reference_cm`/`hip_cm_per_unit` (`hip-scale-horiz-incr` sweep); `chest_reference`/`chest_cm_per_unit`; provenance. `ShapeCoefficients`.
- **Calibration** `load_twin_calibration`: all 14 shape keys + `muscle_fractions` (5) sum 1.0; `hip_taper` `shape`/`kg=0`; `calibrate_twin_glb.py` `name.endswith("_taper")→shape`; `hip_taper` `waist_cm_per_unit` measured; `waist_per_unit`. `twin-calibration-studio-feminine.json` restored + measured.
- **Build reproducibility** `build_twin_asset.py` (Study, byte-identical), `build_twin_asset_blender.py` (Blender+MPFB, 14), `build_twin_hair_blender.py`, `calibrate_twin_glb.py`, `build_twin_anny_fit.py`, `build_anny_studio_deltas.py` (`hip-scale-horiz-incr`, `hip_taper` byte-identical), `build_anny_studio_candidate.py`. Anny build-time only; no runtime PyTorch/Anny model files. Scratch `var/tools`.
- **Demo reproducibility** `scripts/build_vercel_demo.py`: `ORDER BY ALL`, `uv.lock` ignored, `source_precedence.parquet` deterministic, preserve research-preview staged answers, `assistant.json`. `tests/test_vercel_demo.py`.
- **Research-preview** `/v1/assistant`, `research_preview`, `ResearchPreviewPayload`, `preview_notice`, `RESEARCH_PREVIEW_NOTICES`, `compliance_audit`, `RESEARCH_PREVIEW_NOTICE_VERSION=1.0`; offline demo `setResearchPreview`, `research_preview_enabled`, `keyFor` mode, `window_days=90`, synthetic `rpStarter1-3`, standard + research.
- **EGM** `scripts/evaluate_twin_models.py` `gate.pass` (not part of `solve_morphs`; evaluates `AnnyAdapter`); `calibrate_twin_glb.py`.
- **Docs** `muscle_chest`, `waist_signal`, `chest_reference_factor`, `waist_taper`, `hip_taper`, `chest_reference`, `muscle_chest`, `muscle_fractions`, `ORDER BY ALL`, `uv.lock`, `var/`.
- **Geometry acceptance** `tests/test_body_model_geometry.py`, `tests/test_twin_assets.py`, `tests/test_vercel_demo.py`, `tests/test_body_model*.py`.

### Pending / open (not done; not claimed)

- **`chest_cm_per_unit=15.0`** not measured (no reproducible Anny chest sweep; `torso-scale-horiz-incr` sign-flips; `measure-bust-circ-incr` moves waist/hip); **`fat_chest` not added**; **no rendered-image/visual verification**; **no numeric sweep on feminine `chest_reference`**. Feminine Anny `chest` band = 133.5069 (unreliable). `chest_reference=waist_reference_cm` fallback. `muscle_chest` absent.
- **`waist_taper` saturation**: `_clamp(±1)`; small `waist_per_unit` (Studio -0.612/-0.9327 vs Study -4.3192); saturates ~1cm; not re-measured.
- **Calibration consistency**: 4 `twin-calibration*.json` differ: studio-feminine renormalized muscle `0.375/0.09375/0.09375/0.21875/0.21875` + measured kg; other 3 `0.5/0.1/0.1/0.2/0.1` + hand-tuned kg; `muscle_global`/arm/thigh hand-tuned studio-masculine. `waist_per_unit`/`waist_cm_per_unit` per preset. Not re-numbered.
- **`presentation`** param retained on `solve_morphs`/`build_point` but **no longer affects output** (`chest_reference_factor` removed; `subject.sex` selects regression); `presentation` default masculine; `sex ?? presentation`. Not removed.
- **`waist_reference_cm`** still passed; chest fallback only.
- **Research vs standard-only**: research mode enabled in demo (explicit request) but conflicts project "standard-mode only"; no server-side consent; canned-only offline; in-memory; `window_days=90`; `notStagedResponse` standard. **`AGENTS.md` not edited.** `build_vercel_demo.py` emits standard + preserves research, cannot generate research offline; regen not re-run offline.
- **Reproducibility**: `build_vercel_demo.py` not re-run offline; `ORDER BY ALL` verified synthetic-only; `EGM` = `evaluate_twin_models.py`; `uv.lock` ignored + not committed; `var/` ignored; `dist-demo/` not committed; `source_precedence.parquet`; `uv.lock` not removed.
- **EGM acronym** not a code symbol; no formal EGM review-loop implemented.
- **Not medical/clinical**; `evaluate_twin_models` evaluates `AnnyAdapter` not `solve_morphs`.

### Next-generation design (confirmed)

- **Design & plan**: [digital-twin-engine-design-and-plan.md](digital-twin-engine-design-and-plan.md) (v2.0) and `ADR-009` in [adr-log.md](adr-log.md).
- **Confirmed architecture**: Engine stays inside Vitalis's offline-first embedded DuckDB (`src/vitalis/`) + optional local solver (`vitalis[twin]`) architecture with offline file imports only (zero cloud connectors/OAuth) and lightweight/precomputed fallback for the static DuckDB-WASM demo.
- **Confirmed timeline mesh delivery**: **Canonical Base GLB + quantized `Int16` per-date vertex deltas** over per-date baked GLBs. Backed by the local 3-model male comparison (`var/twin-compare-experiment/`): `1.18 MB` total for Base + 9 deltas vs. `4.26 MB` for 9 baked GLBs; `2.20–6.30 ms` continuous vertex LERP + client-side normal-displacement diff heatmap vs. `13.90–78.90 ms` discrete GLB swap; avoids the `10/14` morph clamping observed on the existing 14-morph Studio solver at `104 kg`.
- **Phase 1 visual gates identified**: Canonical Anny Base GLB must include welded smooth vertex normals, sRGB-matched skin shading, and precomputed garment/hair surface attachment so visual quality matches or beats the existing Studio twin.

