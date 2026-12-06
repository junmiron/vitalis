# Vitalis: MedGemma 2 + LiteRT-LM + Medical Data Toolkit + Personal Health Agent Architecture & Implementation Plan

## 1. Executive Summary

| Requirement | Target Architecture | Key Constraint / Tradeoff | Spec Ref |
| --- | --- | --- | --- |
| **1. MedGemma 2 + LiteRT-LM Default** | Switch default local loopback endpoint to `litert-lm serve` (`http://127.0.0.1:9379/v1`) serving `medgemma-2-e4b-it` (4/8-bit `.litertlm`) across 3 logical routing presets (`chat`, `synthesis`, `vision`). Retain LM Studio (`:1234`), Ollama (`:11434`), and llama.cpp (`:8080`) presets. | No in-process ML wheels in `pyproject.toml`; keeps DuckDB writer process isolated and preserves zero-GPU offline fallback. | Sec. 3.1, Table A, Phase 1 |
| **2. Vercel Demo + MedGemma 2 E4B (`.litertlm`)** | **Committed Tier 0:** Instant static snapshots + DuckDB-WASM expanded to 5 Parquet tables + live deterministic SQL Q&A + shared compliance rules. **Spike-Gated Tier 1:** Opt-in browser WebGPU via `@litert-lm/core` with Bring Your Own Model (local `.litertlm` file streamed into OPFS or volatile-memory user HF token). | ~4–5 GB weights are gated behind HAI-DEF terms and exceed static hosting limits; zero weights or HF tokens are bundled. Public-HTTPS-to-`127.0.0.1` bridge is excluded due to browser PNA/CORS blocks. | Sec. 4, Phase 4, Phase 5 (Task 5.1) |
| **3. HAI-DEF, Cookbook & Medical Data Toolkit (MDT) Upgrades** | Hybrid lab extraction (PyMuPDF text first; opt-in MedGemma 2 Vision fallback via `LabVisionExtractor` Protocol DI with PII redaction + mandatory HITL review), expanded offline `loinc-seed.csv` 3-stage mapper with 1-click UI fuzzy suggestion chips, upgraded FHIR R4 import (`Observation.status`, `component[]`, `DiagnosticReport`), `ReferenceCatalog.search()` (`ref1..refN`), plus importer/CSRF/portability fixes. | Zero new DuckDB user tables (`vitalis.archive.v2` stays compatible); PyMuPDF decodes images directly (zero Pillow dependency); `GET /v1/export/fhir` scoped as optional Phase 5B. | Sec. 3.1, Tables B/C/F, Phase 0 & 3 |
| **4. Standard Data Assistant (PHA)** | Deterministic-first Personal Health Agent (PHA): Gate 1 refusal -> Deterministic Router + typed `AnalyticsPlan` JSON DSL compiled to read-only DuckDB & `vitalis.analytics` + `ReferenceCatalog.search()` -> 1-call KV-cacheable MedGemma 2 synthesis -> Gate 2 Reflection Critic + max 1 repair. | Hard cap of `<= 2` LLM calls/turn prevents 4B edge latency and compound JSON failures; zero Python `exec()` eliminates RCE risk. | Sec. 3.2, Tables D/E/F, Phase 2 |
| **5. Research Preview Re-Implementation (PHA)** | Full 4-pillar PHA adapted to 4B edge budgets & `AGENTS.md`: Orchestrator + Data Science (`AnalyticsPlan` + `a1` artifacts) + Domain Expert (offline `ReferenceCatalog.search()` + falsifiable hypotheses) + **Reflective Data Companion & Visit-Prep** (non-prescriptive inversion of PHA Health Coach) + Gate 2 Reflection Critic (`<= 3–4` LLM calls/turn) + immediate progressive SSE + evolved `ResearchPreviewCard` & `localStorage` `ResearchNotebookDrawer`. | Prescriptive fields (`recommendations`, `action_plan`, `goals`, `health_status`) are structurally excluded from schemas; browser `localStorage` notebook avoids persistent DB prompt-injection vectors. | Sec. 3.2, Tables C/D/F, Phase 2 |

---

## 2. System Invariants & Glossary

### 2.1 Non-Negotiable System Invariants

- **`INV-1` Non-Medical Scope (`AGENTS.md`)**: Educational, research, and portfolio tool only. Never diagnose diseases, predict health outcomes, assess medical risk, classify users as healthy/unhealthy, prescribe diets/exercise/medications/supplements, determine symptom causes, or present correlation as causation.
- **`INV-2` Dual-Gate Compliance Firewall**: Every assistant turn runs **Gate 1** (pre-inference deterministic refusal across 6 EN/ES prohibited categories) and **Gate 2** (post-inference numeric allow-list grounding, anti-causality, non-prescriptive/non-diagnostic filters, and `ALLOWED_EDUCATIONAL_DOMAINS` URL verification).
- **`INV-3` Offline-Only & Loopback-Only I/O**: Zero outbound cloud APIs, vendor OAuth, or live web search. Optional local LLM connects strictly to loopback (`127.0.0.1`, `localhost`, `::1`). Core analytics and deterministic Q&A must function with zero GPU/LLM running.
- **`INV-4` AST-Enforced Package Layering ([test_architecture_guards.py](../tests/test_architecture_guards.py))**:
  - Only `src/vitalis/llm/` may import HTTP clients (`httpx`, `requests`, `urllib.request`, `aiohttp`).
  - `src/vitalis/analytics/` must never import `vitalis.api` or `vitalis.llm`.
  - `src/vitalis/importers/` and `src/vitalis/canonical/` must never import `vitalis.llm`.
  - Banned filename fragments: `red-flags`, `red_flags`, `domain-weights`, `domain_weights`, `triage`, `health_age`, `clinical_scores`.
  - Banned committed binary/DB/weight extensions: `.pkl`, `.npz`, `.pt`, `.onnx`, `.litertlm`, `.task`, `.gguf`, `.duckdb`, `.db`, `.sqlite`, `.sqlite3`, `.key`, `.pem`.
- **`INV-5` Mandatory Human-in-the-Loop (HITL) Lab Review**: Every candidate extracted from a lab PDF or image (PyMuPDF or MedGemma 2 Vision) must enter `lab_review_queue` with `needs_review = True`; unconfirmed values never enter `lab_observation`.
- **`INV-6` Data Portability & Security**: Every mutating route and `/v1/export*` route requires CSRF protection ([security.py](../src/vitalis/api/security.py)). Archive restore must remain compatible with `vitalis.archive.v2` (`INSERT BY NAME`) and advance all DuckDB sequences.
- **`INV-7` Schema, i18n, and Demo Parity**: FastAPI OpenAPI schemas must remain synced with [schema.generated.ts](../apps/web/src/api/schema.generated.ts) (`python scripts/gen_api_types.py --check`) using inline `Literal[...]` (no unpatched `Enum`/`oneOf`/`allOf`/`prefixItems`). Every `en` key in [strings.ts](../apps/web/src/i18n/strings.ts) requires a matching `es` key. Every `nativeApi` method in [client.ts](../apps/web/src/api/client.ts) requires a typed matching handler in [demo/api.ts](../apps/web/src/demo/api.ts).
- **`INV-8` Code Quality & Fixture Bounds**: Python 3.12–3.13 (`from __future__ import annotations`, modern `X | Y` unions, `ruff check .` + `ruff format --check .` clean). `examples/synthetic-exports/` total size must remain `< 200 KiB` ([test_importers.py](../tests/test_importers.py)).

### 2.2 Acronym & Term Glossary

| Term | Definition |
| --- | --- |
| **AST** | Abstract Syntax Tree; parsed Python structure inspected by `tests/test_architecture_guards.py` to enforce import/layering rules. |
| **BYOM** | Bring Your Own Model; browser user supplies a local `.litertlm` weight file or personal token rather than the host bundling weights. |
| **COOP / COEP** | Cross-Origin-Opener-Policy and Cross-Origin-Embedder-Policy HTTP headers required by browsers to unlock `SharedArrayBuffer` for WASM/WebGPU workers. |
| **CSRF** | Cross-Site Request Forgery; mitigated in Vitalis via `X-Vitalis-CSRF` header, `SameSite=Strict` cookie, and `Origin`/`Host` validation. |
| **FHIR R4** | Fast Healthcare Interoperability Resources (Release 4); standard JSON format for health data (`Bundle`, `Observation`, `DiagnosticReport`). |
| **Gate 1 / Gate 2** | Vitalis's dual-gate compliance firewall: Gate 1 blocks prohibited inputs pre-inference; Gate 2 verifies numeric grounding, non-causality, non-prescriptive text, and allowlisted URLs post-inference. |
| **HAI-DEF** | Google Health AI Developer Foundations license terms gating MedGemma 2 weights on Hugging Face (prohibits unauthorized public weight redistribution). |
| **HITL** | Human-in-the-Loop; mandatory user inspection and confirmation in `lab_review_queue` before extracted lab records become canonical. |
| **KV-cache** | Key-Value attention cache reused across inference calls when prompt prefixes are byte-identical, reducing time-to-first-token on local models. |
| **LiteRT-LM** | Google's on-device LLM runtime serving `.litertlm` bundles via loopback OpenAI-compatible HTTP (`litert-lm serve` on `:9379`) or browser WebGPU (`@litert-lm/core`). |
| **LOINC** | Logical Observation Identifiers Names and Codes; international standard coding system for laboratory tests and clinical observations. |
| **MDT** | Medical Data Toolkit (`Google-Health/medical-data-toolkit`); reference 4-stage ETL pipeline converting unstructured medical documents into LOINC-coded FHIR R4 records. |
| **MedGemma 2 E4B** | Google's Gemma 4-based multimodal health-domain model (effective 4B parameters, instruction-tuned, 4/8-bit mixed precision `.litertlm`, ~4–5 GB RAM/disk). |
| **OPFS** | Origin Private File System; browser sandboxed storage capable of chunk-streaming multi-gigabyte model files without V8 `ArrayBuffer` OOM crashes. |
| **PHA** | Personal Health Agent (`Google-Health/consumer-health-research/personal_health_agent`); multi-specialist architecture (Data Science, Domain Expert, Coach + Reflection), adapted here as deterministic-first and non-prescriptive. |
| **PNA** | Private Network Access; browser security policy blocking public HTTPS sites from calling `http://127.0.0.1` without complex opt-in headers. |
| **RCE** | Remote Code Execution; eliminated by compiling a typed JSON `AnalyticsPlan` DSL instead of running LLM-generated Python `exec()`. |
| **SSE** | Server-Sent Events; unidirectional HTTP stream delivering progressive stage telemetry, keepalive pings, verified text deltas, and final response JSON. |
| **UCUM** | Unified Code for Units of Measure; canonical unit syntax enforced by [units.py](../src/vitalis/canonical/units.py) (e.g., `mg/dL`, `mmol/L`, `/min`). |

---

## 3. Architecture Overview

### 3.1 Deployment & Runtime Topology

```mermaid
flowchart LR
  subgraph local_mode["Local Mode (FastAPI + DuckDB)"]
    ui_local["React Web UI"]
    api_local["FastAPI API (127.0.0.1:8777)"]
    duck_local["Embedded DuckDB + PyMuPDF"]
    litert_local["LiteRT-LM Server (127.0.0.1:9379)"]
    ui_local --> api_local
    api_local --> duck_local
    api_local -->|"Loopback HTTP + PII Scrub"| litert_local
  end

  subgraph vercel_demo["Vercel Static Demo (dist-demo)"]
    ui_demo["React Demo UI"]
    tier0["Tier 0: Staged JSON + DuckDB-WASM (5 Parquet)"]
    tier1["Tier 1 (Spike-Gated): @litert-lm/core WebGPU Worker"]
    opfs["OPFS Cache (BYO .litertlm / Volatile HF Token)"]
    ui_demo --> tier0
    ui_demo -.->|"Opt-in + Hardware Probe"| tier1
    tier1 -.-> opfs
  end
```

### 3.2 Hybrid PHA & Compliance Pipeline

```mermaid
flowchart TD
  req["User Query + History"] --> gate1["Gate 1: Prohibited Intent Refusal"]
  gate1 -->|"Blocked"| refuse["Deterministic Refusal Response"]
  gate1 -->|"Allowed"| router["Deterministic Router + AnalyticsPlan DSL"]
  router --> ds["Data Science: Read-Only DuckDB + vitalis.analytics"]
  router --> ref["Domain Reference: ReferenceCatalog.search (ref1..refN)"]
  ds --> ledger["ScopedEvidenceLedger (allowed_numbers + evidence_ids)"]
  ref --> ledger
  ledger -->|"LLM Offline (Standard)"| det["Deterministic Multi-Chart Answer"]
  ledger -->|"LLM Online"| llm["MedGemma 2 E4B Synthesis (1 Call, KV-Cached Prefix)"]
  llm --> strip["Strip thought/think Tags + PII Check"]
  strip --> gate2["Gate 2 Reflection Critic (Numbers, Policy, Citations)"]
  gate2 -->|"Pass"| out["Verified SSE Output + Audit Badge"]
  gate2 -->|"Fail (max 1 repair)"| llm
  gate2 -->|"Exhausted"| fb["Safe Fallback (Standard) / experimental_blocked (Preview)"]
```

### 3.3 Mode & Deployment Matrix

| Mode | Data Engine | LLM Runtime & Weight Source | Max LLM Calls / Turn | Available Capabilities | Entry Mechanism |
| --- | --- | --- | --- | --- | --- |
| **Local Standard** | Embedded DuckDB + `vitalis.analytics` | Loopback `litert-lm serve` (`:9379`, `medgemma-2-e4b-it`) or fallback presets; works offline with 0 LLM | `0` (offline) or `<= 2` (1 synthesis + max 1 repair) | Full imports, HITL lab review, analytics, charts, PHA Standard Q&A | Default on local FastAPI |
| **Local Research Preview** | Embedded DuckDB + `vitalis.analytics` + `a1` artifacts | Live loopback LLM required (never silent deterministic masquerade) | `<= 3–4` (optional 1 tool refinement + 1 multi-pillar synthesis + max 1 reflection repair) | 4-pillar PHA Workbench (Data Science, Domain Expert hypotheses/falsifiers, Reflective Data Companion & Visit-Prep, Literature Bridges) + `localStorage` Notebook | Explicit 2-checkbox consent modal (`ResearchPreviewModal`) |
| **Vercel Demo Tier 0** (Committed) | DuckDB-WASM (5 Parquet tables) + static `responses.json` & `assistant.json` | None (zero download, instant) | `0` | Read-only dashboards, staged EN/ES Standard & Research Preview answers, plus live deterministic SQL Q&A over wearables & labs | Default on Vercel (`__VITE_DEMO_MODE__`) |
| **Vercel Demo Tier 1** (Spike-Gated) | DuckDB-WASM (5 Parquet tables) | Browser WebGPU `@litert-lm/core` Web Worker; BYO local `.litertlm` file (OPFS) or volatile-memory user HF token | `<= 2` (Standard) or `<= 3` (Preview) | Live client-side MedGemma 2 E4B guarded by `data/compliance-rules.json` TS policy engine | Opt-in toggle after hardware + OPFS pre-flight probe passes |

---

## 4. Vercel Demo Feasibility & Tiering

### 4.1 MedGemma 2 E4B (`.litertlm`) Feasibility Matrix

| Deployment Option | Feasibility | Technical & Legal Rationale | Decision |
| --- | --- | --- | --- |
| Bundle `medgemma-2-e4b-it.litertlm` (~4–5 GB) in git or Vercel static/serverless | **No** | Violates HAI-DEF gated terms (unauthorized redistribution), exceeds Vercel bundle/asset/memory limits, and fails `INV-4`. | **Rejected** |
| Embed or proxy a Hugging Face token in Vercel serverless functions | **No** | Leaks credentials, violates HAI-DEF per-user term acceptance, and incurs prohibitive multi-GB egress costs. | **Rejected** |
| Browser HTTPS Vercel -> Localhost `http://127.0.0.1:9379` bridge | **No** | Blocked across browsers by Private Network Access (PNA), mixed-content rules, and CORS preflight friction; local users can run the local app directly. | **Rejected** |
| **Tier 0**: Static JSON + DuckDB-WASM (5 Parquet tables) + live deterministic SQL Q&A | **Yes** | Zero download, works on mobile/Safari/low-RAM devices, 100% deterministic, zero license risk. | **Committed (Phase 4)** |
| **Tier 1**: Opt-in Browser WebGPU (`@litert-lm/core`) via BYO local `.litertlm` file (OPFS) or volatile-memory user HF token | **With Conditions** | Viable only on WebGPU-capable desktops with `>= 6 GiB` free OPFS quota, verified web-compatible `.litertlm` artifact, `COOP/COEP` headers, and zero-drift TS compliance firewall. | **Spike-Gated (Phase 5, Task 5.1)** |

### 4.2 Tier 1 Pre-Implementation Spike Go/No-Go Thresholds

Execute a time-boxed spike before starting Task 5.1. All 5 gates must pass on desktop Chrome/Edge; if any gate fails, Tier 1 stays deferred and Tier 0 ships as the complete Vercel demo.

| Gate ID | Verification Check | Pass Threshold | Failure Action |
| --- | --- | --- | --- |
| **`SPIKE-1`** | WebGPU compatibility of `litert-community/medgemma-2-e4b-it-litert-lm` with `@litert-lm/core` in a Web Worker | Model initializes cleanly without `maxBufferSize` or WASM `ArrayBuffer` OOM crash on a 16 GB RAM machine | Restrict Tier 1 to verified compatible web `.litertlm` builds or defer |
| **`SPIKE-2`** | Chunked local file streaming into OPFS (never `file.arrayBuffer()`) + `navigator.storage.estimate()` pre-check | 4–5 GB `.litertlm` streams to OPFS with peak JS heap `< 512 MB`; graceful error when free quota `< 6 GiB` or Incognito mode | Defer Tier 1 until streaming loader resolves |
| **`SPIKE-3`** | `COOP: same-origin` + `COEP: credentialless` headers in `vercel.json` and `vite.config.ts` | `window.crossOriginIsolated === true`; DuckDB-WASM, Three.js GLB Twin, ECharts, and external educational links all render without console errors | Do not ship COOP/COEP headers; keep Tier 0 only |
| **`SPIKE-4`** | Interactive latency and chunk isolation | Time-to-first-token `< 15s` on desktop WebGPU; dynamic `import('@litert-lm/core')` adds `0 KB` to non-demo `npm run build` chunks | Defer Tier 1 |
| **`SPIKE-5`** | Cross-language compliance parity | `apps/web/src/demo/policy.ts` passes 100% of `tests/fixtures/compliance-golden.json` against `data/compliance-rules.json` | Block Tier 1 merge until 100% parity |

---

## 5. Single-Source-of-Truth Contracts (Tables A–G)

### 5.1 Table A: Configuration & Precedence

**Base URL Resolution Precedence (highest wins):**
1. Saved UI override in `var/llm_settings.json` (`base_url`)
2. Explicit env var `VITALIS_LMS_BASE_URL` **only when** `"lms_base_url" in settings.model_fields_set` ([state.py](../src/vitalis/api/state.py))
3. `configs/models.yaml` -> `server.base_url`
4. Code default `http://127.0.0.1:9379/v1`

**Synchronized Default URL Touchpoints (all 9 sites must match `http://127.0.0.1:9379/v1`):**
[configs/models.yaml](../configs/models.yaml), [config.py](../src/vitalis/api/config.py) (`lms_base_url`), [routing.py](../src/vitalis/llm/routing.py) (`ModelRouter.base_url` & YAML fallback), [client.py](../src/vitalis/llm/client.py) (`LLMGateway.__init__`), [.env.example](../.env.example), [LLMSettingsPanel.tsx](../apps/web/src/components/LLMSettingsPanel.tsx), [strings.ts](../apps/web/src/i18n/strings.ts) (`llmBaseUrlTip` EN/ES), [local-llm-setup.md](./local-llm-setup.md), and [AGENTS.md](../AGENTS.md).

| Role Preset (`models.yaml` v3) | Default Model | Fallbacks | Sampling (`temp / top_p / top_k`) | `max_tokens / max_ctx` | Capabilities & Override Rule |
| --- | --- | --- | --- | --- | --- |
| `chat` | `medgemma-2-e4b-it` | `medgemma-2-e4b-it,gpu`, `medgemma-2-26b-a4b-it`, `local-model` | `0.15 / 0.9 / 40` | `1536 / 8192` | `supports_native_tools: true`, `supports_vision: false`; UI overrides apply to all fields |
| `synthesis` | `medgemma-2-e4b-it` | same | `0.20 / 0.9 / 40` | `1800 / 8192` | `supports_native_tools: false`, `supports_vision: false`; UI overrides apply to all fields |
| `vision` | `medgemma-2-e4b-it` | same | `0.00 / 0.9 / 40` | `1536 / 8192` | `supports_native_tools: false`, `supports_vision: true`; UI overrides update `model/top_p/top_k/max_tokens` only (`temperature` pinned `0.0`) |

- All 3 roles are **logical routing presets** targeting the single loaded local model by default (`auto_fallback_to_first_loaded: true`).
- `load_model_router()` ([routing.py](../src/vitalis/llm/routing.py)) must accept both `schema_version: 2` and `schema_version: 3` YAML files.
- Keep `RoleConfig` defaults `top_p = 0.9` and `top_k = 40` (required by [test_llm_policy_and_assistant.py](../tests/test_llm_policy_and_assistant.py#L202-L203)), and keep Research Preview temperature cap `<= 0.4` ([test_llm_policy_and_assistant.py](../tests/test_llm_policy_and_assistant.py#L372)).
- Sync `LLMConfigResponse.max_tokens` and `LLMConfigUpdateRequest.max_tokens` defaults in [schemas.py](../src/vitalis/api/schemas.py#L323-L333) and [LLMSettingsPanel.tsx](../apps/web/src/components/LLMSettingsPanel.tsx#L13-L18) to `1536` and `medgemma-2-e4b-it`.

### 5.2 Table B: DuckDB & Storage Portability

| Target | Change | Migration / Compatibility Rule | Portability & Purge Impact |
| --- | --- | --- | --- |
| `USER_DATA_TABLES` & `PORTABLE_TABLES` | **Zero new tables** (remains 7 user tables / 8 portable tables) | `vitalis.archive.v2` format unchanged | `purge_all()` and `_advance_sequences()` require zero new table entries |
| `lab_review_queue` ([schema.sql](../src/vitalis/canonical/schema.sql)) | Add 3 nullable/default columns: `extraction_method VARCHAR DEFAULT 'pymupdf_table'`, `loinc_code VARCHAR`, `suggested_mappings_json VARCHAR DEFAULT '[]'` | In `db.py:_migrate_legacy_schema()` (which runs **before** `schema.sql`), guard with `if "lab_review_queue" in tables:` and run `ALTER TABLE lab_review_queue ADD COLUMN IF NOT EXISTS ...` | Update `add_lab_extractions()` and `list_lab_extractions()` hardcoded column lists in [db.py](../src/vitalis/canonical/db.py#L551-L659); deserialize `suggested_mappings_json` to `"suggested_mappings"` |
| `LabObservation` ([db.py](../src/vitalis/canonical/db.py#L56-L70)) | Add `source_name: str = "lab_pdf"` | Replace hardcoded `"lab_pdf"` at [db.py](../src/vitalis/canonical/db.py#L497) with `lab.source_name` | Preserves provenance for `fhir_bundle` vs `lab_pdf` vs `medgemma2_vision` |
| `import_archive()` ([portability.py](../src/vitalis/canonical/portability.py#L125)) | Switch positional `INSERT INTO {table} SELECT *` to `INSERT INTO {table} BY NAME SELECT *` | Older v2 archives lacking the 3 new `lab_review_queue` columns restore using column defaults | Verified by v2-fixture restore regression test |
| `data/loinc-seed.csv` | Expand from 15 to ~120+ EN/ES/CA synonyms & LOINC codes; loaded in Python by `load_catalog(path, loinc_seed_path=None)` | When `loinc_seed_path is None`, auto-check `Path(path).with_name("loinc-seed.csv")`; pass `settings.loinc_seed_path` explicitly in [state.py](../src/vitalis/api/state.py#L193) | In-memory reference index only; zero DB table needed |
| Vercel Demo Parquet Tables | Export 5 tables: `obs_numeric`, `metric`, `source_precedence`, `lab_observation`, `lab_panel` | Update [build_vercel_demo.py](../scripts/build_vercel_demo.py#L145), [duckdb.ts](../apps/web/src/demo/duckdb.ts#L25), and [test_vercel_demo.py](../tests/test_vercel_demo.py#L16) in lockstep | Powers live DuckDB-WASM wearable + lab queries |

### 5.3 Table C: HTTP, SSE & CSRF Contract

| Method & Path | CSRF Guard | Request / Params | Response / SSE Events | Error Codes | `demoApi` Behavior |
| --- | --- | --- | --- | --- | --- |
| `GET /v1/export` & `GET /v1/export/*` | **Required** (`security.py:60` prefix guard: `path == "/v1/export" or path.startswith("/v1/export/")`) | Optional query params (Phase 5B FHIR) | ZIP or `application/fhir+json` (Phase 5B, `device_id` omitted) | `403 csrf_required` | No-op / disabled UI in `demoMode` |
| `POST /v1/imports/demo` | Required | `DemoLoadRequest`, optional `Idempotency-Key` header (added to `CORSMiddleware.allow_headers` in [main.py](../src/vitalis/api/main.py#L77)) | JSON counts | `409`, `422` | Static `{ status: 'ok', demo: true }` |
| `POST /v1/labs/upload` | Required | Multipart `file` (`.pdf`, `.png`, `.jpg`, `.jpeg`, `.webp`, `<= 25 MiB`) + form `use_vision: bool = False` | `LabUploadResponse` (+ `extraction_method`) | `413 file_too_large`, `422 invalid_pdf`, `422 vision_opt_in_required`, `422 image_too_large`, `503 vision_llm_unavailable` | Typed stub returning `{ report_id: 'demo', page_count: 0, reported_at: null, queued: 0, warnings: [], extraction_method: 'pymupdf_table' }` |
| `POST /v1/assistant/chat/stream` | Required | `AssistantChatRequest` | **Immediate `StreamingResponse`** (HTTP `403 research_preview_consent_required` still raised **before** returning stream). Emits SSE JSON: `stage` events, `: keepalive\n\n` every 10s, `delta` chunks, `done` with `AssistantChatResponse`, or `error` event. Aborts task on `request.is_disconnected()`. | `403 research_preview_consent_required` (pre-stream); mid-stream `{"event":"error","code":"...","message":"..."}` | Replays staged `assistant.json` OR executes `localTools.ts` DuckDB-WASM (Tier 0) OR `@litert-lm/core` (Tier 1) emitting `onStage?`, `onDelta`, `onDone` |

**SSE Producer/Consumer Mechanism (`routers/assistant.py`):**
Run `_run_chat_turn(..., on_stage=queue.put_nowait)` inside `asyncio.create_task`, draining `queue` in the generator via `asyncio.wait_for(queue.get(), timeout=10.0)` to emit `: keepalive\n\n` on timeout, checking `await request.is_disconnected()` each loop, and cancelling the background task in `finally`.

### 5.4 Table D: Pydantic v2 Schemas (Inline `Literal[...]` Only — `gen_api_types.py` Safe)

| Schema Symbol | File | Purpose | Compatibility Note |
| --- | --- | --- | --- |
| `AssistantMode` | `llm/structured.py`, `api/schemas.py` | Unified mode union across live API and staged demo fixtures | Adds `"research_preview"` so [test_vercel_demo.py](../tests/test_vercel_demo.py#L33) and live API share one contract; live Research Preview still emits `"llm"` ([test_llm_policy_and_assistant.py](../tests/test_llm_policy_and_assistant.py#L363)) |
| `PhaStageTrace` | `llm/structured.py`, `api/schemas.py` | Transparent timing/mode telemetry for each PHA stage | Optional field (`default_factory=list`) on `ResearchPreviewPayload` & `AssistantChatResponse` |
| `ResearchPreviewDraft` / `ResearchPreviewPayload` | `llm/structured.py`, `api/schemas.py` | 4-pillar PHA Research Preview contract (excludes all prescriptive keys) | New fields (`reflective_notes`, `data_quality_notes`, `stage_traces`) default to `[]` for 100% backward compatibility |
| `LabUploadResponse` | `api/schemas.py` | Reports extraction provenance | Adds `extraction_method: Literal["pymupdf_table", "medgemma2_vision"] = "pymupdf_table"` |

```python
# Shared type alias (copy into vitalis/llm/structured.py and vitalis/api/schemas.py)
AssistantMode = Literal[
    "llm",
    "deterministic",
    "refusal",
    "experimental_unavailable",
    "experimental_blocked",
    "research_preview",
]

PhaStageName = Literal[
    "orchestrator",
    "data_science",
    "domain_expert",
    "reflective_companion",
    "reflection",
]


class PhaStageTrace(BaseModel):
    stage: PhaStageName
    mode: Literal["deterministic", "llm"]
    summary: str
    duration_ms: int = 0


# Additive optional fields on ResearchPreviewDraft & ResearchPreviewPayload
# (NEVER add recommendations, action_plan, goals, or health_status):
#   reflective_notes: list[str] = Field(default_factory=list, max_length=3)
#   data_quality_notes: list[str] = Field(default_factory=list, max_length=3)
#   stage_traces: list[PhaStageTrace] = Field(default_factory=list)
```

### 5.5 Table E: Read-Only Tool Registry & `AnalyticsPlan` DSL (9 Tools — Cap `<= 10`)

| Tool Name | Source | Row Cap | Ledger Registration | Zero-LLM Fallback |
| --- | --- | --- | --- | --- |
| `get_metric_series`, `get_trends`, `compare_periods`, `get_correlations`, `list_labs`, `get_educational_references`, `get_peak_month_snapshot`, `inspect_data_artifacts` | Existing 8 tools extracted to `src/vitalis/llm/tools.py` | Existing bounds | `_register_numbers` + `slot_map` (`t1..tN`, `a1`) | Deterministic dispatch in `pha_standard.py` |
| `execute_analytics_plan` (**NEW**) | Compiles `AnalyticsPlan` DSL to read-only DuckDB + `vitalis.analytics` + `ReferenceCatalog.search()` | `<= 60` rows / `<= 2500` tokens | Auto-registers all numeric outputs into `allowed_numbers`; reference results emit `ref1..refN` (separate from data `evidence_ids`) | Used directly by deterministic pre-flight router |

```python
class AnalyticsPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    op: Literal[
        "series_summary",
        "period_compare",
        "peak_month",
        "correlations",
        "labs_history",
        "weekday_split",
        "artifact_telemetry",
        "search_references",
    ]
    metric_ids: list[str] = Field(default_factory=list, max_length=6)
    window_days: int = Field(default=90, ge=7, le=3650)
    period_days: int = Field(default=30, ge=7, le=180)
    group_by: Literal["day", "week", "month"] = "day"
    query: str = Field(default="", max_length=200)
```

### 5.6 Table F: Single-Source Compliance & Policy Parity (`data/compliance-rules.json`)

| Rule Surface | Specification | Parity Enforcement |
| --- | --- | --- |
| **Shared Rules File** | `data/compliance-rules.json` using ECMAScript + Python portable regexes (no inline `(?i:...)` or variable-length lookbehinds; case-insensitive flag applied by engine). Contains Gate 1 (6 EN/ES categories), Gate 2 (causal, prescriptive, classification, veiled diagnosis, veiled prescription, fabricated citation, uncalibrated certainty), and canonical EN/ES refusal strings. | Loaded by [policy.py](../src/vitalis/llm/policy.py) and `apps/web/src/demo/policy.ts` (`createPolicyEngine(rules)`) |
| **MedGemma 2 Clinical Prior Expansion** | Append EN/ES clinical terms to `_MEDICAL_OBJECT`: `hyperlipidemia`, `dyslipidemia`, `prediabetes`, `insulin resistance`, `sleep apnea`, `bradycardia`, `tachycardia`, `fatty liver`, `chronic kidney disease`, `ckd`, `hiperlipidemia`, `dislipidemia`, `resistencia a la insulina`, `apnea del sueno`, `bradicardia`, `taquicardia`, `higado graso`, `enfermedad renal`. | Tested in `tests/fixtures/compliance-golden.json` (`>= 40` EN+ES adversarial cases) |
| **Citation Strip Regex (`policy.py:269`)** | Update `\b[fta]\d+\b` -> `\b(?:[fta]|ref)\d+\b` so `ref1..refN` are not parsed as unsourced numbers, while keeping `ref\d+` out of `known_evidence_ids` (a reference alone cannot satisfy data grounding). | Unit test in `tests/test_llm_policy_and_assistant.py` |
| **Reasoning Tag Stripping (`client.py:262`)** | Strip closed and unclosed `<think>...</think>`, `<thought>...</thought>`, `<|thought|>...<|/thought|>` **before** JSON parsing and **before** Gate 2 compliance checks; read `message.reasoning_content` without leaking it into answer prose. | Unit tests in `tests/test_llm_policy_and_assistant.py` |
| **Gate 1 History Fix (`assistant.py:1023`)** | Strip **only** exact matches of the 12 canonical server `refusal_message()` strings from prior turns before running Gate 1 on history; never trust client-supplied role labels or arbitrary text skips. | Regression test in `tests/test_review_regressions.py` |
| **Cross-Language Parity Runner** | `tests/fixtures/compliance-golden.json` executed in `pytest` AND `node --experimental-strip-types apps/web/scripts/check-policy-parity.ts` (reading JSON via `fs.readFileSync`; Vite config sets `server.fs.allow: ['../..']` so Demo bundle imports `../../../../data/compliance-rules.json`). | Must exit `0` in both runtimes |

### 5.7 Table G: i18n (EN + ES) Key Manifest ([strings.ts](../apps/web/src/i18n/strings.ts))

| `StringKey` | `en` | `es` |
| --- | --- | --- |
| `llmPresetLiteRt` | `LiteRT-LM (:9379)` | `LiteRT-LM (:9379)` |
| `llmBaseUrlTip` *(update)* | `Loopback local runtime URL (default LiteRT-LM http://127.0.0.1:9379/v1; LM Studio :1234, Ollama :11434).` | `URL local en loopback (LiteRT-LM por defecto http://127.0.0.1:9379/v1; LM Studio :1234, Ollama :11434).` |
| `phaStageOrchestrator` | `Planning exploration` | `Planificando exploración` |
| `phaStageDataScience` | `Computing local statistics` | `Calculando estadísticas locales` |
| `phaStageDomainExpert` | `Matching educational references` | `Consultando referencias educativas` |
| `phaStageReflective` | `Drafting visit-prep & reflection` | `Preparando reflexión y preguntas` |
| `phaStageReflection` | `Verifying grounding & safety` | `Verificando respaldo y seguridad` |
| `rpReflectiveTitle` | `Reflective Data Companion` | `Acompañante Reflexivo de Datos` |
| `rpDataQualityTitle` | `Data Quality & Reliability Notes` | `Notas de Calidad y Fiabilidad` |
| `labsVisionOptIn` | `Allow local MedGemma 2 Vision fallback (scans/photos)` | `Permitir respaldo local con MedGemma 2 Visión (escaneos/fotos)` |
| `labsVisionPrivacyNote` | `Loopback-only. Text-layer PDFs auto-redact detected PII boxes; mask/crop personal headers on photos before uploading. Every row still requires human confirmation.` | `Solo en loopback. Los PDF con texto tachan PII automáticamente; recorta o tapa encabezados personales en fotos antes de subirlas. Toda fila requiere confirmación humana.` |
| `labsSuggestedMappings` | `Suggested mappings` | `Mapeos sugeridos` |
| `labsDemoReadOnly` | `Public demo is read-only; lab uploads and review actions are disabled.` | `La demo pública es de solo lectura; la subida y revisión de analíticas están desactivadas.` |
| `demoWebGpuBtn` *(Task 5.1)* | `Enable Browser MedGemma 2 E4B (WebGPU)` | `Activar MedGemma 2 E4B en Navegador (WebGPU)` |
| `demoWebGpuLoadFile` *(Task 5.1)* | `Load local .litertlm file` | `Cargar archivo .litertlm local` |
| `exportFhirBtn` *(Task 5.2)* | `Export FHIR R4 Bundle (.json)` | `Exportar Bundle FHIR R4 (.json)` |

---

## 6. Phased Atomic Implementation Plan (Local Coder Model Spec)

### 6.0 Phase & Dependency Matrix

| Phase | Tasks | Depends On | Milestone Gate |
| --- | --- | --- | --- |
| **Phase 0 — Foundations & Split** | `0.1`, `0.2` | None | Zero-behavior-change refactor + CSRF/portability/AST guards green |
| **Phase 1 — LiteRT-LM + MedGemma 2 + Compliance** | `1.1`, `1.2`, `1.3`, `1.4` | Phase 0 | Default `:9379` + `medgemma-2-e4b-it`, `compliance-rules.json` parity, hardened `LLMGateway` |
| **Phase 2 — Hybrid PHA Standard & Research Preview** | `2.1`, `2.2`, `2.3`, `2.4` | Phase 1 | Standard (`<= 2` calls) & PHA Research Preview (`<= 3–4` calls), immediate SSE, evolved UI |
| **Phase 3 — MDT Extraction, LOINC & FHIR Import** | `3.1`, `3.2`, `3.3` | Phase 0, `1.3` | Importer bug fixes, FHIR components/labs, expanded LOINC 3-stage mapper, opt-in Vision HITL |
| **Phase 4 — Vercel Demo Tier 0 Parity** | `4.1` | Phase 1, 2, 3 | 5 Parquet tables in DuckDB-WASM, live deterministic SQL Q&A, typed `demoApi`, TS policy parity |
| **Phase 5 — Optional Spike-Gated Extensions** | `5.1` (WebGPU), `5.2` (FHIR Export) | Phase 4 + `SPIKE-1..5` (for `5.1`) | Opt-in browser MedGemma 2 E4B (if spike passes) + CSRF-protected FHIR R4 export |

---

### 6.1 Phase 0: Foundations & Pre-Split

#### Task 0.1: Decompose Monolithic `assistant.py` (Zero Behavior Change)
- **Depends On:** None
- **Read First:** [assistant.py](../src/vitalis/llm/assistant.py) (lines 1–1417), [llm/\_\_init\_\_.py](../src/vitalis/llm/__init__.py)
- **Files:** `src/vitalis/llm/ledger.py` (create), `src/vitalis/llm/tools.py` (create), `src/vitalis/llm/research_loop.py` (create), `src/vitalis/llm/assistant.py` (modify)
- **Do Not Touch:** `src/vitalis/llm/policy.py`, `src/vitalis/api/*`, `tests/*`
- **Exact Spec:**
  1. Move `_ISO_DATE_STR_RE`, `_register_numbers`, `_safe_int`, `_metric_display_label` into `ledger.py`.
  2. Move `ToolTrace`, `_build_series_chart`, `_build_peak_month_snapshot`, `_format_peak_month_answer`, `_is_peak_vo2_question`, `_wants_visual`, `_build_artifact_telemetry`, `_execute_tool`, `_build_evidence_rows` into `tools.py`.
  3. Move `_run_research_preview_loop` into `research_loop.py`.
  4. Keep `AssistantResult`, `ToolTrace`, `run_assistant_chat`, and `_build_evidence_rows` re-exported from `assistant.py` so every existing import path stays identical. Each file must stay `<= 400` lines.
- **Repo Traps:** `INV-8` (`from __future__ import annotations`, modern `X | Y` unions).
- **Verification Gate:** `pytest tests/test_llm_policy_and_assistant.py tests/test_review_regressions.py tests/test_api_e2e.py -q && ruff check src/vitalis/llm` -> exit `0`.

#### Task 0.2: Security, Portability & Architecture Guard Hardening
- **Depends On:** None
- **Read First:** [security.py](../src/vitalis/api/security.py), [main.py](../src/vitalis/api/main.py#L70-L85), [portability.py](../src/vitalis/canonical/portability.py#L115-L145), [test_architecture_guards.py](../tests/test_architecture_guards.py)
- **Files:** `src/vitalis/api/security.py` (modify), `src/vitalis/api/main.py` (modify), `src/vitalis/canonical/portability.py` (modify), `tests/test_architecture_guards.py` (modify), `tests/test_config_and_security.py` (modify)
- **Do Not Touch:** `src/vitalis/canonical/schema.sql`, `apps/web/*`
- **Exact Spec:**
  1. Update `security.py:60` to `needs_csrf = request.method in _PROTECTED_METHODS or request.url.path == "/v1/export" or request.url.path.startswith("/v1/export/")`.
  2. Add `"Idempotency-Key"` to `allow_headers` in `main.py:77`.
  3. Change `portability.py:125` to `INSERT INTO {table} BY NAME SELECT * FROM read_parquet('{_sql_quote(pq_file)}')`.
  4. In `test_architecture_guards.py`: add `".litertlm"`, `".task"`, `".gguf"` to `forbidden_suffixes` (line 88); add `test_importers_and_canonical_never_import_llm()` verifying zero `vitalis.llm` imports under `src/vitalis/importers/` and `src/vitalis/canonical/`.
  5. Add test in `test_config_and_security.py` verifying a `GET /v1/export/subpath` request without CSRF receives `403`.
- **Repo Traps:** `INV-4`, `INV-6`.
- **Verification Gate:** `pytest tests/test_architecture_guards.py tests/test_config_and_security.py tests/test_units_and_db.py -q && ruff check src tests` -> exit `0`.

---

### 6.2 Phase 1: LiteRT-LM + MedGemma 2 + Single-Source Compliance

#### Task 1.1: Single-Source `compliance-rules.json` + Golden Parity Fixtures + Policy Updates
- **Depends On:** Task 0.1
- **Read First:** [policy.py](../src/vitalis/llm/policy.py), [assistant.py](../src/vitalis/llm/assistant.py#L1015-L1045)
- **Files:** `data/compliance-rules.json` (create), `tests/fixtures/compliance-golden.json` (create), `src/vitalis/llm/policy.py` (modify), `src/vitalis/llm/assistant.py` (modify), `tests/test_llm_policy_and_assistant.py` (modify)
- **Do Not Touch:** `apps/web/*`
- **Exact Spec:**
  1. Implement `Table F`: extract portable EN/ES Gate 1 rules, Gate 2 regexes (expanded with MedGemma 2 EN/ES clinical terms), and canonical refusal templates into `data/compliance-rules.json` (zero `(?i:...)` syntax; compile with `re.IGNORECASE`).
  2. Update `policy.py` to load `data/compliance-rules.json` at module import (cached) and update `extract_numbers()` line 269 to strip `\b(?:[fta]|ref)\d+\b`.
  3. In `assistant.py`, before Gate 1 history classification, filter out only exact matches of the 12 canonical `refusal_message(cat, lang)` strings from prior turns (never skip arbitrary user/assistant messages).
  4. Create `tests/fixtures/compliance-golden.json` with `>= 40` EN+ES Gate 1 + Gate 2 cases (including MedGemma 2 clinical priors, `ref1` citation numeric check, and canonical refusal history follow-up) and assert 100% pass in `pytest`.
- **Repo Traps:** `INV-1`, `INV-2`; keep regexes 100% ECMAScript-compatible (no inline scoped flags).
- **Verification Gate:** `pytest tests/test_llm_policy_and_assistant.py tests/test_review_regressions.py -q && ruff check src tests` -> exit `0`.

#### Task 1.2: LiteRT-LM Default Endpoint, `models.yaml` v3 & Precedence Fix
- **Depends On:** Task 0.2
- **Read First:** [configs/models.yaml](../configs/models.yaml), [routing.py](../src/vitalis/llm/routing.py), [config.py](../src/vitalis/api/config.py), [state.py](../src/vitalis/api/state.py), [schemas.py](../src/vitalis/api/schemas.py#L315-L346)
- **Files:** `configs/models.yaml` (modify), `src/vitalis/llm/routing.py` (modify), `src/vitalis/api/config.py` (modify), `src/vitalis/api/state.py` (modify), `src/vitalis/api/schemas.py` (modify), `.env.example` (modify), `tests/test_config_and_security.py` (modify)
- **Do Not Touch:** Hand-editing `apps/web/src/api/schema.generated.ts` (run generator instead).
- **Exact Spec:**
  1. Implement `Table A`: update `configs/models.yaml` to `schema_version: 3`, `base_url: http://127.0.0.1:9379/v1`, and 3 roles (`chat`, `synthesis`, `vision`) defaulting to `medgemma-2-e4b-it`.
  2. Update `RoleConfig` in `routing.py` with `supports_native_tools: bool = False`, `supports_vision: bool = False` (keeping `top_p: float | None = 0.9`, `top_k: int | None = 40`). Support loading both v2 and v3 YAML.
  3. Update default `lms_base_url` to `"http://127.0.0.1:9379/v1"` in `config.py`, `routing.py`, and `.env.example`.
  4. In `state.py:build_state()`: resolve base URL using `Table A` precedence (`llm_settings.json` > explicit `"lms_base_url" in settings.model_fields_set` > `router.base_url` > default). Update `_apply_llm_overrides()` to apply `model/top_p/top_k/max_tokens` to `("chat", "synthesis", "vision")` while pinning `vision.temperature = 0.0`.
  5. Update `max_tokens` default to `1536` in `schemas.py:323,333` and regenerate `schema.generated.ts`.
  6. Add unit tests verifying precedence order, v2 YAML backward compatibility, and `vision.temperature == 0.0` pinning after UI override.
- **Repo Traps:** `INV-7` (run `gen_api_types.py`), `state.py:157,238` `lms_api_key` URL equality check.
- **Verification Gate:** `python scripts/gen_api_types.py && python scripts/gen_api_types.py --check && pytest tests/test_config_and_security.py tests/test_llm_policy_and_assistant.py tests/test_api_e2e.py -q` -> exit `0`.

#### Task 1.3: Harden `LLMGateway` (Inventory Cache, Native Tools, Multimodal Scrub, `<thought>` Strip)
- **Depends On:** Task 1.2
- **Read First:** [client.py](../src/vitalis/llm/client.py)
- **Files:** `src/vitalis/llm/client.py` (modify), `tests/test_llm_policy_and_assistant.py` (modify)
- **Do Not Touch:** `src/vitalis/importers/*`, `src/vitalis/analytics/*`
- **Exact Spec:**
  1. Change `LLMGateway.__init__` default `base_url` to `"http://127.0.0.1:9379/v1"`.
  2. Add 30s monotonic TTL cache on `inventory()` (`_inventory_cache: tuple[float, list[str]] | None`), invalidated on any `GatewayError`.
  3. Update `_scrub_messages()` to preserve `tool_calls`, `tool_call_id`, `name`, and OpenAI multimodal content arrays (`[{"type": "text", ...}, {"type": "image_url", ...}]`): scrub text blocks and tool-call string arguments; pass `image_url` data URIs untouched (never regex-scan base64 pixels).
  4. Add `strip_reasoning_tags(text: str) -> str` removing `<think>...</think>`, `<thought>...</thought>`, `<|thought|>...<|/thought|>`, and unclosed trailing `<thought>`/`<think>` blocks. Call it in `complete()`, `_extract_json_obj()`, and `complete_with_tools()`. Ignore `message.reasoning_content` when extracting final `content`.
  5. Extend `CompletionResult` with `tool_calls: list[dict[str, Any]] = field(default_factory=list)` and add `async def complete_with_tools(*, role, messages, tools, temperature=None, max_tokens=None) -> CompletionResult` that sends OpenAI `tools` when `cfg.supports_native_tools` is true; on HTTP 400/422 or malformed HTTP 200 tool output, caller falls back cleanly to `complete_structured()`.
  6. Add `httpx.MockTransport` unit tests for inventory caching, multimodal scrubbing, unclosed `<thought>` stripping, and native `tool_calls` + 400 fallback.
- **Repo Traps:** `INV-3` (`ensure_loopback_url` remains enforced), `INV-4`.
- **Verification Gate:** `pytest tests/test_llm_policy_and_assistant.py -q && ruff check src/vitalis/llm` -> exit `0`.

#### Task 1.4: Frontend `LLMSettingsPanel` LiteRT-LM Preset & Setup Docs
- **Depends On:** Task 1.2
- **Read First:** [LLMSettingsPanel.tsx](../apps/web/src/components/LLMSettingsPanel.tsx), [strings.ts](../apps/web/src/i18n/strings.ts#L210-L245), [local-llm-setup.md](./local-llm-setup.md)
- **Files:** `apps/web/src/components/LLMSettingsPanel.tsx` (modify), `apps/web/src/i18n/strings.ts` (modify), `docs/local-llm-setup.md` (modify), `AGENTS.md` (modify — update `:1234` example in Engineering Invariant #2 to `:9379` LiteRT-LM default)
- **Do Not Touch:** `apps/web/src/demo/*`
- **Exact Spec:**
  1. Update `LLMSettingsPanel.tsx` defaults to `http://127.0.0.1:9379/v1`, model `'medgemma-2-e4b-it'`, `maxTokens` `1536`, and auto-select check `(!model || model === 'local-model' || model === 'medgemma-2-e4b-it')`.
  2. Add quick-preset button `LiteRT-LM (:9379)` alongside `LM Studio (:1234)` and `Ollama (:11434)`.
  3. Add `Table G` keys (`llmPresetLiteRt`, updated `llmBaseUrlTip`) to BOTH `en` and `es` in `strings.ts`.
  4. Document `litert-lm serve` + `litert-community/medgemma-2-e4b-it-litert-lm` + `hf auth login` in `docs/local-llm-setup.md`.
- **Repo Traps:** `INV-7` (EN/ES parity).
- **Verification Gate:** `npm --prefix apps/web run typecheck && npm --prefix apps/web run build && pytest tests/test_architecture_guards.py -q` -> exit `0`.

---

### 6.3 Phase 2: Hybrid PHA Standard Mode & Re-Implemented Research Preview

#### Task 2.1: Offline `ReferenceCatalog.search()` + `AnalyticsPlan` DSL Compiler
- **Depends On:** Task 0.1
- **Read First:** [references/catalog.py](../src/vitalis/references/catalog.py), `src/vitalis/llm/tools.py`, [packet.py](../src/vitalis/analytics/packet.py#L311-L350)
- **Files:** `src/vitalis/references/catalog.py` (modify), `src/vitalis/llm/structured.py` (modify), `src/vitalis/llm/tools.py` (modify), `tests/test_llm_policy_and_assistant.py` (modify)
- **Do Not Touch:** `src/vitalis/analytics/*`
- **Exact Spec:**
  1. Add `ReferenceCatalog.search(query: str, *, language: str = "en", limit: int = 5) -> list[ReferenceEntry]` in `references/catalog.py` using accent-folded token-overlap scoring over `topic_id`, localized title, and summary (pure Python, zero network, ~25 lines).
  2. Add `AnalyticsPlan`, `PhaStageTrace`, and unified `AssistantMode` (`Table D` & `Table E`) in `llm/structured.py`, and add `"execute_analytics_plan"` to `ToolCallSpec.name`.
  3. Implement `execute_analytics_plan` in `llm/tools.py`: validates `AnalyticsPlan`, compiles `weekday_split`, `weekly`/`monthly` rollups, `series_summary` (with median/IQR/p10/p90), `period_compare`, `peak_month`, `correlations`, `labs_history`, `artifact_telemetry`, and `search_references` (returning `ref1..refN` with allowlisted URLs). Cap returned rows `<= 60`.
  4. Fix `_build_evidence_rows` in `llm/tools.py` to build rows from `payload["findings"]` (already priority-sorted by `narrative_input()`) instead of raw `packet.findings[:18]`, eliminating `unknown_evidence_ids` mismatches.
- **Repo Traps:** `INV-2` (`ref1..refN` never added to data `evidence_ids`), `INV-4`.
- **Verification Gate:** `pytest tests/test_llm_policy_and_assistant.py tests/test_architecture_guards.py -q && ruff check src tests` -> exit `0`.

#### Task 2.2: Hybrid Deterministic-First PHA Standard Mode
- **Depends On:** Tasks 1.1, 1.3, 2.1
- **Read First:** `src/vitalis/llm/assistant.py`, `src/vitalis/llm/tools.py`, [prompts.py](../src/vitalis/llm/prompts.py), [fallback.py](../src/vitalis/llm/fallback.py)
- **Files:** `src/vitalis/llm/pha_standard.py` (create), `src/vitalis/llm/assistant.py` (modify), `src/vitalis/llm/prompts.py` (modify), `tests/test_llm_policy_and_assistant.py` (modify)
- **Do Not Touch:** `src/vitalis/llm/research_loop.py`
- **Exact Spec:**
  1. Create `pha_standard.py` with:
     - Deterministic intent router mapping question tokens + catalog EN/ES labels to an `AnalyticsPlan` + `ReferenceCatalog.search()` (emits `stage_traces` via optional `on_stage` callback).
     - **Offline Zero-LLM Path (`gateway is None` or `GatewayError`)**: executes the routed `AnalyticsPlan` + `ReferenceCatalog.search()` directly to render multi-metric, multi-chart deterministic answers (replacing raw substring matching in `fallback.py`).
     - **Online LLM Path**: tries native `complete_with_tools()` when `chat.supports_native_tools` is true; on fallback or mock JSON-schema runtimes, executes the existing `ChatDecision` loop (deduplicating identical `(name, arguments)` tool calls so existing 2-turn mocked tests in `test_llm_policy_and_assistant.py:149-208` keep passing with `len(tool_traces) == 1`). Keep system prompt prefix byte-identical for KV-cache reuse.
     - Enforce hard turn budget: max 2 tool rounds + 1 synthesis + max 1 Gate 2 surgical repair (passing exact violation diff); fallback to deterministic answer if still non-compliant.
  2. Wire `run_assistant_chat(..., on_stage=None)` in `assistant.py` to call `pha_standard.py` when `research_preview=False`.
- **Repo Traps:** Must keep `test_mocked_multiturn_tool_loop_scrubber_and_deterministic_fallback` (`test_llm_policy_and_assistant.py:149-208`) passing without weakening assertions; `INV-1`, `INV-2`.
- **Verification Gate:** `pytest tests/test_llm_policy_and_assistant.py tests/test_review_regressions.py -q && ruff check src tests` -> exit `0`.

#### Task 2.3: Re-Implemented PHA Research Preview (4 Pillars + Reflective Data Companion)
- **Depends On:** Task 2.2
- **Read First:** `src/vitalis/llm/research_loop.py`, [prompts.py](../src/vitalis/llm/prompts.py#L103-L262), [structured.py](../src/vitalis/llm/structured.py#L144-L198)
- **Files:** `src/vitalis/llm/pha_research.py` (create), `src/vitalis/llm/structured.py` (modify), `src/vitalis/llm/prompts.py` (modify), `src/vitalis/llm/assistant.py` (modify), `src/vitalis/api/schemas.py` (modify), `tests/test_llm_policy_and_assistant.py` (modify)
- **Do Not Touch:** Hand-editing `schema.generated.ts`; do NOT bump `RESEARCH_PREVIEW_NOTICE_VERSION` (keeps `"1.0"` across all 6 synced sites since legal non-medical disclaimer scope is unchanged).
- **Exact Spec:**
  1. Add optional fields (`default_factory=list`) to `ResearchPreviewDraft`, `ResearchPreviewAnswer`, and `ResearchPreviewPayload` per `Table D`: `reflective_notes: list[str]`, `data_quality_notes: list[str]`, `stage_traces: list[PhaStageTrace]`. Also add `stage_traces: list[PhaStageTrace] = []` to `AssistantResult` and `AssistantChatResponse`, and unify `AssistantMode` across `structured.py` and `schemas.py`.
  2. Implement `run_pha_research_preview(...)` in `pha_research.py` executing 5 observable stages (emitting `on_stage` events):
     - `orchestrator` (deterministic): classifies exploratory journey (`data_exploration`, `biomarker_context`, `longitudinal_pattern`, `methodological_inquiry`) and builds pre-flight `AnalyticsPlan`.
     - `data_science` (deterministic): runs `inspect_data_artifacts` (`a1`) + pre-flight `AnalyticsPlan` (populating `allowed_numbers`, `slot_map`, `charts`).
     - `domain_expert` (deterministic retrieval): runs `ReferenceCatalog.search()` for relevant allowlisted topics (`ref1..refN`).
     - `reflective_companion` + synthesis (LLM, `<= 1` optional tool hop + `1` synthesis call with KV-cached prefix, temp capped `<= 0.4`): emits `ResearchChatDecision` covering Observed Data, Qualitative Falsifiable Hypotheses + Counter-Evidence, Educational Literature Bridges, and **Reflective Data Companion & Visit-Prep** (`reflective_notes`, `data_quality_notes`, `questions_for_professional` ending in `?`). Prompt explicitly includes anti-clinical-prior few-shot examples for MedGemma 2.
     - `reflection` (deterministic Gate 2 critic): runs `validate_research_preview()` (updated to validate `reflective_notes` & `data_quality_notes` through `verify_experimental_compliance()` too) + `contains_pii()`; allows at most `1` surgical repair call (`<= 4` LLM calls hard cap), else returns `mode="experimental_blocked"`.
  3. Regenerate `schema.generated.ts` and add tests for all 5 stages, Reflective Data Companion Gate 2 enforcement (blocking veiled prescriptions in `reflective_notes`/`questions_for_professional`), and backward compatibility with `test_experimental_research_preview_gates_and_4_lane_hydration`.
- **Repo Traps:** `INV-1`, `INV-2`, `INV-7` (`gen_api_types.py --check`), `temp <= 0.4` assertion at `test_llm_policy_and_assistant.py:372`.
- **Verification Gate:** `python scripts/gen_api_types.py && python scripts/gen_api_types.py --check && pytest tests/test_llm_policy_and_assistant.py tests/test_api_e2e.py -q` -> exit `0`.

#### Task 2.4: Immediate Progressive SSE + Evolved Research Workbench UI & `localStorage` Notebook
- **Depends On:** Task 2.3
- **Read First:** [routers/assistant.py](../src/vitalis/api/routers/assistant.py#L165-L365), [client.ts](../apps/web/src/api/client.ts#L310-L365), [DataAssistantPage.tsx](../apps/web/src/pages/DataAssistantPage.tsx), [ResearchPreviewCard.tsx](../apps/web/src/components/ResearchPreviewCard.tsx), [ResearchNotebookDrawer.tsx](../apps/web/src/components/ResearchNotebookDrawer.tsx)
- **Files:** `src/vitalis/api/routers/assistant.py` (modify), `apps/web/src/api/client.ts` (modify), `apps/web/src/pages/DataAssistantPage.tsx` (modify), `apps/web/src/components/ResearchPreviewCard.tsx` (modify), `apps/web/src/components/ResearchNotebookDrawer.tsx` (modify), `apps/web/src/i18n/strings.ts` (modify)
- **Do Not Touch:** `apps/web/src/api/schema.generated.ts` by hand.
- **Exact Spec:**
  1. Refactor `POST /v1/assistant/chat/stream` in `routers/assistant.py` per `Table C`: keep the `403 research_preview_consent_required` check **before** returning `StreamingResponse`; run `_run_chat_turn` in an `asyncio.create_task` feeding an `asyncio.Queue` with 10s `: keepalive\n\n` pings, `stage` events, `delta` chunks, `done`, and `error` events, cancelling the task on `await request.is_disconnected()`.
  2. Update `api.chatStream` in `client.ts` to accept optional `onStage?: (ev: { stage: string; status: string; summary: string }) => void` and reject cleanly on `event === 'error'`.
  3. In `DataAssistantPage.tsx`: display live PHA stage stepper while `busy`, and persist `pinnedNotes` to `localStorage` (`vitalis.research_notebook.v1`, safe try/catch JSON parse, excluded from archive/LLM).
  4. In `ResearchPreviewCard.tsx`: render the new **Reflective Data Companion** & **Data Quality Notes** subsection (when non-empty) and collapsible PHA stage trace pills alongside the existing 4 lanes + Gate-2 Audit Badge.
  5. Add all `phaStage*`, `rpReflectiveTitle`, `rpDataQualityTitle` EN/ES keys (`Table G`) to `strings.ts`.
- **Repo Traps:** `INV-7` (EN/ES parity + keep `demo/api.ts` compatible with optional `onStage?`).
- **Verification Gate:** `pytest tests/test_api_e2e.py -q && npm --prefix apps/web run typecheck && npm --prefix apps/web run build` -> exit `0`.

---

### 6.4 Phase 3: MDT Extraction, LOINC Terminology & FHIR R4 Import

#### Task 3.1: Importer Fixes, `LabObservation.source_name`, `lab_review_queue` Migration & FHIR R4 Upgrade
- **Depends On:** Task 0.2
- **Read First:** [aggregation.py](../src/vitalis/importers/aggregation.py), [google_export/importer.py](../src/vitalis/importers/google_export/importer.py#L260-L290), [renpho_csv.py](../src/vitalis/importers/renpho_csv.py#L180-L212), [fhir_bundle.py](../src/vitalis/importers/fhir_bundle.py), [db.py](../src/vitalis/canonical/db.py#L56-L70,L131-L155,L466-L659), [schema.sql](../src/vitalis/canonical/schema.sql#L109-L133)
- **Files:** `src/vitalis/importers/aggregation.py` (modify), `src/vitalis/importers/google_export/importer.py` (modify), `src/vitalis/importers/renpho_csv.py` (modify), `src/vitalis/importers/fhir_bundle.py` (modify), `src/vitalis/canonical/schema.sql` (modify), `src/vitalis/canonical/db.py` (modify), `tests/test_importers.py` (modify), `tests/test_units_and_db.py` (modify)
- **Do Not Touch:** `src/vitalis/llm/*`
- **Exact Spec:**
  1. Add `"mvpa.minutes"` to `SUM_METRICS` in `importers/aggregation.py`.
  2. Fix `google_export/importer.py:273` falsy-zero bug (`fp_val if fp_val is not None else int_val`).
  3. Fix `renpho_csv.py:194` date parsing to prefer `%d/%m/%Y` when Spanish headers are detected (preserving unambiguous US formats).
  4. Apply `Table B` updates to `schema.sql` and `db.py`: guarded `ALTER TABLE lab_review_queue ADD COLUMN IF NOT EXISTS` (`if "lab_review_queue" in tables:`), `LabObservation.source_name`, and updated `add_lab_extractions()`/`list_lab_extractions()`.
  5. Upgrade `fhir_bundle.py`: skip `Observation.status in {"entered-in-error", "cancelled", "preliminary"}`; unpack `Observation.component[]` (e.g., BP `85354-9` -> `8480-6` + `8462-4`); index `DiagnosticReport` panels; route `metric.category == "labs"` into `LabObservation(..., source_name="fhir_bundle", report_id=diag_report_id or f"fhir-{sha[:12]}")` and non-lab metrics into `obs_numeric`. Set `report.daily_rows_written = (store.replace_source_days(...) if observations else 0) + (store.insert_lab_observations(...) if lab_observations else 0)` so `test_fhir_bundle_file_importer_and_synthetic_examples_pack` (`assert fhir_rep.daily_rows_written == 1`) passes.
  6. Add unit tests for BP `component[]`, `entered-in-error` filtering, `fpVal=0.0`, v2-to-migrated `lab_review_queue`, and `BY NAME` archive restore.
- **Repo Traps:** `INV-4`, `INV-6`, `INV-8` (keep `examples/synthetic-exports/` `< 200 KiB`; no `.db`/`.sqlite` files in tests).
- **Verification Gate:** `pytest tests/test_importers.py tests/test_units_and_db.py tests/test_architecture_guards.py -q && ruff check src tests` -> exit `0`.

#### Task 3.2: Expanded `loinc-seed.csv` & 3-Stage Offline Terminology Mapper + 1-Click Fuzzy Chips
- **Depends On:** Task 3.1
- **Read First:** [loinc-seed.csv](../data/loinc-seed.csv), [catalog.py](../src/vitalis/canonical/catalog.py), [lab_pdf.py](../src/vitalis/importers/lab_pdf.py#L73-L267), [LabsPage.tsx](../apps/web/src/pages/LabsPage.tsx)
- **Files:** `data/loinc-seed.csv` (modify), `src/vitalis/canonical/terminology.py` (create), `src/vitalis/canonical/catalog.py` (modify), `src/vitalis/api/state.py` (modify), `src/vitalis/importers/lab_pdf.py` (modify), `apps/web/src/pages/LabsPage.tsx` (modify), `apps/web/src/i18n/strings.ts` (modify), `tests/test_importers.py` (modify)
- **Do Not Touch:** `src/vitalis/llm/*`
- **Exact Spec:**
  1. Expand `data/loinc-seed.csv` to `>= 120` bilingual EN/ES/CA marker synonyms mapped to valid `metric_id`s in `metrics-catalog.csv`.
  2. Update `load_catalog(path, loinc_seed_path=None)` in `catalog.py` to auto-load sibling `loinc-seed.csv` when present (and pass `settings.loinc_seed_path` in `state.py:193`), merging seed synonyms into `alias_index()` (`lab_pdf` namespace).
  3. Create `src/vitalis/canonical/terminology.py` with `map_marker(raw_name, catalog, loinc_hint=None) -> TerminologyMatch`: Stage 1 exact LOINC (`conf=1.0`) -> Stage 2 exact normalized alias (`conf=1.0`) -> Stage 3 deterministic token-Jaccard + `difflib.SequenceMatcher` top-3 suggestions (`score >= 0.55`, NEVER auto-assigns `metric_id`; populates `suggested_mappings`).
  4. Update `LabCandidate`/`LabExtraction` in `lab_pdf.py` (`loinc_code`, `suggested_mappings`, `extraction_method`) and wire `map_marker()` in `_build_candidate()`.
  5. In `LabsPage.tsx`, render clickable 1-click suggestion chips for unmapped pending rows (`confirmLabs({ ids: [id], metric_id: s.metric_id })`) and add `labsSuggestedMappings` EN/ES keys to `strings.ts`.
- **Repo Traps:** `INV-5`, `INV-7`.
- **Verification Gate:** `pytest tests/test_importers.py tests/test_units_and_db.py -q && npm --prefix apps/web run typecheck && npm --prefix apps/web run build` -> exit `0`.

#### Task 3.3: Opt-In Sandboxed Multimodal Lab Vision (Protocol DI + PII Redaction + HITL)
- **Depends On:** Tasks 1.3, 3.2
- **Read First:** [lab_pdf.py](../src/vitalis/importers/lab_pdf.py), [lab_qc.py](../src/vitalis/importers/lab_qc.py), [routers/labs.py](../src/vitalis/api/routers/labs.py), [LabsPage.tsx](../apps/web/src/pages/LabsPage.tsx), [Layout.tsx](../apps/web/src/components/Layout.tsx)
- **Files:** `src/vitalis/importers/lab_vision.py` (create), `src/vitalis/llm/vision_extract.py` (create), `src/vitalis/api/routers/labs.py` (modify), `src/vitalis/api/schemas.py` (modify), `apps/web/src/api/client.ts` (modify), `apps/web/src/pages/LabsPage.tsx` (modify), `apps/web/src/components/Layout.tsx` (modify), `apps/web/src/i18n/strings.ts` (modify), `tests/test_importers.py` (modify)
- **Do Not Touch:** `pyproject.toml` (use PyMuPDF exclusively for image decoding; zero Pillow dependency).
- **Exact Spec:**
  1. Create `src/vitalis/importers/lab_vision.py` defining pure-Python `LabVisionExtractor(Protocol)` (`async def extract_rows(file_bytes: bytes, ext: str, *, max_pages: int = 5) -> list[RawVisionRow]`) + `RawVisionRow` dataclass (zero `httpx`/`vitalis.llm` imports).
  2. Create `src/vitalis/llm/vision_extract.py` implementing `LoopbackVisionLabExtractor`:
     - Opens `.pdf/.png/.jpg/.jpeg/.webp` via `pymupdf.open(stream=file_bytes, filetype=ext)`.
     - Enforces decompression bomb guard (`page.rect.width * page.rect.height <= 25_000_000` **before** `get_pixmap()`), max `<= 5` pages, longest edge downscaled `<= 1024px`.
     - For PDFs with an embedded text layer, runs `scrubber` patterns over `page.get_text("words")` and applies opaque black PyMuPDF redactions (`page.add_redact_annot()` + `page.apply_redactions()`) before rasterizing.
     - Calls `gateway.complete_structured(role="vision", temperature=0.0, schema_model=VisionPageDraft)` **1 page per call** for verbatim transcription only.
     - Runs `scrub()` on every returned string field. Never writes image bytes to disk/DuckDB/audit log.
  3. In `routers/labs.py`: accept `.pdf/.png/.jpg/.jpeg/.webp` (`<= 25 MiB`) + `use_vision: bool = Form(False)`. Run `extract_lab_report()` first on PDFs; trigger `LoopbackVisionLabExtractor` ONLY when `use_vision=True` AND (image upload OR `len(extraction.candidates) == 0`). Image upload with `use_vision=False` returns `422 vision_opt_in_required`; unreachable LLM returns `503 vision_llm_unavailable`. Route every vision row through `_build_candidate()` (capped `extract_confidence <= 0.75`, tagged `"vision_extracted"`, `needs_review=True`) + **one** `apply_lab_qc()` call (do NOT double-call on PyMuPDF extractions). Forward `extraction_method`, `loinc_code`, `suggested_mappings` into `add_lab_extractions()` and `LabUploadResponse`.
  4. Update `client.ts:uploadLabPdf(file, useVision = false)`, add opt-in checkbox + privacy notice (`Table G`) and `demoMode` read-only guard in `LabsPage.tsx`, and hide `StatusBadge` LLM link in `demoMode` inside `Layout.tsx`. Regenerate `schema.generated.ts`.
  5. Add mocked tests for image bomb rejection, PDF PII redaction, `422`/`503` error codes, mandatory `needs_review=True`, and `test_architecture_guards.py`.
- **Repo Traps:** `INV-4`, `INV-5`, `INV-7`; do NOT double-call `apply_lab_qc()`.
- **Verification Gate:** `python scripts/gen_api_types.py && python scripts/gen_api_types.py --check && pytest tests/test_importers.py tests/test_architecture_guards.py tests/test_api_e2e.py -q && npm --prefix apps/web run typecheck && npm --prefix apps/web run build` -> exit `0`.

---

### 6.5 Phase 4: Vercel Demo Tier 0 Parity

#### Task 4.1: 5-Table DuckDB-WASM Demo, Live Deterministic SQL Tools & TS Policy Parity
- **Depends On:** Tasks 1.1, 2.4, 3.1, 3.3
- **Read First:** [build_vercel_demo.py](../scripts/build_vercel_demo.py), [demo/duckdb.ts](../apps/web/src/demo/duckdb.ts), [demo/api.ts](../apps/web/src/demo/api.ts), [vite.config.ts](../apps/web/vite.config.ts), [test_vercel_demo.py](../tests/test_vercel_demo.py)
- **Files:** `scripts/build_vercel_demo.py` (modify), `apps/web/src/demo/duckdb.ts` (modify), `apps/web/src/demo/localTools.ts` (create), `apps/web/src/demo/policy.ts` (create), `apps/web/scripts/check-policy-parity.ts` (create), `apps/web/src/demo/api.ts` (modify), `apps/web/vite.config.ts` (modify), `tests/test_vercel_demo.py` (modify)
- **Do Not Touch:** `src/vitalis/llm/policy.py`
- **Exact Spec:**
  1. In `build_vercel_demo.py`: export all 5 Parquet tables (`obs_numeric`, `metric`, `source_precedence`, `lab_observation`, `lab_panel`); precompute `/v1/assistant/summarize` in both `en` and `es` (and `plain_language=true`); remove duplicate `correlations` and 5x-repeated `compare?days=30` calls. Re-run script to refresh `apps/web/public/demo/`.
  2. In `demo/duckdb.ts`: load all 5 Parquet tables and create `obs_numeric_preferred` view matching [schema.sql](../src/vitalis/canonical/schema.sql#L170-L186).
  3. Create `demo/policy.ts` exporting pure `createPolicyEngine(rules)` consuming `data/compliance-rules.json` (add `server.fs.allow: ['../..']` in `vite.config.ts`) and create `apps/web/scripts/check-policy-parity.ts` reading `data/compliance-rules.json` + `tests/fixtures/compliance-golden.json` via `fs.readFileSync`.
  4. Create `demo/localTools.ts`: executes Gate 1 via `demo/policy.ts`, then answers arbitrary un-staged Standard Mode prompts using live DuckDB-WASM SQL over `obs_numeric_preferred` + `lab_observation` + `metric` (series stats, latest labs, peak month) with full disclaimers and ECharts payloads.
  5. Type-constrain `demoApi` in `demo/api.ts` against `typeof nativeApi` (fixing `testLlmConfig` `{ reachable: false, base_url: 'demo://offline', models: [], error: 'Demo mode' }` plus typed stubs for `uploadImport`, `manualEntry`, `uploadLabPdf`, `confirmLabs`, `rejectLabs`, `purgeAll`, `referenceFor`, and `chatStream` `onStage?`).
  6. Update `tests/test_vercel_demo.py` to assert all 5 Parquet files exist and pass `mode in {"research_preview", "llm"}`.
- **Repo Traps:** `INV-2`, `INV-7` (`demoApi` Proxy fallthrough).
- **Verification Gate:** `python scripts/build_vercel_demo.py && pytest tests/test_vercel_demo.py -q && node --experimental-strip-types apps/web/scripts/check-policy-parity.ts && npm --prefix apps/web run typecheck && npm --prefix apps/web run build && npm --prefix apps/web run build:demo` -> exit `0`.

---

### 6.6 Phase 5: Optional Spike-Gated Extensions

#### Task 5.1 (Optional, Gated by `SPIKE-1..5`): Opt-In Browser MedGemma 2 E4B (`.litertlm`) via WebGPU
- **Depends On:** Task 4.1 AND verified PASS on all 5 gates in Section 4.2 (`SPIKE-1..5`)
- **Read First:** [vercel.json](../vercel.json), [vite.config.ts](../apps/web/vite.config.ts), `apps/web/src/demo/api.ts`, `apps/web/src/demo/policy.ts`, `apps/web/src/demo/localTools.ts`
- **Files:** `vercel.json` (modify), `apps/web/vite.config.ts` (modify), `apps/web/package.json` (modify — add `@litert-lm/core`), `apps/web/src/demo/webgpuWorker.ts` (create), `apps/web/src/demo/webgpuEngine.ts` (create), `apps/web/src/demo/api.ts` (modify), `apps/web/src/pages/DataAssistantPage.tsx` (modify), `apps/web/src/i18n/strings.ts` (modify)
- **Do Not Touch:** `src/vitalis/*`
- **Exact Spec:**
  1. Add `Cross-Origin-Opener-Policy: same-origin` and `Cross-Origin-Embedder-Policy: credentialless` headers to `vercel.json` and `vite.config.ts` (`server.headers` & `preview.headers`).
  2. Implement `webgpuEngine.ts` + `webgpuWorker.ts` using dynamic `import('@litert-lm/core')` gated strictly inside `if (demoMode)` (`0 KB` added to desktop `npm run build`).
  3. Run pre-flight hardware + OPFS probe (`navigator.gpu.requestAdapter()`, `maxBufferSize`, `shader-f16`, `navigator.storage.estimate()` requiring `>= 6 GiB` free).
  4. Provide two BYOM loaders: (a) local `.litertlm` `<input type="file">` chunk-streamed into OPFS (never `file.arrayBuffer()`) with clear-cache button; (b) optional volatile-memory-only user HF read token (never written to `localStorage`/`sessionStorage`).
  5. Wrap every in-browser MedGemma 2 generation in `demo/policy.ts` Gate 1 + Gate 2 (numeric allow-list from `localTools.ts` DuckDB-WASM) with automatic fallback to Tier 0 on OOM/error/abort.
- **Repo Traps:** `INV-2`, `INV-4` (zero weights committed), `INV-7` (`package-lock.json` updated via `npm install`, EN/ES keys `demoWebGpuBtn`, `demoWebGpuLoadFile`).
- **Verification Gate:** `node --experimental-strip-types apps/web/scripts/check-policy-parity.ts && npm --prefix apps/web run typecheck && npm --prefix apps/web run build && npm --prefix apps/web run build:demo` -> exit `0`.

#### Task 5.2 (Optional): Deterministic FHIR R4 Bundle Export (`GET /v1/export/fhir`)
- **Depends On:** Task 0.2, Task 3.1
- **Read First:** [routers/admin.py](../src/vitalis/api/routers/admin.py), [security.py](../src/vitalis/api/security.py), [PrivacyPage.tsx](../apps/web/src/pages/PrivacyPage.tsx)
- **Files:** `src/vitalis/canonical/fhir_export.py` (create), `src/vitalis/api/routers/admin.py` (modify), `apps/web/src/api/client.ts` (modify), `apps/web/src/demo/api.ts` (modify), `apps/web/src/pages/PrivacyPage.tsx` (modify), `apps/web/src/i18n/strings.ts` (modify), `tests/test_importers.py` (modify), `tests/test_config_and_security.py` (modify)
- **Do Not Touch:** `src/vitalis/analytics/body_model.py` (Digital Twin is excluded from all exports).
- **Exact Spec:**
  1. Create `canonical/fhir_export.py`: rule-based (zero LLM) conversion of `obs_numeric_preferred` + confirmed `lab_observation` + `lab_panel` into HL7 FHIR R4 `Bundle` (`type: "collection"`) with LOINC `http://loinc.org` and UCUM `http://unitsofmeasure.org`. Omit `device_id` and Digital Twin data completely.
  2. Expose `GET /v1/export/fhir` in `routers/admin.py` (`media_type="application/fhir+json"`, audited as `fhir_export`). Protected automatically by `security.py:60` prefix guard.
  3. Add `PrivacyPage.tsx` download button calling `downloadBlob('/v1/export/fhir', 'vitalis-fhir-r4.json', true)` (hidden in `demoMode`) + `exportFhirBtn` EN/ES keys.
  4. Add round-trip test (export -> re-import into fresh `DuckDBStore` with zero duplicate rows) and CSRF `403`/`200` test.
- **Repo Traps:** `INV-6` (`needsCsrf = true` on `downloadBlob`), `INV-7`.
- **Verification Gate:** `pytest tests/test_importers.py tests/test_config_and_security.py -q && npm --prefix apps/web run typecheck && npm --prefix apps/web run build && npm --prefix apps/web run build:demo` -> exit `0`.

---

## 7. End-of-Milestone Verification Protocol

Run the full gate below after completing each Phase (all commands must exit `0`):

```bash
# 1. Backend unit, compliance, importer, E2E, demo, and AST architecture guards
pytest

# 2. Python static lint & formatting (Python 3.12+ rules)
ruff check .
ruff format --check .

# 3. Repository hygiene & secret/banned-artifact scanner
python scripts/security_review.py

# 4. FastAPI OpenAPI -> TypeScript schema sync check
python scripts/gen_api_types.py --check

# 5. Cross-language Gate 1 / Gate 2 compliance parity (Phase 4+)
node --experimental-strip-types apps/web/scripts/check-policy-parity.ts

# 6. Frontend strict typecheck (EN/ES i18n + DemoApi parity), desktop build, and Vercel demo build
npm --prefix apps/web run typecheck
npm --prefix apps/web run build
npm --prefix apps/web run build:demo
```
