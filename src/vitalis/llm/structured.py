"""Structured output contracts, symbolic slot hydration, and policy wrapper injection."""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from .policy import ComplianceResult, verify_text_compliance

SectionCategory = Literal["observed_data", "statistical_association", "data_quality", "methodology"]
EpistemicLabel = Literal[
    "observed_data",
    "statistical_association",
    "statistical_method_explanation",
    "educational_definition",
]

_SLOT_RE = re.compile(r"\{\{([a-zA-Z0-9_.-]+)\}\}")

RELIABILITY_WARNINGS = {
    "en": (
        "AI & Data Reliability Notice: Recorded data may be incomplete or contain sensor/import "
        "errors, and AI-generated summaries may contain inaccuracies or hallucinations. "
        "Verify all numbers against your source records."
    ),
    "es": (
        "Aviso de Fiabilidad: Los datos registrados pueden ser incompletos o contener errores de "
        "sensor/importación, y los resúmenes generados por IA pueden contener imprecisiones. "
        "Verifica todas las cifras frente a tus registros."
    ),
}

MEDICAL_DISCLAIMERS = {
    "en": (
        "Educational & Exploratory Only — Not a medical device. Correlations do not imply causation. "
        "Consult a qualified healthcare professional for medical interpretation."
    ),
    "es": (
        "Uso exclusivamente educativo y exploratorio — No es un dispositivo médico. La correlación no "
        "implica causalidad. Consulta con un profesional sanitario cualificado para cualquier interpretación médica."
    ),
}


class ExploratorySection(BaseModel):
    category: SectionCategory
    title: str = Field(min_length=3, max_length=90)
    body: str = Field(min_length=20, max_length=1800)
    evidence_ids: list[str] = Field(min_length=1)


class LLMNarrativeDraft(BaseModel):
    """Schema requested directly from the local LLM (policy envelope added deterministically)."""

    headline: str = Field(min_length=8, max_length=180)
    sections: list[ExploratorySection] = Field(min_length=1)
    limitations: list[str] = Field(default_factory=list)
    reference_topics: list[str] = Field(default_factory=list)
    language: Literal["en", "es"] = "en"


class ExploratorySummary(BaseModel):
    headline: str
    sections: list[ExploratorySection]
    limitations: list[str] = Field(default_factory=list)
    reference_topics: list[str] = Field(default_factory=list)
    reliability_warning: str
    medical_disclaimer: str
    language: Literal["en", "es"] = "en"
    mode: Literal["llm", "deterministic"] = "llm"


class LLMChatDraft(BaseModel):
    answer: str = Field(min_length=20, max_length=1600)
    epistemic_label: EpistemicLabel = "observed_data"
    evidence_ids: list[str] = Field(min_length=1)
    reference_topics: list[str] = Field(default_factory=list)
    language: Literal["en", "es"] = "en"


class ToolCallSpec(BaseModel):
    name: Literal[
        "get_metric_series",
        "get_trends",
        "compare_periods",
        "get_correlations",
        "list_labs",
        "get_educational_references",
    ]
    arguments: dict[str, Any] = Field(default_factory=dict)


class ChatDecision(BaseModel):
    tool_call: ToolCallSpec | None = None
    answer: LLMChatDraft | None = None


class DataQueryAnswer(BaseModel):
    answer: str
    epistemic_label: EpistemicLabel
    evidence_ids: list[str] = Field(default_factory=list)
    reference_topics: list[str] = Field(default_factory=list)
    reliability_warning: str
    medical_disclaimer: str
    language: Literal["en", "es"] = "en"
    mode: Literal["llm", "deterministic", "refusal"] = "llm"


def hydrate_slots(text: str, slot_map: dict[str, str]) -> str:
    """Resolve `{{finding.field}}` symbolic references deterministically from verified data."""

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        return slot_map.get(key, match.group(0))

    return _SLOT_RE.sub(_replace, text or "")


def build_slot_map(packet_payload: dict[str, Any]) -> dict[str, str]:
    slots: dict[str, str] = {}
    for f in packet_payload.get("findings") or []:
        fid = str(f.get("id") or "")
        if not fid:
            continue
        for k, v in f.items():
            if k in {"id", "type"} or v is None:
                continue
            if isinstance(v, list):
                slots[f"{fid}.{k}"] = ", ".join(str(x) for x in v)
            else:
                slots[f"{fid}.{k}"] = str(v)
    return slots


def finalize_narrative(
    draft: LLMNarrativeDraft,
    *,
    slot_map: dict[str, str] | None = None,
    mode: Literal["llm", "deterministic"] = "llm",
) -> ExploratorySummary:
    lang = draft.language if draft.language in RELIABILITY_WARNINGS else "en"
    smap = slot_map or {}
    sections = [
        ExploratorySection(
            category=s.category,
            title=hydrate_slots(s.title, smap),
            body=hydrate_slots(s.body, smap),
            evidence_ids=list(s.evidence_ids),
        )
        for s in draft.sections
    ]
    return ExploratorySummary(
        headline=hydrate_slots(draft.headline, smap),
        sections=sections,
        limitations=[hydrate_slots(x, smap) for x in draft.limitations],
        reference_topics=list(draft.reference_topics),
        reliability_warning=RELIABILITY_WARNINGS[lang],
        medical_disclaimer=MEDICAL_DISCLAIMERS[lang],
        language=lang,
        mode=mode,
    )


def finalize_chat_answer(
    draft: LLMChatDraft,
    *,
    slot_map: dict[str, str] | None = None,
    mode: Literal["llm", "deterministic", "refusal"] = "llm",
) -> DataQueryAnswer:
    lang = draft.language if draft.language in RELIABILITY_WARNINGS else "en"
    return DataQueryAnswer(
        answer=hydrate_slots(draft.answer, slot_map or {}),
        epistemic_label=draft.epistemic_label,
        evidence_ids=list(draft.evidence_ids),
        reference_topics=list(draft.reference_topics),
        reliability_warning=RELIABILITY_WARNINGS[lang],
        medical_disclaimer=MEDICAL_DISCLAIMERS[lang],
        language=lang,
        mode=mode,
    )


def validate_narrative(
    summary: ExploratorySummary,
    *,
    allowed_numbers: set[float],
    structural_numbers: set[float] | frozenset[float] = frozenset(),
    known_evidence_ids: set[str] | None = None,
    correlation_ids: set[str] | frozenset[str] = frozenset(),
    tentative_ids: set[str] | frozenset[str] = frozenset(),
    min_citation_coverage: float = 0.6,
) -> ComplianceResult:
    texts = [
        summary.headline,
        *[s.title for s in summary.sections],
        *[s.body for s in summary.sections],
        *summary.limitations,
    ]
    cited = [eid for s in summary.sections for eid in s.evidence_ids]
    res = verify_text_compliance(
        texts,
        allowed_numbers=allowed_numbers,
        structural_numbers=structural_numbers,
        cited_ids=cited,
        known_evidence_ids=known_evidence_ids,
        correlation_ids=correlation_ids,
        tentative_ids=tentative_ids,
        require_nonempty_citations=True,
    )
    if summary.sections:
        cov = round(sum(1 for s in summary.sections if s.evidence_ids) / len(summary.sections), 3)
        res.citation_coverage = cov
        if cov < min_citation_coverage:
            res.grounded_ok = False
            res.policy_violations.append("low_citation_coverage")
    return res


def validate_chat_answer(
    answer: DataQueryAnswer,
    *,
    allowed_numbers: set[float],
    structural_numbers: set[float] | frozenset[float] = frozenset(),
    known_evidence_ids: set[str] | None = None,
    correlation_ids: set[str] | frozenset[str] = frozenset(),
    tentative_ids: set[str] | frozenset[str] = frozenset(),
) -> ComplianceResult:
    return verify_text_compliance(
        [answer.answer],
        allowed_numbers=allowed_numbers,
        structural_numbers=structural_numbers,
        cited_ids=list(answer.evidence_ids),
        known_evidence_ids=known_evidence_ids,
        correlation_ids=correlation_ids,
        tentative_ids=tentative_ids,
        require_nonempty_citations=True,
    )


__all__ = [
    "ChatDecision",
    "DataQueryAnswer",
    "EpistemicLabel",
    "ExploratorySection",
    "ExploratorySummary",
    "LLMChatDraft",
    "LLMNarrativeDraft",
    "MEDICAL_DISCLAIMERS",
    "RELIABILITY_WARNINGS",
    "SectionCategory",
    "ToolCallSpec",
    "build_slot_map",
    "finalize_chat_answer",
    "finalize_narrative",
    "hydrate_slots",
    "validate_chat_answer",
    "validate_narrative",
]
