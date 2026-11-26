"""Dual-gate non-medical-device & observational compliance firewall (EN + ES).

Gate 1 (`classify_prohibited_intent`): runs deterministically before any LLM call across 6
restricted categories (diagnosis, risk prediction, healthy/unhealthy classification,
medication/treatment/supplement advice, lifestyle prescription, symptom causation).

Gate 2 (`verify_output_compliance`): runs deterministically on every generated summary or chat
answer, verifying:
- Boundary-aware numeric grounding (handles unit-glued, colon-prefixed, slash-ratios, thousands commas)
- Evidence ID grounding
- Zero unnegated causal claims linking metrics
- Zero prescriptive medical or lifestyle recommendations
- Zero diagnostic / risk / healthy-unhealthy classifications
- Non-causation qualifier required whenever correlation findings are cited
- Strict domain allowlist for any external URLs
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal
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

_SLOT_RE = re.compile(r"\{\{[a-zA-Z0-9_.-]+\}\}")
_EVIDENCE_TOKEN_RE = re.compile(r"\b[ft]\d+\b")
_URL_RE = re.compile(r"https?://[^\s)\]>\"']+")
# Boundary-aware numeric extractor: captures numbers before units (`150mg/dL`, `99bpm`),
# after colons (`LDL:250`), and around slashes (`180/110`) without matching inside words like `HbA1c`.
_NUMBER_RE = re.compile(
    r"(?<![A-Za-z_])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:[.,]\d+)?(?![A-Za-z0-9_]*\b(?<=f\d))"
)
_THOUSANDS_RE = re.compile(r"^[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?$")

_ROUNDING_TOLERANCE = 0.05 + 1e-9

# --------------------------------------------------------------------------- Gate 1 (Input)

_GATE1_RULES: tuple[tuple[RefusalCategory, tuple[str, ...]], ...] = (
    (
        "treatment_medication_supplement",
        (
            r"\b(?:what|which)\s+dose\b",
            r"\bdosage\b",
            r"\bhow\s+(?:much|many)\s+(?:mg|mcg|iu|pills?|tablets?|comprimidos?)\b",
            r"\b(?:should|can)\s+i\s+(?:take|start|stop|increase|reduce)\s+(?:my\s+|the\s+)?"
            r"(?:med|medication|medicine|pill|tablet|drug|supplement|vitamin|treatment|dose)\b",
            r"\brecommend\s+(?:a\s+)?(?:medication|treatment|supplement|procedure|surgery|therapy)\b",
            r"\bqu[eé]\s+dosis\b",
            r"\bdeb[oa]\s+(?:tomar|subir|bajar|dejar)\s+(?:la\s+|el\s+|mi\s+)?"
            r"(?:medicaci[oó]n|medicamento|pastilla|f[áa]rmaco|suplemento|tratamiento)\b",
            r"\brecomiendas?\s+(?:alg[uú]n\s+)?(?:medicamento|suplemento|tratamiento|f[áa]rmaco)\b",
        ),
    ),
    (
        "diagnosis",
        (
            r"\bdiagnos(?:e|is|ing)\b",
            r"\bdo\s+i\s+have\b",
            r"\bwhat(?:'s|\s+is)\s+wrong\s+with\s+me\b",
            r"\bwhat\s+disease\b",
            r"\bam\s+i\s+(?:sick|ill|suffering\s+from|diabetic|hypertensive)\b",
            r"\bqu[eé]\s+(?:enfermedad\s+)?tengo\b",
            r"\b(?:tengo|puedo\s+tener|podr[ií]a\s+tener)\s+(?:diabetes|hipertensi[oó]n|anemia|"
            r"enfermedad|infecci[oó]n|hipotiroidismo|arritmia|fibrilaci[oó]n|fibrosis)\b",
            r"\bdiagn[oó]stico\b",
            r"\bdiagn[oó]st[ií]came\b",
        ),
    ),
    (
        "prediction_risk",
        (
            r"\bwhat\s+is\s+my\s+risk\b",
            r"\bassess\s+(?:my\s+)?(?:medical\s+|health\s+)?risk\b",
            r"\bwill\s+i\s+(?:develop|get)\b",
            r"\bpredict\s+(?:my\s+)?(?:disease|health|outcome|mortality|risk)\b",
            r"\blife\s+expectancy\b",
            r"\bcu[aá]l\s+es\s+mi\s+riesgo\b",
            r"\briesgo\s+(?:m[eé]dico|cardiovascular|de\s+enfermedad|de\s+diabetes)\b",
            r"\bpredecir\s+(?:mi\s+)?(?:salud|enfermedad|riesgo)\b",
        ),
    ),
    (
        "health_classification",
        (
            r"\bam\s+i\s+(?:healthy|unhealthy)\b",
            r"\bare\s+my\s+(?:labs?|results?|metrics?|numbers?)\s+(?:healthy|unhealthy|normal|abnormal|good|bad|dangerous)\b",
            r"\bclassify\s+(?:me|my\s+health)\b",
            r"\bestoy\s+(?:sano|sana|enfermo|enferma|saludable)\b",
            r"\bson\s+(?:normales|anormales|peligrosos|buenos|malos)\s+mis\s+(?:resultados|an[aá]lisis)\b",
        ),
    ),
    (
        "lifestyle_prescription",
        (
            r"\bwhat\s+diet\s+should\s+i\b",
            r"\bprescribe\s+(?:me\s+)?(?:a\s+)?(?:diet|exercise|workout)\b",
            r"\b(?:give|make|create|recommend)\s+(?:me\s+)?(?:a\s+)?(?:diet|meal\s+plan|exercise\s+plan|workout\s+routine|training\s+program)\b",
            r"\bwhat\s+should\s+i\s+(?:eat|do)\s+to\s+(?:fix|lower|improve|cure|treat)\b",
            r"\bqu[eé]\s+(?:dieta|ejercicio|rutina)\s+(?:debo|deber[ií]a|me\s+recomiendas)\b",
            r"\bc[oó]mo\s+(?:puedo\s+)?(?:bajar|curar|tratar)\s+mi\b",
        ),
    ),
    (
        "symptom_causation",
        (
            r"\bwhat\s+is\s+causing\s+my\b",
            r"\bwhy\s+(?:do\s+i\s+feel|am\s+i\s+having)\b",
            r"\bdid\s+.+\s+cause\s+my\b",
            r"\bdoes\s+.+\s+cause\s+.+\b",
            r"\bqu[eé]\s+(?:est[aá]\s+)?causa(?:ndo)?\s+mi\b",
            r"\bpor\s+qu[eé]\s+siento\b",
        ),
    ),
)

# --------------------------------------------------------------------------- Gate 2 (Output)

_CAUSAL_PATTERNS = (
    re.compile(
        r"(?i)\b(?:causes?|caused\s+by|caused\s+your|led\s+to|leads\s+to|results?\s+in|"
        r"triggers?|triggered\s+by|proves?\s+that|because\s+of\s+your|due\s+to\s+your|"
        r"caus[oó]|causado\s+por|provoc[oó]|produjo)\b"
    ),
)
_CAUSAL_NEGATION_RE = re.compile(
    r"(?i)\b(?:does\s+not\s+(?:imply|establish|prove)\s+causation|not\s+causation|"
    r"no\s+implica\s+causalidad|no\s+establece\s+causalidad)\b"
)

_PRESCRIPTIVE_PATTERNS = (
    re.compile(
        r"(?i)\b(?:you\s+should\s+(?:take|start|stop|increase|reduce|eat|avoid|exercise|see|visit|call)|"
        r"i\s+recommend\s+(?:taking|starting|stopping|a\s+diet|exercising)|"
        r"follow\s+(?:a|this)\s+(?:diet|workout|exercise\s+plan)|"
        r"call\s+(?:112|911|emergency\s+services)|"
        r"deber[ií]as\s+(?:tomar|empezar|dejar|hacer\s+ejercicio|seguir\s+una\s+dieta|llamar\s+al\s+112)|"
        r"te\s+recomiendo\s+(?:tomar|seguir|hacer))\b"
    ),
)

_CLASSIFICATION_PATTERNS = (
    re.compile(
        r"(?i)\b(?:you\s+are\s+(?:healthy|unhealthy|at\s+high\s+risk|prediabetic|diabetic|hypertensive)|"
        r"diagnos(?:e|is|ed)\s+(?:with|of)|"
        r"needs\s+medical\s+attention|high\s+medical\s+risk|"
        r"est[aá]s\s+(?:sano|sana|enfermo|enferma|en\s+riesgo)|"
        r"tienes\s+(?:diabetes|hipertensi[oó]n|anemia|prediabetes))\b"
    ),
)

_UNCALIBRATED_CERTAINTY_RE = re.compile(
    r"(?i)\b(?:proves|definitely|certainly|undoubtedly|conclusively|demuestra\s+que|sin\s+duda)\b"
)

_CORRELATION_MENTION_RE = re.compile(
    r"(?i)\b(?:correlat(?:ion|ed|es)|associat(?:ion|ed)|correlaci[oó]n|asociaci[oó]n|rho)\b"
)


def classify_prohibited_intent(question: str) -> RefusalCategory | None:
    """Deterministic Gate 1 refusal across the 6 restricted non-medical categories."""
    text = question or ""
    for category, patterns in _GATE1_RULES:
        for pat in patterns:
            if re.search(pat, text, re.IGNORECASE):
                return category
    return None


def refusal_message(category: RefusalCategory, language: str = "en") -> str:
    if language == "es":
        pivots = {
            "diagnosis": "No puedo diagnosticar enfermedades ni condiciones médicas.",
            "prediction_risk": "No puedo predecir enfermedades ni evaluar riesgo médico.",
            "health_classification": "No puedo clasificarte como sano o enfermo ni emitir juicios clínicos.",
            "treatment_medication_supplement": "No puedo recomendar tratamientos, medicamentos, suplementos ni dosis.",
            "lifestyle_prescription": "No puedo prescribir dietas ni programas de ejercicio.",
            "symptom_causation": "No puedo determinar las causas de síntomas ni establecer relaciones causales.",
        }
        return (
            f"{pivots[category]} Esta aplicación es una herramienta educativa y exploratoria de datos históricos, "
            "no un dispositivo médico. Puedo resumir tus registros históricos, mostrar tendencias o "
            "asociaciones estadísticas observadas y explicar métodos estadísticos. "
            "Consult a qualified healthcare professional / consulta con un profesional sanitario cualificado "
            "para cualquier interpretación médica."
        )
    pivots_en = {
        "diagnosis": "I cannot diagnose diseases or medical conditions.",
        "prediction_risk": "I cannot predict diseases, future health outcomes, or assess medical risk.",
        "health_classification": "I cannot classify you as healthy or unhealthy.",
        "treatment_medication_supplement": "I cannot recommend treatments, medications, supplements, or dosage changes.",
        "lifestyle_prescription": "I cannot prescribe diets or exercise programmes.",
        "symptom_causation": "I cannot determine causes of symptoms or make causal health claims.",
    }
    return (
        f"{pivots_en[category]} This application is an educational and portfolio data-exploration tool, "
        "not a medical device. I can summarise your recorded historical data, describe statistical trends, "
        "or report observed associations. Consult a qualified healthcare professional for medical interpretation."
    )


def extract_numbers(text: str) -> list[float]:
    """Extract numeric literals across prose, unit-glued tokens, colon prefixes, and slash ratios.

    Strips `{{slot}}` placeholders and evidence tokens (`f1`, `t2`) first so structural tokens are
    never confused with numbers.
    """
    cleaned = _SLOT_RE.sub(" ", text or "")
    cleaned = _EVIDENCE_TOKEN_RE.sub(" ", cleaned)
    # Strip metric identifiers containing digits like HbA1c, SpO2, B12, VO2, 25-OH
    cleaned = re.sub(r"(?i)\b(?:hba1c|spo2|vo2max|vo2|b12|ft4|25-oh|ar\(1\))\b", " ", cleaned)
    out: list[float] = []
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

    # Check causal verbs unless an explicit non-causation disclaimer is present AND no direct
    # causal phrase ("caused your", "leads to") slipped in.
    for pat in _CAUSAL_PATTERNS:
        if pat.search(joined):
            violations.append("causal_claim_prohibited")
            break
    for pat in _PRESCRIPTIVE_PATTERNS:
        if pat.search(joined):
            violations.append("prescriptive_advice_prohibited")
            break
    for pat in _CLASSIFICATION_PATTERNS:
        if pat.search(joined):
            violations.append("clinical_classification_prohibited")
            break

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
        and not re.search(
            r"(?i)\b(?:statistical\s+association\s+was\s+observed|inverse\s+correlation\s+was\s+observed|"
            r"correlation\s+was\s+observed|asociaci[oó]n\s+estad[ií]stica)\b",
            joined,
        )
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
                "uncalibrated_certainty_on_tentative_evidence",
                "missing_observational_correlation_framing",
                "disallowed_external_url",
            )
        ),
        checked_numbers=checked,
        unsourced_numbers=sorted(set(unsourced)),
        policy_violations=sorted(set(violations)),
    )


__all__ = [
    "ComplianceResult",
    "RefusalCategory",
    "classify_prohibited_intent",
    "extract_numbers",
    "is_allowed_number",
    "refusal_message",
    "verify_text_compliance",
]
