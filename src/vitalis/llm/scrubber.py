"""PII egress scrubber executed centrally inside LLMGateway before every local model call."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

TOKEN_PREFIX = "PII"

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    (
        "DNI",
        re.compile(r"(?i)\b\d{8}[-\s]?[TRWAGMYFPDXBNJZSQVHLCKE]\b(?!\s?(?:mg|g/dL|mmol|U/L|%))"),
    ),
    ("NIE", re.compile(r"(?i)\b[XYZ][-\s]?\d{7}[-\s]?[TRWAGMYFPDXBNJZSQVHLCKE]\b")),
    (
        "PHONE",
        re.compile(
            r"(?<![\d./])(?:\+\d{1,3}[\s.-]?|00\d{1,3}[\s.-]?)?"
            r"(?:\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}|[6-9]\d{2}(?:[\s.-]?\d{3}){2})(?![\w/])"
        ),
    ),
    ("IP", re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")),
    (
        "DOB",
        re.compile(
            r"(?i)\b(?:fecha de nacimiento|naci[oa]do?[aeo]?(?:\s+el)?|d\.?\s?o\.?\s?b\.?"
            r"|date of birth|born(?:\s+on)?)\b\s*[:\-]?\s*"
            r"(?:\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|\d{4}-\d{2}-\d{2})"
        ),
    ),
    (
        "MRN",
        re.compile(
            r"(?i)\b(?:(?:n[ºo#]\s*(?:de\s+)?)?(?:historia cl[ií]nica|hc|afiliaci[oó]n"
            r"|n[úu]mero de la seguridad social|medical record|mrn|ssn))\b"
            r"\s*[:\-]?\s*[A-Z0-9][A-Z0-9/-]{4,}"
        ),
    ),
    (
        "ADDRESS",
        re.compile(
            r"(?i)\b(?:calle|avenida|avda\.?|carretera|paseo|plaza|ronda|travesera|carrer|rua)\b"
            r"\s+[^\n,;.]{3,60}(?=,|\.(?!\d)|\n|$)"
        ),
    ),
    (
        "NAME",
        re.compile(
            r"(?i:\b(?:paciente|titular|nombre\s+(?:del\s+)?(?:paciente|completo)|patient(?:\s+name)?)\b)"
            r"\s*[:\-]\s*[A-ZÁÉÍÓÚÑ][\w'’ÁÉÍÓÚÑÜáéíóúñüç.-]{1,40}"
            r"(?:\s+[A-ZÁÉÍÓÚÑ][\w'’ÁÉÍÓÚÑÜáéíóúñüç.-]{1,40}){0,4}"
        ),
    ),
    (
        "NAME",
        re.compile(
            r"(?i:\b(?:sr\.?|sra\.?|dña\.?|doña|dr\.?|dra\.?|mr\.?|mrs\.?|ms\.?))\s+"
            r"[A-ZÁÉÍÓÚÑ][\w'-]{1,30}(?:\s+[A-ZÁÉÍÓÚÑ][\w'-]{1,30})?"
        ),
    ),
)


@dataclass(slots=True)
class ScrubResult:
    text: str
    replacements: dict[str, str] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    _by_original: dict[str, str] = field(default_factory=dict, repr=False)

    @property
    def modified(self) -> bool:
        return bool(self.replacements)

    def token_for(self, label: str, original: str) -> str:
        existing = self._by_original.get(original)
        if existing:
            return existing
        token = f"<{TOKEN_PREFIX}_{label}_{len(self.replacements) + 1}>"
        self.replacements[token] = original
        self._by_original[original] = token
        return token

    def restore(self, text: str) -> str:
        for token, original in sorted(self.replacements.items(), key=lambda kv: -len(kv[0])):
            text = text.replace(token, original)
        return text


def scrub(
    text: str, *, extra_literals: Iterable[str] = (), into: ScrubResult | None = None
) -> ScrubResult:
    result = into if into is not None else ScrubResult(text=text or "")
    if not text:
        return result
    out = text

    for literal in sorted(
        {s.strip() for s in extra_literals if s and len(s.strip()) >= 3}, key=len, reverse=True
    ):
        pattern = re.compile(rf"(?<![\w-]){re.escape(literal)}(?![\w-])", re.IGNORECASE)
        matches = list(pattern.finditer(out))
        if not matches:
            continue
        for match in reversed(matches):
            token = result.token_for("NAME", match.group(0))
            out = out[: match.start()] + token + out[match.end() :]
        result.counts["NAME"] = result.counts.get("NAME", 0) + len(matches)

    for label, pattern in _PATTERNS:
        matches = list(pattern.finditer(out))
        if not matches:
            continue
        for match in reversed(matches):
            original = match.group(0)
            out = out[: match.start()] + result.token_for(label, original) + out[match.end() :]
        result.counts[label] = result.counts.get(label, 0) + len(matches)

    result.text = out
    return result


def contains_pii(text: str, *, extra_literals: Iterable[str] = ()) -> bool:
    raw = text or ""
    if any(pattern.search(raw) for _label, pattern in _PATTERNS):
        return True
    for literal in extra_literals:
        clean = literal.strip()
        if len(clean) >= 3 and re.search(
            rf"(?<![\w-]){re.escape(clean)}(?![\w-])", raw, re.IGNORECASE
        ):
            return True
    return False


__all__ = ["TOKEN_PREFIX", "ScrubResult", "contains_pii", "scrub"]
