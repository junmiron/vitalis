# Vitalis — Personal Health Data Explorer

[![CI](https://github.com/junmiron/vitalis/actions/workflows/ci.yml/badge.svg)](https://github.com/junmiron/vitalis/actions)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.12%20%7C%203.13-blue)
![Offline first](https://img.shields.io/badge/data-stays%20on%20your%20machine-green)

**Bring your health and fitness exports together, explore trends with robust statistics, and optionally ask questions with a local LLM. Everything runs on your machine.**

[**Recorded demo (synthetic data)**](https://portfolio-jun-9193.vercel.app/vitalis/demo/) · [Quickstart](#quickstart) · [How it works](#how-it-works) · [Docs](docs/)

![Vitalis overview](docs/images/overview.png)

> **Educational and portfolio project. Not a medical device.** Vitalis does not diagnose, monitor, predict, or treat anything, and its outputs are exploratory observations only. See the [full notice](#intended-purpose-and-legal-notice).

---

## What it does

- **Imports your exports, fully offline.** Apple Health, Google Takeout / Health Connect, Renpho scale CSVs (EN and ES), lab PDFs (with mandatory human review), local FHIR R4/R5 bundles, and manual entries.
- **Finds trends and changes.** Shows whether a metric is really moving, when its behaviour shifted, and which days look unusual.
- **Screens for associations.** Flags metrics that move together, with multiple-testing correction. Strictly observational, never causal.
- **Compares periods.** Before/after and period-over-period comparisons, plus weekday and monthly seasonality.
- **Visualises a Digital Twin.** A body model driven by your recorded body-composition data, in two realism presets.
- **Answers questions locally (optional).** A chat assistant that talks only to a loopback LLM server (LM Studio, Ollama, llama.cpp) and reads your data through read-only tools. Everything else works with no GPU and no LLM.

## Why it's built this way

| Principle | What that means in practice |
|---|---|
| **Offline by design** | No cloud OAuth, no web scraping, and no third-party telemetry. The LLM gateway accepts loopback addresses only. |
| **Deterministic first, LLM second** | All statistics are computed by tested code. The LLM can only call read-only queries, and every number it states is checked against an allow-list. |
| **Careful about claims** | A dual-gate compliance firewall keeps the assistant non-medical. Reference links are static and decoupled from personal values. |
| **Auditable** | Local SHA-256 hash-chained audit log, quarantine tracking for bad records, and source-precedence rules for duplicate data. |

## Quickstart

Zero GPU, zero personal data required.

```bash
# 1. Install Python dependencies (Python 3.12 or 3.13)
uv sync --extra pdf --extra llm --extra dev

# 2. Build the web app
cd apps/web && npm ci && npm run build && cd ../..

# 3. Launch on http://127.0.0.1:8777 (starts empty)
uv run python -m vitalis.api.main
```

Open <http://127.0.0.1:8777> and click **Load Sample Demo Data** on the Overview or Import page. This generates a synthetic pack (Apple, Google, Renpho, and six lab markers). It asks for confirmation before replacing existing local data.

### Optional: local conversational AI

1. Start LM Studio, Ollama, `llama.cpp`, or any OpenAI-compatible server on loopback (default `http://127.0.0.1:1234/v1`).
2. Copy `.env.example` to `.env` and set `VITALIS_LMS_BASE_URL` if you use another port.
3. Restart the app. The **Data Assistant** page switches from deterministic offline mode to multi-turn Q&A.

Reasoning models may need a higher `max_tokens` in the in-app LLM settings. See [`docs/local-llm-setup.md`](docs/local-llm-setup.md).

## How it works

```mermaid
flowchart LR
    A[Local exports<br/>Apple · Google · Renpho<br/>Lab PDF · FHIR · manual] --> B[Hardened importers]
    B --> C[(DuckDB store<br/>+ audit log)]
    C --> D[Deterministic analytics]
    D --> E[FastAPI]
    C --> F[Read-only tools]
    F --> G[Optional local LLM<br/>loopback only]
    G --> E
    E --> H[React web app]
```

| Layer | Details |
|---|---|
| **Storage** | Single embedded DuckDB file (`var/vitalis.duckdb`): columnar time series, `QUALIFY ROW_NUMBER()` source-precedence resolution, bounded quarantine tracking, SHA-256 hash-chained audit log. |
| **Analytics** | See the table below. |
| **API** | FastAPI with CSRF/Host guard, SSE streaming, HTML/PDF statistical summary generator. |
| **Web app** | React 19, TypeScript, Tailwind v4, ECharts, 8 views. |
| **Reproducible demo** | `POST /v1/imports/demo` builds a fresh zero-PHI pack per request. `{reset:true, confirm:"DELETE ALL DATA"}` replaces local data under an operation lock; an `Idempotency-Key` makes retries safe. |

### Analytics at a glance

| Question | Method |
|---|---|
| Is this metric really trending? | Calendar-day Theil–Sen slopes with moving-block bootstrap 95% CIs; Hamed–Rao autocorrelation-corrected Mann–Kendall test |
| When did behaviour change? | AR(1)-prewhitened PELT / optimal-partitioning change-points, Hedges' *g* effect sizes, step-vs-ramp BIC classification |
| What looks unusual? | Rolling median/MAD outlier bands; Ledoit–Wolf shrinkage Mahalanobis distance for multivariate drift |
| What moves together? | Lagged Spearman and partial correlation, Bartlett effective sample size (*n*<sub>eff</sub>), Benjamini–Hochberg FDR *q*-values |
| How do two periods differ? | Hodges–Lehmann shift, Mann–Whitney *U*, Cliff's δ; weekday and monthly seasonality profiles |

Method details and references: [`docs/`](docs/).

### Digital Twin

Two presets, each with masculine and feminine presentations, selected via `GET /v1/analytics/body-model?preset=study|studio&presentation=masculine|feminine`:

- **Study**: procedural MIT-licensed body with no clothing or hair.
- **Studio**: MakeHuman-derived CC0 human with fitted shorts (plus a top for feminine), short/long hair overlays, and a locally generated tintable skin albedo.

All four assets carry 14 morph targets driven by `src/vitalis/analytics/body_model.py` from recorded body-composition data; Studio garments and hair overlays carry them too. Optional local shape-profile fields (sex, height, age, hip) feed an Anny-derived regression table. Appearance, shape profile and callout settings stay in browser `localStorage`. Licenses: [`LICENSES.md`](LICENSES.md).

## Windows 11 Installer

Download `Vitalis-Setup-<version>-win64.exe` from GitHub Releases to install Vitalis into `C:\Program Files\Vitalis` with Start Menu and optional Desktop shortcuts:

- **Automatic elevation & silent install**: Requests Windows 11 administrator elevation to install under `C:\Program Files\Vitalis` (supports `/VERYSILENT` for unattended installs).
- **Per-user local data**: Your DuckDB database, imported files, cached Twin deltas, and logs are stored strictly in `%LOCALAPPDATA%\Vitalis` and preserved across upgrades and uninstalls.
- **Included runtime**: Study, Studio, and Twin v2 (`StudioMorph` engine), PDF lab extraction, DuckDB analytics, and optional loopback local-LLM integration.
- **Build locally**:

```powershell
pip install -e ".[pdf,llm]" pyinstaller pillow
winget install --id JRSoftware.InnoSetup --exact
python scripts/build_windows_installer.py
```

The installer and SHA-256 checksum are written to `dist/installer/Vitalis-Setup-<version>-win64.exe`.

## Development

Quality gates, all of which should pass before a PR:

```bash
uv run ruff check . && uv run ruff format --check .
uv run python scripts/security_review.py
uv run python scripts/gen_api_types.py --check
uv run pytest -q
cd apps/web && npm run typecheck && npm run build
```

### Regenerating Digital Twin assets (optional)

Committed meshes and calibration tables are sufficient to run Vitalis. These generators are offline and are not run in CI.

Study meshes need only the project environment:

```bash
python scripts/build_twin_asset.py \
  --output apps/web/src/assets/body-study-masculine.glb \
  --calibration data/twin-calibration-study-masculine.json \
  --presentation masculine
```

Studio meshes and hair overlays need Blender 5.3 with the MPFB2 extension and locally extracted MakeHuman Community asset packs passed via `--assets-dir`. No asset packs are committed. Repeat the commands with the other presentation or hair style as needed.

```bash
blender -b -noaudio --python scripts/build_twin_asset_blender.py -- \
  apps/web/src/assets/body-studio-masculine.glb \
  --presentation masculine --assets-dir <extracted-packs>

blender -b -noaudio --python scripts/build_twin_hair_blender.py -- \
  apps/web/src/assets/hair-long-masculine.glb \
  --presentation masculine --assets-dir <extracted-packs> --style long
```

The aggregate shape-regression table needs a separate environment; PyTorch is only needed there and is never imported by the app:

```bash
uv venv .venv-assets
uv pip install --python .venv-assets anny
ANNY_CACHE_DIR=<local-cache> .venv-assets/bin/python \
  scripts/build_twin_anny_fit.py --output data/twin-shape-regression.json
```

After changing a mesh, regenerate its calibration with `scripts/calibrate_twin_glb.py`. Licences and provenance are in `LICENSES.md`.

Offline body-model evaluation and the optional Studio swap route use the same Anny environment:

```bash
ANNY_CACHE_DIR=<local-cache> .venv-assets/bin/python \
  scripts/evaluate_twin_models.py --output var/twin-model-eval

ANNY_CACHE_DIR=<local-cache> .venv-assets/bin/python \
  scripts/check_anny_studio_feasibility.py --output var/twin-studio-feasibility
```

The harness asserts circumference MAE, volume consistency, monotone sweeps and temporal stability, and writes a blind visual manifest. The feasibility check selects the `transfer_morphs` route because Anny's MakeHuman topology does not match the Studio body.

The Studio morph targets are Anny-derived. Regenerate them with local Blender 5.3 (no MPFB addon needed for this step), then repeat the Blender command with `feminine` paths:

```bash
ANNY_CACHE_DIR=<local-cache> .venv-assets/bin/python \
  scripts/build_anny_studio_deltas.py --output var/anny-studio-deltas

blender -b -noaudio --python scripts/build_anny_studio_candidate.py -- \
  --presentation masculine \
  --input apps/web/src/assets/body-studio-masculine.glb \
  --deltas var/anny-studio-deltas/masculine \
  --output var/twin-studio-candidates/body-studio-masculine.glb \
  --render-dir var/twin-studio-candidates/renders/masculine
```

The committed Studio GLBs carry the approved Anny-derived morphs on the retained MPFB shell. Assets are replaced only after explicit approval of front, side and rear renders.

### Static Vercel demo

`npm run build:demo` produces a read-only static demo in `apps/web/dist-demo`, separate from the normal `apps/web/dist` build used by the API launcher. It uses DuckDB-WASM with locally bundled WASM files and synthetic Parquet tables from `apps/web/public/demo/tables`. Precomputed API responses and staged Data Assistant answers live in `apps/web/public/demo`. Regenerate them with `python scripts/build_vercel_demo.py` whenever the synthetic data or analytics change.

```bash
python scripts/build_vercel_demo.py
cd apps/web && npm run build:demo && npm run preview:demo
```

The demo stages standard-mode answers for the suggested questions only. It makes no LLM calls and sends no personal data over the network. Import, purge, export, local LLM settings and Research Preview controls are disabled.

### Repository map

| Path | Purpose |
|---|---|
| [`src/vitalis/canonical/`](src/vitalis/canonical) | Metric catalogue, UCUM unit registry, DuckDB schema and store, Parquet/ZIP portability |
| [`src/vitalis/importers/`](src/vitalis/importers) | Hardened offline importers (Apple Health, Google Takeout, Renpho, Lab PDF, local FHIR) |
| [`src/vitalis/analytics/`](src/vitalis/analytics) | Descriptive statistics, trends, change-points, outliers, associations, comparisons, Digital Twin solver |
| [`src/vitalis/llm/`](src/vitalis/llm) | Loopback LLM gateway, PHI scrubber, compliance firewall, multi-turn tool assistant |
| [`src/vitalis/references/`](src/vitalis/references) | Zero-network static reference loader and domain allowlist |
| [`src/vitalis/api/`](src/vitalis/api) | FastAPI routers, CSRF/Host guard, summary generator |
| [`src/vitalis/brand.py`](src/vitalis/brand.py) | Shared product and Digital Twin names |
| [`apps/web/`](apps/web) | React web application |
| [`examples/synthetic-exports/`](examples/synthetic-exports) | Committed zero-PHI sample pack for offline end-to-end testing |
| [`data/`](data) | Educational reference catalog, per-preset/per-presentation twin calibrations and the aggregate Anny shape-regression table |
| [`scripts/`](scripts) | Offline Digital Twin asset, hair, regression, calibration and Vercel demo generators (not run in CI) |
| [`apps/web/public/demo/`](apps/web/public/demo) | Synthetic static demo fixtures for DuckDB-WASM and staged assistant answers |
| [`vercel.json`](vercel.json) | Vercel static demo build configuration |
| [`docs/`](docs) | Architecture, statistical methods, file formats, non-medical guardrails, local LLM setup, ADRs |

## Privacy and security

- Your data never leaves your machine. Vitalis makes no outbound network calls, and the LLM gateway accepts loopback addresses only.
- Never commit personal exports, `var/`, `.env`, or API keys. The repo's `.gitignore` covers these paths.
- The public walkthrough steps through captured screens from a local synthetic-data run; it has no live backend, and the app itself always runs locally.

## License

MIT. See [`LICENSE`](LICENSE) and [`LICENSES.md`](LICENSES.md) for asset and dependency licenses.

---

## Intended purpose and legal notice

<details>
<summary>Read the full notice</summary>

# Intended Purpose

This software is an educational and demonstration project designed to showcase data integration, analytics, visualisation, and AI-assisted exploration of personal health and wellness data.

The software is intended to collect, aggregate, organise, visualise, and analyse user-provided information from consumer health and fitness sources, including wearable devices, smart scales, laboratory reports, fitness platforms, and manually entered data.

The software enables users to:

- Review historical measurements and activities.
- Explore trends over time.
- Compare metrics across different periods.
- Identify statistical associations and temporal patterns.
- Search and retrieve relevant historical information.
- Generate summaries and insights based on available data.

The software is designed to improve personal awareness and understanding of historical health, fitness, lifestyle, and wellness information through data exploration and analytics.

Any correlations, patterns, associations, trends, summaries, or AI-generated observations are provided solely for informational, educational, and exploratory purposes. Such outputs do not establish causation, clinical significance, medical relevance, or evidence-based conclusions.

This software is not intended to diagnose, monitor, predict, prevent, treat, alleviate, or manage any disease, injury, or medical condition. The software does not provide clinical decision support, medical diagnoses, risk assessments, treatment recommendations, therapeutic advice, or personalised healthcare guidance.

The software is not intended for use in clinical environments, healthcare delivery, medical decision-making, patient management, or any regulated medical purpose.

All outputs should be interpreted as informational observations derived from available data and should not be relied upon as a substitute for professional medical advice, diagnosis, or treatment.

# Legal Notice and Disclaimer

This application is provided solely as an educational, research, and portfolio demonstration project.

The software is intended to demonstrate capabilities in data integration, analytics, visualisation, natural language interfaces, and artificial intelligence technologies. It is not a certified medical device and has not been evaluated, validated, or approved for medical use.

Users must not rely on any information generated by this software for medical, healthcare, diagnostic, therapeutic, or treatment purposes.

Artificial intelligence models may generate inaccurate, incomplete, misleading, outdated, or hallucinated information. AI-generated observations, summaries, explanations, correlations, and recommendations may contain errors and should always be independently verified using authoritative sources and, where appropriate, qualified healthcare professionals.

Any statistical relationships, patterns, correlations, or trends identified by the software do not imply causation and may not reflect clinically meaningful relationships.

The developer makes no representations or warranties regarding the accuracy, completeness, reliability, clinical validity, or fitness for any particular purpose of any information generated by the software.

By using this software, users acknowledge that all outputs are provided "as is" for educational and demonstration purposes only and accept full responsibility for independently verifying any information before acting upon it.

</details>
