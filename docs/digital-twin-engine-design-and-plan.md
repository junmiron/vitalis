# Digital Twin Body Engine: Design Document and Implementation Plan

Version 2.0 (revised) | 11 December 2026 | Status: architecture confirmed for Phase 0/1

## 1. Summary

The Digital Twin renders an illustrative 3D body that tracks a person's recorded body composition over time. This application is an educational, research, and portfolio project—it is **not** a medical device, does not make clinical claims, and does not claim anatomical exactness.

This document specifies the redesigned Digital Twin engine built on Anny (NAVER LABS Europe, Apache 2.0). It stays strictly inside **Vitalis's offline-first embedded DuckDB, single-package (`src/vitalis/`), and optional local solver (`vitalis[twin]`) architecture** (`AGENTS.md`): all data enters exclusively via local file exports or synthetic fixtures (zero outbound cloud APIs, zero vendor OAuth), and the core analytics, charts, and lightweight/precomputed demo paths work without PyTorch installed.

It replaces the current 14-morph linear heuristic (`src/vitalis/analytics/body_model.py`) with an inverse-problem design: estimate a consistent physical `BodyState` with provenance and uncertainty from locally imported data, optimize Anny body parameters to match physical targets (height, watertight mass-volume balance, and torso/limb-isolated circumferences), and deliver timeline visuals using **one canonical Base GLB + quantized `Int16` per-date vertex deltas** (confirmed by our 3-model comparison experiment).

**Goals**

- G1. A visually credible body that responds sensibly to height, weight, circumferences, and scale-reported composition without early slider saturation.
- G2. Distinct, user-selected masculine and feminine morphology (chest versus breast, fat distribution priors) with no inference from health data.
- G3. Graceful behavior when composition or circumference data is partial or missing, with explicit imputation and uncertainty labeling.
- G4. Sport and health platform data ingested exclusively via **offline file exports** (Apple Health XML/ZIP, Google Takeout / Health Connect ZIP/JSON/CSV, Garmin FIT/CSV/JSON exports, Renpho and vendor scale CSVs, local FHIR R4/R5 Bundles).
- G5. A model-agnostic core (`ModelAdapter`) so other body models (MHR, others) can be added without rewriting estimation or data logic.
- G6. A version 2 path to improve the twin from local photos, video, and LiDAR mesh files.
- G7. **Canonical Base GLB + quantized `Int16` per-date vertex deltas** for smooth 60 fps timeline scrubbing, client-side diff heatmaps, compact local caching, and parity with the static Vercel DuckDB-WASM demo.

**Non-goals**

- Medical-grade accuracy, diagnosis, risk scoring, or clinical claims.
- Cloud vendor OAuth, live health-platform cloud connectors, or outbound network scraping.
- Internal organ simulation (optional skeleton or anatomy overlay is a later item).
- Use of SMPL-family models (SMPL, SMPL-X, STAR, SUPR non-commercial assets excluded from shipping builds by decision).

## 2. Requirements

| ID | Requirement |
| --- | --- |
| R1 | Baseline profile: user-selected presentation/sex, age, height (cm), weight (kg), waist, hips, chest. Optional: neck, thigh, upper arm, underbust, and bust. |
| R2 | Distinct masculine and feminine morphology, including chest versus breast. |
| R3 | Use composition metrics when available: weight, BMI, body fat %, fat-free mass, subcutaneous fat, visceral fat, body water, skeletal muscle, total muscle mass, bone mass, protein, BMR. |
| R4 | Any composition or circumference metric may be missing; the system degrades gracefully and flags imputed values. |
| R5 | Sport and body-composition metrics (`vo2max.est`, `mvpa.minutes`, workouts, scale composition) ingested exclusively via **offline file exports** (Apple Health, Google Takeout / Health Connect, Garmin export, vendor CSV). |
| R6 | Licenses compatible with the product; evaluate alternatives to Anny; SMPL-family non-commercial assets excluded from shipped builds. |
| R7 | Version 2: improve the twin from locally imported photos, video, and LiDAR files. |
| R8 | Timeline: view, scrub smoothly, and compare the twin across dates with difference heatmaps. |
| R9 | Honest presentation: illustrative estimates, uncertainty bands, no medical claims. |
| R10 | Offline-first embedded DuckDB persistence, optional local solver extra (`vitalis[twin]`), and graceful fallback for lightweight local installs and static DuckDB-WASM demo builds. |

## 3. Diagnosis of the Current System (Grounded Repo Audit)

Auditing the current Vitalis codebase (`src/vitalis/analytics/body_model.py`, `src/vitalis/api/routers/analytics.py`, `scripts/twin_models/`, `docs/digital-twin-status.md`) and running a local 3-model male timeline comparison (`var/twin-compare-experiment/`) established the concrete issues to solve:

1. **Runtime does not run Anny—and the 14-morph linear solver saturates early**:
   - `src/vitalis/analytics/body_model.py` solves 14 linear morph weights (`ALL_MORPH_NAMES`) on MPFB2 Studio meshes whose deltas were transferred once from Anny 0.6.2.
   - In our 9-date male fixture (`104.0 kg`, `109.0 cm` waist down to `77.0 kg`, `81.0 cm` waist), **10 of 14 morphs clamp at `±1.0`** at `104 kg` (`model_approximate = true`), and `waist_taper` remains saturated at `1.000` even at `77 kg` (`81 cm` waist) because Studio's `waist_per_unit` is very small (`-0.612` / `-0.9327 cm`, saturating at ~1 cm).
2. **Naive plane slicing wraps arms and legs together**:
   - `scripts/twin_models/measurements.py` slices with `|x| < 0.30` and takes a single 2D convex hull. At chest height (`0.67`), this wraps the torso and inner arms together (producing the documented unreliable `133.5 cm` feminine `chest_reference`); at thigh height, it wraps both thighs together; and in A-pose, horizontal slices cut angled upper arms obliquely.
3. **Metabolic age leaks into chronological age**:
   - `src/vitalis/api/routers/analytics.py` currently falls back to Renpho `metabolic.age.years` when `age_years` is absent. Proprietary vendor metabolic age is display-only and must never drive body-shape estimation.
4. **Evaluation harness tests only self-recovery**:
   - `scripts/evaluate_twin_models.py` evaluates `AnnyAdapter` on 2 synthetic Anny samples fitting its own outputs ("inverse crime"), with no out-of-distribution stress tests, self-intersection checks, or runtime `solve_morphs` parity.
5. **Existing assets and conventions to preserve**:
   - `scripts/twin_models/anny_adapter.py` already uses `anny.Anny(topology=..., local_changes="all")` (not the deprecated `create_fullbody_model`).
   - `src/vitalis/analytics/body_targets.py` already defines a model-neutral `BodyTargets` container.
   - `data/metrics-catalog.csv` already registers canonical IDs for `body.water.pct`, `body.water_mass.kg`, `body.subcutaneous_fat.pct`, `body.protein_mass.kg`, `body.protein.pct`, `bone.mass.kg`, `bmr`, `vo2max.est`, and `mvpa.minutes`.
   - Note on Anny local changes: Anny exposes `local_changes` in `[-1, 1]` and requires regularization + smooth normals + garment/hair handling so solved meshes remain visually cohesive.

Phase 0 audit formalizes the rule register across `body_model.py`, `analytics.py`, and `scripts/twin_models/` (tagging each rule as physical/keep, model-specific/drop, or unknown/test) and locks a 30-body reference suite.

## 4. Architecture

The entire pipeline lives inside Vitalis's single Python package (`src/vitalis/`), single embedded DuckDB store (`var/vitalis.duckdb`), and React + Three.js frontend (`apps/web/`).

```
Sources: Local Profile UI | Offline File Exports (Apple Health XML/ZIP, Google Takeout /
         Health Connect ZIP/JSON/CSV, Garmin FIT/CSV/JSON, Renpho/vendor CSV, FHIR JSON) | Manual
   |
   v
[1 Ingestion + Normalization]   vitalis.importers -> canonical Observation rows in DuckDB
   |
   v
[2 BodyState Estimator]         vitalis.analytics -> imputation, mass balance, Kalman/RTS, sport prior
   |                            output: BodyState (values + sd + provenance + C/G tiers)
   v
[3 Target Builder]              vitalis.analytics -> height, watertight volume, circumferences, regional splits
   |
   v
[4 Shape Solver]                optional local extra `vitalis[twin]` (CPU/GPU, local ANNY_CACHE_DIR)
   |                            uses [5 ModelAdapter] -> Anny 0.6.2 now, MHR/others later
   v                            (lightweight/precomputed fallback when `vitalis[twin]` absent or static demo)
[6 Twin Store]                  DuckDB (`twin_body_state`, `twin_solution`) + local delta cache (`var/twin-cache/`)
   |
   v
[7 Mesh Service + Renderer]     FastAPI + Three.js: 1 Canonical Base GLB (smooth welded normals + garments/hair)
                                + quantized Int16 per-date vertex deltas -> 60fps scrub, diff heatmap, uncertainty UI
```

| Module | Package / Location | Responsibility |
| --- | --- | --- |
| Ingestion | `vitalis.importers` | Parse local exports, convert UCUM units, deduplicate, preserve raw source and timestamp. |
| Estimator | `vitalis.analytics` | Produce consistent `BodyState` with `sd`, provenance, and decoupled `C`/`G` tiers. |
| Target Builder | `vitalis.analytics` | Convert `BodyState` into model-neutral physical targets (`BodyTargets`). |
| Shape Solver | `vitalis.twin` / `vitalis[twin]` | Optimize model parameters against targets; compute Laplace posterior covariance. |
| ModelAdapter | `vitalis.twin.adapters` | Isolate all model-specific code (Anny parameters, vertex masks, edge-loops, skeleton, GLB export). |
| Twin Store | `vitalis.canonical` + `var/twin-cache/` | Persist `BodyState` and solved parameters in DuckDB; cache quantized `Int16` vertex deltas locally. |
| Mesh Service & Renderer | `vitalis.api` + `apps/web` | Serve canonical base GLB + compact per-date delta buffers; interpolate, shade, and render heatmaps/uncertainty. |

**Strict Layering & Offline Rules (`AGENTS.md`)**:
- `vitalis.analytics` must never import `vitalis.api` or `vitalis.llm`.
- No module outside `vitalis.llm` may import HTTP client libraries (`httpx`, `requests`, `urllib.request`, `aiohttp`).
- Modules 1–3 (`importers`, `estimator`, `target builder`) must not import `anny`, `torch`, or any model-specific parameter names. Anny parameter names exist strictly inside the Anny adapter.
- Core Vitalis installs without PyTorch/Anny (`vitalis[twin]` is an optional local extra); when absent (or in the static Vercel DuckDB-WASM demo), the API/demo serves precomputed deltas or falls back cleanly to the existing morph/study path.

## 5. Data Model & Decoupled Tiers

Every value carries provenance. The estimator never returns a bare number.

```
Observation (canonical DuckDB `obs_numeric` + provenance):
  metric_id, value, ucum_unit, ts_utc, local_tz
  source_system: profile | apple_export | google_export | garmin_export | renpho_csv | fhir_bundle | manual | synthetic
  device_id: model/vendor string if known
  quality: measured | device_estimate | derived | imputed

BodyState (per date):
  presentation_selected, sex_physiology, age_years, height_cm, mass_kg
  fat_mass_kg, ffm_kg, total_muscle_kg, skeletal_muscle_kg, water_kg, bone_kg
  visceral_rating, subcutaneous_pct
  circumferences: waist, hip, chest, neck, thigh, upper_arm, bust, underbust
  segmental: trunk / arms / legs fat and lean (optional)
  athletic_index (0..1, internal prior only), vo2max_est, weekly_activity_minutes
  each field: value, sd (uncertainty), source_system, quality
```

**Muscle definition separation**: Smart scales and health exports report three distinct quantities that differ by 10–15 kg: **fat-free mass (`ffm_kg`)**, **total muscle mass (`total_muscle_kg`)**, and **skeletal muscle mass (`skeletal_muscle_kg`)**. All three are stored separately in `BodyState` rather than collapsed into one ambiguous `muscle_kg` field; when only one is available, conversions carry explicit conversion `sd`.

**Decoupled Orthogonal Data Tiers**: A single linear tier ladder unfairly downgrades a smart-scale user (who has weight, body fat %, muscle, water, and visceral data, but no tape circumferences) back to Tier 0. Instead, `BodyState` tracks two independent axes:

| Axis | Tier | Inputs Available | Solver Behavior |
| --- | --- | --- | --- |
| **Composition** | `C0` | Weight + height/BMI only | Population body-fat/lean prior for sex, age, BMI; wider `sd`. |
| | `C1` | `C0` + body fat % or FFM | Watertight volume target via tissue density; fat vs. lean resolved. |
| | `C2` | `C1` + skeletal/total muscle, water, bone, visceral, subcutaneous | Multi-compartment density refinement, hydration state, muscularity, abdominal depth prior. |
| | `C3` | `C2` + segmental trunk/arms/legs | Direct regional fat and lean constraints. |
| **Geometry Anchor** | `G0` | Height only (typical smart-scale user) | Shape driven by volume + correlated population prior + optional `C2`/`C3` signals. |
| | `G1` | `G0` + tape circumferences (waist, hip, chest, optional limbs) | Anchors regional circumferences directly; overrides prior means. |
| | `G2` | `G1` or `G0` + local 3D/photo/LiDAR scan (v2) | Person-specific shape anchor; later composition changes apply deltas. |

The UI surfaces both tiers clearly (e.g., `C2 · G0` for a smart-scale user without tape measurements) and flags imputed fields.

## 6. Offline Ingestion & Normalization

### 6.1 Local File Export Providers (Zero Cloud APIs)

| Provider (Offline Export) | Body & Sport Metrics Available | Notes |
| --- | --- | --- |
| Local Profile UI | Presentation, sex physiology, age, height, visual-fit circumferences | Saved locally (never added to clinical archives unless entered as manual observations); guided measurement instructions. |
| Apple Health Export (XML/ZIP) | Body mass, height, BMI, body fat %, lean body mass, waist, basal energy, VO2 max, workouts | Already supported in `vitalis.importers.apple_export`; expand type mappings for `lean_body_mass`, `waist`, `workouts`. |
| Google Takeout / Health Connect (ZIP/JSON/CSV) | Weight, height, body fat %, lean body mass, bone mass, body water mass, BMR, VO2 max, exercise sessions | Already supported in `vitalis.importers.google_export`; expand JSON/CSV mappers. Note: no native visceral/subcutaneous/protein types in Health Connect. |
| Garmin Export (FIT/CSV/JSON) | Body composition (Garmin Index weight, fat %, water %, skeletal muscle, bone), activities, VO2 max | **Offline user-exported files only** (no Garmin Health API business license or OAuth sync needed). |
| Renpho & Vendor Scale CSV/JSON | Full scale metric set (weight, fat %, skeletal/total muscle, water, bone, visceral, subcutaneous, protein, BMR, metabolic age) | `renpho_csv.py` already implemented; extend configurable vendor CSV profiles. |
| Local FHIR R4/R5 Bundles & Manual | Observations in canonical LOINC/UCUM units | Already supported in `fhir_bundle.py` and manual entry endpoints. |

### 6.2 Normalization Rules

- Canonical units via `vitalis.canonical.units`: `kg`, `cm`, percent `0..100`, timestamps stored in UTC with local offset/zone preserved for time-of-day protocol checks.
- Vendor-specific scales are mapped in the importer adapter:
  - Distinguish `body.lean.kg` (FFM), `body.total_muscle.kg`, and `body.muscle.kg` (skeletal muscle mass) explicitly.
  - `body.visceral.fat` is stored as a unitless vendor-dependent index with device provenance.
  - `metabolic.age.years` is **display-only** and must never be used as a fallback for chronological `age_years`.
- Record `device_id` (model/vendor) with every composition reading so the Kalman filter applies device-appropriate measurement noise.
- Deduplicate by `(metric_id, ts, source_system)` using DuckDB `source_precedence` when sources conflict, while keeping raw provenance rows intact.
- Flag readings taken outside normal protocol (unusual time of day, post-workout) when timestamps permit.

## 7. Estimation Layer (`vitalis.analytics`)

### 7.1 Imputation (Non-Circular)

Missing composition values are filled in deterministic order:
1. Direct algebraic derivation from other measured metrics on the same device and day (e.g., `fat_mass = weight * body_fat_pct / 100`).
2. Versioned, published anthropometric equations—benchmark in Phase 1:
   - Body fat % (when absent): **Relative Fat Mass (RFM)** or **U.S. Navy circumference equations** (when waist/neck/hip exist).
   - FFM: **Boer** or **Janmahasatian** equations.
   - Skeletal muscle mass: **Lee et al.** anthropometric prediction equations.
3. Population priors conditioned on `(sex_physiology, age_years, bmi)`.

**No imputation circularity**: Never impute a missing circumference (e.g., waist from BMI/demographics) and feed that imputed value into the Shape Solver as a circumference target—that double-counts the BMI prior and fights real composition changes. Imputed circumferences may be displayed as labeled estimates (`quality = imputed`, large `sd`) or omitted from the solver target list ($\sigma \to \infty$) so the solver's own correlated prior governs unobserved geometry.

### 7.2 Mass Balance, Multi-Compartment Density, and Watertight Volume

- Constraint: $\text{mass} = \text{fat\_mass} + \text{ffm}$. When both `body_fat_pct` and `lean_mass_kg` are reported and disagree beyond tolerance, trust the higher-precedence measurement and flag the discrepancy.
- Sanity checks: flag or quarantine physiologically implausible readings (`skeletal_muscle > ffm`, `water_mass > ffm`, `fat_mass <= 0` or `>= mass`).
- **Target volume with stature/sex-scaled gas offset**:
  $$V_{\text{target}} = \frac{m_{\text{fat}}}{0.90} + \frac{m_{\text{ffm}}}{1.10} + V_{\text{gas}}(\text{height}, \text{sex}) \quad (\text{liters})$$
  A single fixed constant for lung + GI gas ignores ~1.5–3.0 L variation across stature and sex (2–4% of body volume, equal to the entire 3% validation tolerance). Scale $V_{\text{gas}}$ using a standard predicted Functional Residual Capacity (FRC) + small GI gas term, and refine FFM density in tier `C2`/`C3` when total body water and bone mineral mass are available (3/4-compartment density model).

### 7.3 Continuous-Time Temporal Filtering & Hydration State

Daily scale readings are noisy and hydration-sensitive, and weigh-ins occur at irregular intervals ($\Delta t$ days).

- **Continuous-time state space**: Track state $x_t = [\text{fat\_mass}_t,\ \text{dry\_ffm}_t,\ h_t]^T$, where $h_t$ is a fast mean-reverting transient hydration offset ($\text{mass}_t = \text{fat\_mass}_t + \text{dry\_ffm}_t + h_t$).
- **Irregular time steps**: Scale process noise covariance by elapsed time, $Q(\Delta t) = q \cdot \Delta t$, so multi-week gaps naturally allow greater true tissue change while day-to-day noise is smoothed.
- **Hydration decoupling**: When BIA total body water is present, treat it as an observation of $\text{dry\_ffm}_t + h_t$ (or $h_t$ deviation) so transient water swings are absorbed into $h_t$ rather than distorting fat mass or dry FFM.
- **RTS backward smoother for historical timelines**: Use a Rauch-Tung-Striebel (RTS) backward smoother when computing historical timeline points (eliminating forward-filter lag on past dates), while keeping the causal forward-filtered estimate for the latest "today" point. Surface both filtered and raw series in the UI.

### 7.4 Sport Prior (`AGENTS.md` Compliant)

No validated universal mapping exists from VO2max or exercise minutes to exact 3D body shape, so sport metrics never override measured composition or circumferences.

- Define an internal prior-conditioning scalar `athletic_index` in `[0, 1]` from `vo2max.est` (age/sex norms) and `mvpa.minutes` / workout volume. Keep it strictly internal as a prior parameter—never expose it as a clinical, risk, or fitness "score" (`AGENTS.md`).
- When composition is missing (`C0`), `athletic_index` applies a small, capped shift to the prior mean for muscularity and leanness, and the UI flags those assumptions clearly.
- Any UI text referencing sport and body-composition trends must report descriptive statistical associations only, never causal claims ("training caused X").

## 8. Shape Solver (`vitalis[twin]`)

### 8.1 Parameters

Anny exposes continuous phenotype parameters in `0..1` (`gender`, `age`, `muscle`, `weight`, `height`, `proportions`, `cupsize`, `firmness`, and ethnicity sliders) plus local change parameters in `-1..1`.

- **Ethnicity sliders are frozen**: Biometric targets must **never** optimize or shift ethnicity parameters. Keep them fixed at neutral (or an explicit user-selected appearance choice).
- Optimize a compact vector $\theta$ of active phenotype parameters (`weight`, `muscle`, `height`, `proportions`, plus `cupsize`/`firmness` when feminine presentation is selected) and a small curated subset of regularized local changes (e.g., `stomach-tone-incr`, `hip-scale-horiz-incr`, arm/thigh regional controls)—never all local changes unconstrained.
- **Out-of-envelope stature fallback**: If a user's `height_cm` lies outside Anny's native `height in [0, 1]` envelope, clamp native height at the boundary, apply exact uniform post-scaling (`target_height / achieved_height`), and mark `out_of_envelope = true` in solution metadata.

### 8.2 Landmarks, Part-Masked Measurements, and Watertight Volume

Fixing the flaws identified in §3 requires three concrete geometry upgrades on the canonical Anny topology:

1. **Part-segmented vertex masks + bone-axis-orthogonal limb slicing**:
   - Predefine vertex masks on the canonical topology for `torso`, `left_upper_arm`, `right_upper_arm`, `left_thigh`, `right_thigh`, and `neck` (or split `mesh_plane` slice loops into connected 2D components and select the central torso loop for `waist`/`hip`/`chest`, as validated in `var/twin-compare-experiment/`).
   - For `upper_arm` and `thigh`, orient the slicing plane **orthogonal to the local bone vector** from Anny's skeleton joints so A-pose angles do not inflate limb circumferences.
2. **Watertight body-shell volume proxy**:
   - Exclude internal sub-meshes (eyes, teeth, tongue) and close eye/mouth openings with fixed canonical cap triangles so signed volume via the divergence theorem,
     $$V = \frac{1}{6} \sum_{f} \mathbf{v}_{f,0} \cdot (\mathbf{v}_{f,1} \times \mathbf{v}_{f,2}),$$
     is strictly watertight and artifact-free.
3. **Solver-measurement consistency (no non-differentiable L-BFGS mismatch)**:
   - Choose one mathematically consistent pair:
     - **Path A (Recommended for v1 — Verified in Experiment)**: Bounded Trust-Region Reflective (`scipy.optimize.least_squares(..., method="trf")`) over torso/limb-isolated 2D convex-hull slice measurements and watertight volume. In our local CPU benchmark, 9 warm-started dates converged in **1.3–2.6 s/date** (`6–9` function evaluations per date) with waist matching targets within `0.1–2.5 cm`.
     - **Path B (PyTorch GPU/CPU differentiable)**: Predefine canonical **vertex edge-loops** for each girth (calibrated once against tape/convex-hull offsets) plus PyTorch divergence-theorem volume so gradients flow end-to-end cleanly into L-BFGS-B or projected Adam without convex-hull active-set discontinuities.

| Measurement | Definition |
| --- | --- |
| Height | Floor (`y_min`) to vertex (`y_max`) in neutral A-pose. |
| Waist | Torso-isolated loop at midpoint between lowest rib and iliac crest (protocol shown in UI). |
| Hip | Torso/pelvis-isolated maximum circumference around buttocks. |
| Chest / Bust / Underbust | Torso-isolated band at nipple line (`~0.72` height on neutral male avoids arm-pit flare) and inframammary fold. |
| Neck, Thigh, Upper Arm | Part-masked, bone-axis-orthogonal slice perimeter. |
| Sagittal Abdominal Depth | Front-to-back landmark span at the waist plane (visceral proxy). |

### 8.3 Targets & Loss Function

`Target Builder` emits for each date: height, watertight volume (§7.2), any measured circumferences (`G1`), and regional fat/lean fractions (`C3`). Imputed circumferences are omitted from targets.

```
L(theta) = sum over targets k of ((m_k(theta) - t_k) / sigma_k)^2
         + w_prior * (theta - mu)^T * Sigma_prior^(-1) * (theta - mu)
         + w_local * || local_changes ||^2
         + w_time(dt) * || theta - theta_prev ||^2
```

Key improvements over v1:
- **Correlated Mahalanobis prior**: `(theta - mu)^T Sigma_prior^-1 (theta - mu)` captures joint covariance across `weight`, `muscle`, and `proportions`, preventing unrealistic parameter cancellations that diagonal priors allow.
- **Time-gap-scaled temporal smoothing**: $w_{\text{time}}(\Delta t) = w_0 \exp(-\Delta t / \tau)$ (e.g., $\tau = 14\text{ days}$) so a 1-day gap smooths jitter while a 90-day gap does not drag real body changes backward.
- **Box constraints instead of stiff barriers**: Enforce `[0, 1]` and `[-1, 1]` parameter ranges directly via box constraints (`trf` / L-BFGS-B) or smooth sigmoid/tanh reparameterization.
- **Posterior uncertainty (Laplace approximation)**: At convergence $\hat{\theta}$, estimate parameter covariance $\Sigma_\theta \approx (J^T W J + \Sigma_{\text{prior}}^{-1})^{-1}$ from the final Jacobian $J$ (instantaneous for 6–15 parameters), providing per-circumference $\pm 1\sigma$ intervals and uncertainty ghost modes for the UI.

### 8.4 Time Series & Sex/Presentation Handling

- Solve dates chronologically, warm-starting from $\hat{\theta}_{t-1}$.
- Trigger batch re-solve when `solver_version` or `model_version` increments, keyed by `(inputs_hash, solver_version, model_version)`.
- Separate **physiology sex** (used for estimation equations and density/FRC priors) from **visual presentation** (`masculine` / `feminine` selected explicitly by the user in `vitalis.twin` profile; never inferred from health data, per `ADR-008`). Keep nipple-related blendshapes disabled by default.

### 8.5 Visceral and Subcutaneous Fat

- Anny lacks a direct visceral-fat slider.
- **v1**: Drive sagittal abdominal depth through bounded regularization of `stomach-tone-incr` and waist target residuals; keep vendor `body.visceral.fat` as a soft prior shift only when waist is absent, clearly labeled as an illustrative estimate.
- **v1.5**: Author a dedicated visceral-abdomen morph in Blender/MPFB only after verifying exact vertex correspondence between the MPFB edit mesh and Anny's `makehuman`/`anny` topology.

### 8.6 Performance & Local Environment Notes

- **Pre-provisioned caches**: Set `ANNY_CACHE_DIR` (pre-cached Anny `.safetensors` models) and a writable workspace/app-local `WARP_CACHE_PATH` (critical on Windows, where NVIDIA Warp's default AppContainer cache path can fail with `WinError 5: Access is denied` during `warp_skinning` compilation).
- **Python alignment**: Match `pyproject.toml` (`>=3.12,<3.14`); pin `anny==0.6.2`, `torch`, and `trimesh` in the optional `vitalis[twin]` extra.
- **Measured CPU budget**: Under `trf` with cached Warp kernels, single-date CPU solve runs in **1.3–2.6 seconds** (~14.6 s for a 9-month timeline).

## 9. Model Abstraction and Alternatives

```python
class ModelAdapter(Protocol):
    version: str

    def param_spec(self) -> list[ParamSpec]: ...
    def prior_mean_and_cov(
        self, sex: str, age: float, bmi: float
    ) -> tuple[np.ndarray, np.ndarray]: ...
    def generate(self, theta: np.ndarray, pose: str = "neutral") -> Mesh: ...
    def measure(self, vertices: np.ndarray, faces: np.ndarray) -> dict[str, float]: ...
    def export_base_glb(self, out_path: Path, lod: str = "standard") -> BaseMeshManifest: ...
```

| Model | License (Re-verify at Release) | Role | Notes |
| --- | --- | --- | --- |
| Anny (`0.6.2`) | Apache 2.0 code; MakeHuman-derived data CC0 | Primary (v1) | Semantic parameters, differentiable, WHO-calibrated. Shape space is artist-defined; requires priors, regularization, smooth normals, and garment attachment. |
| MHR (Meta) | Apache 2.0 | Second adapter (Phase 4) | Scan-based identity space (45 unlabeled identity + 204 pose params). Needs a regressor trained on an audited anthropometric dataset (e.g., ANSUR II or synthetic Anny↔MHR cross-fits) to map scalar measurements to identity PCA. |
| SOMA-X (NVIDIA) | Apache 2.0; optional backends keep own licenses | Interop / retargeting eval | Maps Anny, MHR, and others onto a shared topology/skeleton. Pin versions. |
| SAM 3D Body | SAM License (gated weights) | Optional v2 image path | Outputs MHR parameters; review commercial/distribution license terms before adopting. |
| SMPL / SMPL-X / STAR / SUPR | Non-commercial | Excluded from shipped builds | Excluded by decision. |

## 10. Confirmed Rendering Pipeline (Base GLB + Vertex Deltas) & Realism Levers

Based on the side-by-side 3-model comparison experiment (`var/twin-compare-experiment/`), **Canonical Base GLB + Quantized `Int16` Per-Date Vertex Deltas** is confirmed over per-date baked GLBs and the legacy 14-morph Studio pipeline.

### Empirical Benchmark Summary (9-Date Male Fixture, `104 kg -> 77 kg`)

| Approach | Total 9-Date Payload | Per-Frame / Swap Cost | Day 0 (`104 kg`, `109 cm` waist) | Day 8 (`77 kg`, `81 cm` waist) | Timeline Behavior |
| --- | --- | --- | --- | --- | --- |
| **1. Existing Studio (14 morphs)** | `4.94 MB` (body + hair) | `0.00–0.10 ms` | `10 / 14` morphs clamped (`waist_taper = 1.0`) | `4 / 14` morphs clamped (`waist_taper = 1.0`) | Continuous, saturates on heavier bodies |
| **2. Canonical Base GLB + `Int16` Deltas (Confirmed)** | **`1.18 MB`** (`495.8 KB` base + `9 × 80.6 KB`) | **`2.20–6.30 ms`** | Waist `109.12 cm`, Vol `100.5 L` | Waist `83.50 cm`, Vol `73.58 L` | **Continuous 60 fps LERP + live Day-0 diff heatmap** |
| **3. Per-Date Baked GLBs** | `4.26 MB` (`9 × ~484.1 KB`) | `13.90–78.90 ms` (GLB parse) | Waist `109.12 cm`, Vol `100.5 L` | Waist `83.50 cm`, Vol `73.58 L` | Discrete snap per date |

### Required Phase 1B Rendering Upgrades (Observed Directly in Experiment)

1. **Welded Smooth Normals & sRGB Material Parity**: Raw `trimesh` exports in the experiment produced faceted flat shading (`13,750` un-welded vertices) and linear/sRGB color mismatch on the PBR skin factor. The canonical `anny-base.glb` builder must compute smooth welded vertex normals, preserve clean UV seams, and match `TwinScene.tsx`'s tintable PBR skin swatch pipeline.
2. **Precomputed Garment & Hair Attachment**: Anny outputs a nude, hairless mesh. To pass Phase 1's visual bar against the existing clothed Studio twin, precompute **barycentric surface attachment weights** (or skinning transfer) from the canonical Anny base topology to neutral CC0/CC-BY underwear/swimwear and hair overlays at build time so runtime `Int16` vertex deltas deform clothing and hair alongside the body automatically.
3. **Deterministic Vertex Order**: Verify reloaded GLB vertex order via `cKDTree` permutation mapping at export time (our experiment verified `5.96e-08 m` alignment).
4. **Uncertainty & Diff Heatmaps**:
   - **Diff heatmap**: Computed client-side in Three.js at zero extra server payload via signed displacement along base vertex normals (`(pos_t - pos_ref) · n_base`).
   - **Confidence ghost / intervals**: Driven by the solver's Laplace covariance $\Sigma_\theta$, rendering $\pm 1\sigma$ circumference ranges and an optional translucent uncertainty shell.

## 11. Version 2: Local Photos, Video, and LiDAR Import

Principle: **One good local capture anchors person-specific shape; later offline scale imports drive deltas.**

- **Offline-only capture ingestion**: Users import local photos/video or a local iOS LiDAR `.obj`/`.glb`/`.usdz` scan file directly into Vitalis (no cloud upload).
- **Scoped v2.0 primary path**: Ship **one primary reconstruction path first** (either multi-view A-pose silhouettes + height scale, or local LiDAR mesh import) behind a `ReconstructionProvider` interface before adding gated ML models like SAM 3D Body.
- **Fit & personal calibration**: Optimize Anny parameters against the local reconstruction; store per-user prior offsets between scale-only predictions and scan-derived measurements.
- **Cleanup**: Discard raw photos/videos immediately after extracting anonymized measurements/parameters unless the user explicitly opts in to local encrypted retention.

## 12. Validation and Evaluation Harness

Upgrade `scripts/evaluate_twin_models.py` in Phase 1A so every change is gated in CI:

| Test | Method | Proposed Target |
| --- | --- | --- |
| Circumference accuracy | Duplicate manual tape readings on volunteers (recording inter/intra-rater variance) vs. mesh | Mean abs error `<= 2.0 cm` at `G1` |
| Height accuracy | Input vs. mesh | Within `0.5 cm` |
| Mass–volume consistency | Mesh watertight volume vs. scaled-FRC density model | Within `3%` |
| Out-of-distribution stress suite | Synthetic extremes (tall/lean, short/high-BMI, high-muscle/low-BF, older central adiposity, apple/pear) | `0` self-intersections (arm–torso, inner thigh), `0` inverted normals, `>= 98%` convergence |
| Monotonic sweeps | Vary fat mass or weight alone across full range | Zero reversals; smooth bounded waist response |
| Temporal stability | Perturb inputs within per-device BIA noise | Mesh displacement below visual threshold |
| Latency & determinism | Fixed CPU benchmark (`warm` & `cold` cache) | `< 3.0 s` per date on CPU; deterministic outputs |
| Blind visual rating | Side-by-side comparison (`>= 20` raters) with **matched lighting, clothing, and hair** (geometry-only vs. full-render split) | New engine matches or beats legacy Studio |
| Golden regression | Fixed set of 30 reference bodies | Alerts on `solver_version` or `model_version` changes |

## 13. Privacy, Security, and Positioning

- **GDPR Article 9 & Biometric Identifiability**: Body measurements, composition logs, and photos constitute special-category health data. Furthermore, **untextured 3D body meshes can remain personally identifiable** even without faces or textures. All data remains local in `var/vitalis.duckdb` / `var/twin-cache/`, with explicit export (`portability.py`) and purge/deletion flows (`DELETE ALL DATA` reset lock).
- **Non-medical guardrails (`AGENTS.md`)**: Present the twin strictly as an illustrative educational visualization. Never diagnose, predict risk, classify healthy/unhealthy, or recommend treatments/diets/exercise. Allow users to hide numeric overlays or the 3D mesh.
- **License hygiene**: Audit `THIRD_PARTY` / `LICENSES.md` in CI; exclude non-commercial SMPL assets and gated weights from shipped artifacts.

## 14. Technology and Deployment (Vitalis Architecture)

| Layer | Specification |
| --- | --- |
| Runtime & Packaging | Python `>=3.12,<3.14` (`pyproject.toml`), single `src/vitalis/` distribution; optional local extra `vitalis[twin]` (`torch`, `anny==0.6.2`, `trimesh`, `scipy`) |
| Storage | Embedded **DuckDB** (`var/vitalis.duckdb`) for `obs_numeric`, `twin_body_state`, `twin_solution`; local cache (`var/twin-cache/`) for quantized `Int16` delta buffers |
| API | Existing FastAPI app (`vitalis.api.routers.analytics` / `twins`), JSON request bodies, `ETag` keyed on `(inputs_hash, solver_version, model_version)` |
| Frontend & Demo | React + Three.js (`three` `0.187.0`); static Vercel demo (`apps/web/src/demo/`) bundles precomputed deltas/morphs and DuckDB-WASM with zero runtime PyTorch |
| Local Caches | `ANNY_CACHE_DIR` + `WARP_CACHE_PATH` under `var/tools/` for local solver execution |

**API Sketch**:
- `POST /v1/twins/solve` — JSON body `{date_from, date_to, presentation, idempotency_key}`; solves missing dates locally (when `vitalis[twin]` is available) and returns job/solution summary.
- `GET /v1/twins/base-mesh?presentation=masculine|feminine` — returns the canonical smooth-normal Base GLB (with garments/hair).
- `GET /v1/twins/timeline?window_days=...&presentation=...` — returns `BodyState` series, `C`/`G` tiers, imputed flags, Laplace uncertainty intervals, and delta metadata (`delta_scale`, `etag`).
- `GET /v1/twins/deltas?date=...` (or batched range bundle) — returns quantized `Int16` vertex delta buffer (`~80 KB` per date).

## 15. Implementation Plan

Assumptions: 2 engineers (1 geometry/ML, 1 full-stack) + part-time design. Calendar estimates below reflect the split Phase 1 and offline-first scope.

### Phase 0: Grounded Audit and Decisions (1 week)

| ID | Task | Deliverable / Acceptance |
| --- | --- | --- |
| DT-001 | Complete rule register across `body_model.py`, `analytics.py`, `twin_models/` | Tagged `keep / drop / test`; remove `metabolic.age.years` age fallback |
| DT-002 | Define 30 reference bodies (including extremes) and capture legacy Studio renders | Baseline image set and parameter archive |
| DT-003 | License audit of Anny, MHR, SOMA-X, SAM 3D Body, ANSUR II / synthetic training options | Decision log in `LICENSES.md` / `docs/adr-log.md` |
| DT-004 | Confirm Anny `makehuman`/`anny` gender mapping, local change signs, and vertex correspondence | Parameter spec + watertight cap definition |

### Phase 1A: Offline Estimation & Inverse Solver Core (3–4 weeks)

| ID | Task | Acceptance |
| --- | --- | --- |
| DT-101 | `ModelAdapter` protocol and `AnnyAdapter` (`vitalis[twin]` optional extra, local `ANNY_CACHE_DIR` & `WARP_CACHE_PATH`) | Generates meshes for all 30 reference bodies |
| DT-102 | Part-masked, bone-orthogonal measurement module + capped watertight volume proxy | Fixes `chest_reference` arm-wrap bug; matches test meshes within `0.5 cm` |
| DT-103 | Decoupled `C0–C3` / `G0–G2` `BodyState` DuckDB schema & provenance | Round-trip DuckDB persistence tests |
| DT-104 | Estimator v1: non-circular imputation (RFM/Navy/Lee), scaled-FRC mass balance, initial exponential smoothing | Unit tests; implausible ratios flagged |
| DT-105 | Solver v1: `trf` (or differentiable edge-loops), Mahalanobis prior, time-scaled smoothing, out-of-envelope scaling, Laplace covariance | Passes circumference/volume targets on 10 volunteers & OOD stress suite (`< 3s`/date CPU) |
| DT-106 | Upgraded CI evaluation harness (`evaluate_twin_models.py` + `pytest`) | Reports all §12 metrics including OOD self-intersection and determinism gates |

### Phase 1B: Canonical Base GLB + Deltas, Garments & UI (3 weeks)

| ID | Task | Acceptance |
| --- | --- | --- |
| DT-107 | Canonical smooth-normal Anny Base GLB builder + precomputed garment & hair attachment | Zero faceting; garments & hair deform cleanly across all 30 reference bodies |
| DT-108 | Quantized `Int16` delta exporter, vertex-alignment check (`cKDTree`), and `var/twin-cache/` store | Alignment error `< 1e-4 m`; delta size `~80 KB`/date |
| DT-109 | FastAPI `/v1/twins/*` endpoints + static Vercel DuckDB-WASM precomputed fallback + guided Profile UI | End-to-end timeline scrubbing at 60 fps |
| DT-110 | Phase 1 blind visual rating (matched lighting/garments) | New engine matches or beats legacy Studio and beats legacy circumference error |

### Phase 2: Offline File Importers & Advanced Filtering (3 weeks)

| ID | Task | Acceptance |
| --- | --- | --- |
| DT-201 | Offline Garmin export importer (FIT/CSV/JSON) + expand Apple Health & Google Takeout mappers | Composition (`C2`) and sport metrics ingest cleanly into DuckDB |
| DT-202 | Expand vendor scale CSV profiles (visceral, subcutaneous, protein, separate SMM/total muscle/FFM) | All three muscle definitions mapped cleanly with explicit `sd` |
| DT-203 | Continuous-time Kalman filter ($Q(\Delta t)$) + transient hydration state $h_t$ + RTS backward smoother | Outperforms raw and exponential smoothing on irregular volunteer weigh-in logs |
| DT-204 | Internal `athletic_index` prior conditioning (non-medical, capped at `C0`) | Flagged in provenance; zero causal/score UI text |

### Phase 3: Realism, Uncertainty UI & Cohort Validation (4 weeks)

| ID | Task | Acceptance |
| --- | --- | --- |
| DT-301 | Sex/age regional priors + `C3` segmental trunk/arm/leg target support | Plausible regional shifts in monotonic sweeps |
| DT-302 | Custom visceral-abdomen morph (after verifying exact MPFB↔Anny vertex correspondence) | Integrated as bounded local change; reviewed visually |
| DT-303 | Rendering polish: PBR skin/subsurface look, lighting, hair/skin swatches, uncertainty ghost shell | Blind rating improvement over Phase 1 |
| DT-304 | Client-side normal-displacement diff heatmap + before/after timeline scrubber | Smooth mobile/desktop performance; clear user comprehension |
| DT-305 | 30-person volunteer cohort validation (duplicate tape protocol) & parameter tuning | §12 accuracy targets met or discrepancies documented |

### Phase 4: Model Abstraction in Practice (3–4 weeks)

| ID | Task | Acceptance |
| --- | --- | --- |
| DT-401 | Source & license-audit anthropometric training set (ANSUR II or synthetic Anny↔MHR cross-fits) | Dataset license cleared for regressor training |
| DT-402 | `MHRAdapter` + measurement-to-identity regressor | Same CI harness runs against MHR |
| DT-403 | SOMA-X bridge evaluation & Anny vs. MHR cross-model report | Quantitative metrics + blind ratings |

### Phase 5: Version 2 Local Capture Import (8–12 weeks)

| ID | Task | Acceptance |
| --- | --- | --- |
| DT-501 | Local capture import UX (multi-view A-pose photos or local LiDAR mesh file, quality checks) | Usable capture/import flow in `< 2` minutes |
| DT-502 | Primary `ReconstructionProvider` (ship one path first: multi-view silhouettes or local LiDAR) | Scaled mesh returned locally |
| DT-503 | Anny scan-fitting + personal calibration prior offsets | Measurable tape agreement gain over `C2·G0` / `C2·G1` |
| DT-504 | Optional single-image SAM 3D Body evaluation (subject to SAM License clearance) | Evaluated behind feature flag |
| DT-505 | GDPR Art. 9 DPIA, raw media auto-discard, full deletion/export verification | DPIA complete; zero raw images retained by default |

## 16. Risks and Mitigations

| Risk | Mitigation |
| --- | --- |
| Anny shape space looks stylized or faceted without clothes | Welded smooth normals + precomputed garment/hair attachment in Phase 1B; Mahalanobis priors; MHR fallback in Phase 4 |
| Studio morph clamping on larger bodies | Replaced by Anny inverse optimization + Base GLB + vertex deltas (verified in local 3-model experiment) |
| BIA noise and irregular weigh-ins cause twin jitter | Continuous-time Kalman + transient hydration state $h_t$ + RTS smoother + time-scaled solver term |
| Windows NVIDIA Warp AppContainer cache `WinError 5` | Explicitly set writable workspace-local `WARP_CACHE_PATH` in launcher/config |
| Static Vercel demo has no runtime PyTorch/Anny | Precompute demo `Int16` deltas at demo build time (`scripts/build_vercel_demo.py`) |
| MHR 45 unlabeled identity params lack direct mapping | Budget dataset sourcing/synthetic cross-fitting in DT-401 before building MHR regressor |
| Library churn (Anny, SOMA-X) | Pin `anny==0.6.2`; `ModelAdapter` isolation; 30-body golden regression suite |
| License or GDPR Art. 9 exposure | Local-only storage, CI license audit, exclude SMPL assets, treat untextured meshes as sensitive personal data |

## 17. Decisions Recorded & Open Questions

**Confirmed Decisions**
1. **Architecture**: Engine stays inside Vitalis's offline-first embedded DuckDB, single-package (`src/vitalis/`), and optional local solver (`vitalis[twin]`) architecture; all data enters via offline file imports or synthetic fixtures (`ADR-009`).
2. **Timeline Mesh Delivery**: Confirmed **Canonical Base GLB + quantized `Int16` per-date vertex deltas** over per-date baked GLBs (`1.18 MB` vs. `4.26 MB` for 9 dates; smooth continuous scrubbing + built-in diff heatmap).

**Remaining Open Questions**
1. Is a commercial distribution planned later (affects SAM 3D Body license and CC-BY-SA anatomy overlays)?
2. Which specific scale CSV exports (besides Renpho) should be prioritized in Phase 2, and do target users have segmental scales?
3. Will the twin remain static/neutral-pose comparisons, or is animated/posed viewing needed later (drives SOMA-X priority)?
4. Which single v2 capture import path (multi-view photos vs. iOS LiDAR file) should launch first in Phase 5?
5. Is there a research partner with DXA access for optional validation?

## 18. Sources Consulted

- Anny repository and documentation: https://github.com/naver/anny ; paper https://arxiv.org/abs/2511.03589 ; parameter tutorial https://naver.github.io/anny/build/shape_parameterization.html
- MHR: https://github.com/facebookresearch/MHR ; paper https://arxiv.org/abs/2511.15586
- SOMA-X: https://huggingface.co/nvidia/SOMA-X ; https://pypi.org/project/py-soma-x/
- SAM 3D Body: https://github.com/facebookresearch/sam-3d ; https://arxiv.org/abs/2602.15989
- Health Connect data types: https://developer.android.com/health-and-fitness/health-connect/data-types
- Body shape and composition research: https://link.springer.com/10.1038/s41366-024-01614-3 ; https://pmc.ncbi.nlm.nih.gov/articles/PMC8570991 ; https://pmc.ncbi.nlm.nih.gov/articles/PMC9224732
- Smartphone and LiDAR scanning: https://www.frontiersin.org/articles/10.3389/fmed.2024.1485450/full ; https://ojs.cvut.cz/ojs/index.php/CTJ/article/view/11618/7837 ; https://pmc.ncbi.nlm.nih.gov/articles/PMC10315403
- Anatomy data: https://github.com/Z-Anatomy/Models-of-human-anatomy ; BodyParts3D license page https://dbarchive.biosciencedbc.jp/en/bodyparts3d/lic.html

Licenses and external formats change; re-verify before release.
