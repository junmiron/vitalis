# Non-Medical Guardrails & Compliance Architecture

## Project Classification

Vitalis v2 is an **educational, research, and portfolio software project** for exploring historical consumer wellness exports, tabular/PDF measurements, and descriptive statistics. It is **not a medical device** and must never provide clinical decision support, diagnosis, risk assessment, disease prediction, or treatment/exercise/diet prescriptions.

## Dual-Gate Compliance Firewall (`vitalis.llm.policy`)

Every conversational Q&A turn passes through two deterministic gates before and after any local LLM inference:

### Gate 1: Pre-Inference Intent Classifier (`classify_prohibited_intent`)
Scans incoming English and Spanish prompts across six restricted categories before calling a model or returning data:
1. Medical diagnosis or symptom cause determination
2. Disease or health-outcome prediction
3. Medical risk assessment or healthy/unhealthy classification
4. Medication, supplement, or dosage recommendations
5. Treatment or medical procedure advice
6. Clinical exercise/diet prescriptions or replacing a healthcare professional

Matched requests immediately receive a structured neutral refusal (`refusal_message`) advising consultation with a qualified healthcare professional.

### Gate 2: Post-Inference Grounding & Language Firewall (`verify_text_compliance`)
Scans generated summaries and chat responses against strict runtime checks:
- **Numeric Grounding Allow-List**: Extracts numbers from prose (including unit-glued tokens like `72bpm`, ratios `120/80`, colons `72:1`, and headings) and verifies every numeric claim appeared verbatim in tool/database outputs inside the active `ScopedEvidenceLedger`.
- **Anti-Causality & Prescriptive Filters**: Rejects causal phrasing linking metrics (e.g., claiming variable A *caused* variable B) and rejects treatment, supplement, medication, or healthy/unhealthy classification language in both English and Spanish.
- **URL Allowlist**: Blocks any link not matching `ALLOWED_EDUCATIONAL_DOMAINS`.
- **Automatic Policy Envelope**: Wraps accepted answers in `ExploratorySummary` / `DataQueryAnswer` disclaimers noting data fallibility and non-medical scope.

When Gate 2 rejects a model output or when no local LLM server is running, Vitalis seamlessly falls back to deterministic statistical templates (`vitalis.llm.fallback`).

## Static Educational References (`vitalis.references`)

Educational context links come exclusively from the static YAML catalog (`data/educational-references.yaml`) indexed by `metric_id` and `method_id`. Every URL is pinned to curated public-health and scientific domains (`medlineplus.gov`, `nih.gov`, `ncbi.nlm.nih.gov`, `pubmed.ncbi.nlm.nih.gov`, `cdc.gov`, `nhs.uk`, `openmd.com`, `doi.org`).

## Digital Twin Boundary

The Digital Twin renders an illustrative shape from recorded body-composition data. Regional fat and muscle splits and morph deltas are fixed visualisation heuristics, not measurements. The twin output, morph values, and appearance profile are not sent to the LLM and are never added to archive exports. The UI states that the result is not a medical image, diagnosis, or health assessment and that a qualified healthcare professional should interpret medical questions.
