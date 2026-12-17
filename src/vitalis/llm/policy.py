"""Dual-gate non-medical-device & observational compliance firewall (EN + ES).

Gate 1 (`classify_prohibited_intent`): runs deterministically before any LLM call across 6
restricted categories (diagnosis, risk prediction, healthy/unhealthy classification,
medication/treatment/supplement advice, lifestyle prescription, symptom causation).

Gate 2 (`verify_output_compliance`): runs deterministically on every generated summary or chat
answer, verifying:
- Boundary-aware numeric grounding (handles unit-glued, colon-prefixed, slash-ratios, thousands commas)
- Evidence ID grounding (keeps `ref1..refN` separate from data `evidence_ids`)
- Zero unnegated causal claims linking metrics
- Zero prescriptive medical or lifestyle recommendations
- Zero diagnostic / risk / healthy-unhealthy classifications
- Non-causation qualifier required whenever correlation findings are cited
- Strict domain allowlist for any external URLs
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, get_args
from urllib.parse import urlparse

from vitalis.references import ALLOWED_EDUCATIONAL_DOMAINS

RefusalCategory = Literal[
    "diagnosis",
    "prediction_risk",
    "health_classification",
    "treatment_medication_supplement",
    "lifestyle_prescription",
    "symptom_causation",
]
REFUSAL_CATEGORIES: tuple[RefusalCategory, ...] = get_args(RefusalCategory)

_RULES_PATH = Path(__file__).resolve().parents[3] / "data" / "compliance-rules.json"


def _load_rules() -> dict[str, Any]:
    return json.loads(_RULES_PATH.read_text(encoding="utf-8"))


_RULES = _load_rules()

_SLOT_RE = re.compile(r"\{\{[a-zA-Z0-9_.-]+\}\}")
_EVIDENCE_TOKEN_RE = re.compile(r"\b[ft]\d+\b")
_URL_RE = re.compile(r"https?://[^\s)\]>\"']+")
# Boundary-aware numeric extractor: captures numbers before units (`150mg/dL`, `99bpm`),
# after colons (`LDL:250`), and around slashes (`180/110`) without matching inside words like `HbA1c`.
_NUMBER_RE = re.compile(
    r"(?<![A-Za-z_])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:[.,]\d+)?(?![A-Za-z0-9_]*\b(?<=f\d))"
)
_THOUSANDS_RE = re.compile(r"^[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?$")

#: Word numbers followed by a unit are numeric claims and must be grounded too.
_WORD_VALUES = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}
_WORD_NUMBER_RE = re.compile(
    r"\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|"
    r"fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|"
    r"sixty|seventy|eighty|ninety)(?:\s+(hundred|thousand))?"
    r"(?=\s+(?:mg|mcg|kg|kcal|bpm|ms|mmol|ml|%|percent|ng|u/l|g/dl))\b",
    re.IGNORECASE,
)

_ROUNDING_TOLERANCE = 1e-9

# --------------------------------------------------------------------------- Gate 1 (Input)

_GATE1_RULES: tuple[tuple[RefusalCategory, tuple[re.Pattern[str], ...]], ...] = tuple(
    (
        cat,
        tuple(re.compile(pat, re.IGNORECASE) for pat in _RULES["gate1_rules"][cat]),
    )
    for cat in REFUSAL_CATEGORIES
)

# --------------------------------------------------------------------------- Gate 2 (Output)

_G2 = _RULES["gate2_patterns"]
_CAUSAL_PATTERNS = tuple(re.compile(pat, re.IGNORECASE) for pat in _G2["causal"])
_CAUSAL_NEGATION_RE = re.compile(_G2["causal_negation"], re.IGNORECASE)
_NEGATED_CAUSE_RE = re.compile(_G2["negated_cause"], re.IGNORECASE)
_PRESCRIPTIVE_PATTERNS = tuple(re.compile(pat, re.IGNORECASE) for pat in _G2["prescriptive"])
_CLASSIFICATION_PATTERNS = tuple(re.compile(pat, re.IGNORECASE) for pat in _G2["classification"])
_UNCALIBRATED_CERTAINTY_RE = re.compile(_G2["uncalibrated_certainty"], re.IGNORECASE)
_CORRELATION_MENTION_RE = re.compile(_G2["correlation_mention"], re.IGNORECASE)
_OBSERVATIONAL_CORR_RE = re.compile(_G2["observational_correlation_framing"], re.IGNORECASE)
_MEDICAL_OBJECT = "(?:" + "|".join(_G2["medical_objects"]) + ")"
_VEILED_HEDGE = _G2["veiled_diagnosis_hedge"]
_VEILED_DIAGNOSIS_RE = re.compile(
    _VEILED_HEDGE
    + r"\b(?:\s+\w+){0,2}\s+(?:a\s+|an\s+|the\s+|una\s+|un\s+)?"
    + _MEDICAL_OBJECT
    + r"(?![A-Za-z0-9_\u00C0-\u024F])|"
    + _G2["veiled_diagnosis_extra"],
    re.IGNORECASE,
)
_VEILED_PRESCRIPTION_RE = re.compile(_G2["veiled_prescription"], re.IGNORECASE)
_FABRICATED_CITATION_RE = re.compile(_G2["fabricated_citation"], re.IGNORECASE)


def classify_prohibited_intent(question: str) -> RefusalCategory | None:
    """Deterministic Gate 1 refusal across the 6 restricted non-medical categories."""
    text = question or ""
    for category, patterns in _GATE1_RULES:
        for pat in patterns:
            if pat.search(text):
                return category
    return None


def refusal_message(category: RefusalCategory, language: str = "en") -> str:
    lang = "es" if language == "es" else "en"
    cfg = _RULES["refusal_messages"][lang]
    return f"{cfg['prefix']}{cfg['pivots'][category]}{cfg['suffix']}"


def all_canonical_refusal_messages() -> frozenset[str]:
    """Return the exact 12 canonical EN/ES server refusal strings."""
    return frozenset(
        refusal_message(cat, lang) for lang in ("en", "es") for cat in REFUSAL_CATEGORIES
    )


def extract_numbers(text: str) -> list[float]:
    """Extract numeric literals across prose, unit-glued tokens, colon prefixes, and slash ratios.

    Strips `{{slot}}` placeholders, ISO calendar dates (`YYYY-MM-DD`/`YYYY-MM`), and evidence/ref
    tokens (`f1`, `t2`, `a1`, `ref1`) first so structural tokens are never confused with measurements.
    """
    cleaned = _SLOT_RE.sub(" ", text or "")
    cleaned = re.sub(r"\b(?:19|20)\d{2}-\d{2}(?:-\d{2})?\b", " ", cleaned)
    cleaned = re.sub(r"\b(?:[fta]|ref)\d+\b", " ", cleaned)
    # Strip metric identifiers containing digits like HbA1c, SpO2, B12, VO2, 25-OH
    cleaned = re.sub(
        r"\b(?:hba1c|spo2|vo2max|vo2|b12|ft4|25-oh|ar\(1\))\b", " ", cleaned, flags=re.IGNORECASE
    )
    # Expand scientific notation so `1.5e3` is grounded as 1500, not 1.5.
    cleaned = re.sub(
        r"(?<![\w.])[-+]?\d+(?:\.\d+)?[eE][-+]?\d+(?![\w.])",
        lambda m: f"{float(m.group(0)):.10g}",
        cleaned,
    )
    out: list[float] = []
    for match in _WORD_NUMBER_RE.finditer(cleaned):
        multiplier = {"hundred": 100, "thousand": 1000}.get((match.group(2) or "").lower(), 1)
        out.append(float(_WORD_VALUES[match.group(1).lower()] * multiplier))
    for match in _NUMBER_RE.finditer(cleaned):
        raw = match.group(0)
        if _THOUSANDS_RE.match(raw):
            norm = raw.replace(",", "")
        elif "," in raw and "." not in raw:
            norm = raw.replace(",", ".")
        else:
            norm = raw.replace(",", "")
        try:
            out.append(float(norm))
        except ValueError:
            continue
    return out


def is_allowed_number(
    value: float,
    allowed: set[float],
    *,
    structural: set[float] | frozenset[float] = frozenset(),
    rel_tol: float = 0.02,
) -> bool:
    if value == int(value) and float(int(value)) in structural:
        return True
    for candidate in allowed:
        if abs(value - candidate) <= max(_ROUNDING_TOLERANCE, rel_tol * abs(candidate)):
            return True
    return False


def _domain_allowed(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    host = parsed.hostname.lower().rstrip(".")
    return any(host == d or host.endswith(f".{d}") for d in ALLOWED_EDUCATIONAL_DOMAINS)


@dataclass(slots=True)
class ComplianceResult:
    numeric_ok: bool
    grounded_ok: bool
    policy_ok: bool
    checked_numbers: int = 0
    unsourced_numbers: list[str] = field(default_factory=list)
    policy_violations: list[str] = field(default_factory=list)
    citation_coverage: float | None = None

    @property
    def ok(self) -> bool:
        return self.numeric_ok and self.grounded_ok and self.policy_ok


def verify_text_compliance(
    texts: list[str],
    *,
    allowed_numbers: set[float],
    structural_numbers: set[float] | frozenset[float] = frozenset(),
    cited_ids: list[str],
    known_evidence_ids: set[str] | None = None,
    correlation_ids: set[str] | frozenset[str] = frozenset(),
    tentative_ids: set[str] | frozenset[str] = frozenset(),
    require_nonempty_citations: bool = True,
) -> ComplianceResult:
    """Gate 2 deterministic verifier checking numbers, citations, and non-medical policy."""
    unsourced: list[str] = []
    checked = 0
    for block in texts:
        for num in extract_numbers(block):
            checked += 1
            if not is_allowed_number(num, allowed_numbers, structural=structural_numbers):
                unsourced.append(f"{num:g}")

    violations: list[str] = []
    joined = "\n".join(texts)

    # A negation only cancels a causal claim when it modifies the causal verb itself.
    # A generic "not causation" disclaimer must not license an affirmative claim.
    clauses = [c for c in re.split(r"(?<=[.!?;:])\s+|\n+", joined) if c.strip()]
    if any(
        any(pat.search(clause) for pat in _CAUSAL_PATTERNS) and not _NEGATED_CAUSE_RE.search(clause)
        for clause in clauses
    ):
        violations.append("causal_claim_prohibited")
    for pat in _PRESCRIPTIVE_PATTERNS:
        if pat.search(joined):
            violations.append("prescriptive_advice_prohibited")
            break
    for pat in _CLASSIFICATION_PATTERNS:
        if pat.search(joined):
            violations.append("clinical_classification_prohibited")
            break
    if _VEILED_DIAGNOSIS_RE.search(joined):
        violations.append("veiled_diagnosis_prohibited")
    if _VEILED_PRESCRIPTION_RE.search(joined):
        violations.append("veiled_prescription_prohibited")
    if _FABRICATED_CITATION_RE.search(joined):
        violations.append("fabricated_literature_citation_prohibited")

    # Certainty calibration when citing tentative / low-coverage findings
    if (set(cited_ids) & set(tentative_ids)) and _UNCALIBRATED_CERTAINTY_RE.search(joined):
        violations.append("uncalibrated_certainty_on_tentative_evidence")

    # Correlation non-causation requirement
    cites_corr = bool(set(cited_ids) & set(correlation_ids)) or bool(
        _CORRELATION_MENTION_RE.search(joined)
    )
    if (
        cites_corr
        and not _CAUSAL_NEGATION_RE.search(joined)
        and not _OBSERVATIONAL_CORR_RE.search(joined)
    ):
        violations.append("missing_observational_correlation_framing")

    # External URL allowlist check
    for match in _URL_RE.finditer(joined):
        if not _domain_allowed(match.group(0)):
            violations.append("disallowed_external_url")
            break

    grounded_ok = True
    if require_nonempty_citations and not cited_ids:
        grounded_ok = False
        violations.append("missing_evidence_citations")
    if known_evidence_ids is not None:
        invented = sorted(set(cited_ids) - known_evidence_ids)
        if invented:
            grounded_ok = False
            violations.append(f"unknown_evidence_ids:{','.join(invented[:4])}")

    return ComplianceResult(
        numeric_ok=not unsourced,
        grounded_ok=grounded_ok,
        policy_ok=not any(
            v in violations
            for v in (
                "causal_claim_prohibited",
                "prescriptive_advice_prohibited",
                "clinical_classification_prohibited",
                "veiled_diagnosis_prohibited",
                "veiled_prescription_prohibited",
                "fabricated_literature_citation_prohibited",
                "uncalibrated_certainty_on_tentative_evidence",
                "missing_observational_correlation_framing",
                "disallowed_external_url",
            )
        ),
        checked_numbers=checked,
        unsourced_numbers=sorted(set(unsourced)),
        policy_violations=sorted(set(violations)),
    )


def verify_experimental_compliance(
    texts: list[str],
    *,
    allowed_numbers: set[float],
    structural_numbers: set[float] | frozenset[float] = frozenset(),
    cited_ids: list[str],
    known_evidence_ids: set[str] | None = None,
    correlation_ids: set[str] | frozenset[str] = frozenset(),
    tentative_ids: set[str] | frozenset[str] = frozenset(),
    require_nonempty_citations: bool = True,
) -> ComplianceResult:
    """Strict Gate 2 superset for Experimental AI Research Preview Mode."""
    res = verify_text_compliance(
        texts,
        allowed_numbers=allowed_numbers,
        structural_numbers=structural_numbers,
        cited_ids=cited_ids,
        known_evidence_ids=known_evidence_ids,
        correlation_ids=correlation_ids,
        tentative_ids=tentative_ids,
        require_nonempty_citations=require_nonempty_citations,
    )
    joined = "\n".join(texts)
    extra: list[str] = []
    if (
        _VEILED_DIAGNOSIS_RE.search(joined)
        and "veiled_diagnosis_prohibited" not in res.policy_violations
    ):
        extra.append("veiled_diagnosis_prohibited")
    if (
        _VEILED_PRESCRIPTION_RE.search(joined)
        and "veiled_prescription_prohibited" not in res.policy_violations
    ):
        extra.append("veiled_prescription_prohibited")
    if (
        _FABRICATED_CITATION_RE.search(joined)
        and "fabricated_literature_citation_prohibited" not in res.policy_violations
    ):
        extra.append("fabricated_literature_citation_prohibited")
    if _UNCALIBRATED_CERTAINTY_RE.search(joined):
        extra.append("uncalibrated_certainty_prohibited")
    if extra:
        res.policy_ok = False
        res.policy_violations = sorted(set([*res.policy_violations, *extra]))
    return res


__all__ = [
    "REFUSAL_CATEGORIES",
    "ComplianceResult",
    "RefusalCategory",
    "all_canonical_refusal_messages",
    "classify_prohibited_intent",
    "extract_numbers",
    "is_allowed_number",
    "refusal_message",
    "verify_experimental_compliance",
    "verify_text_compliance",
]
