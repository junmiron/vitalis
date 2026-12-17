"""Offline Lab PDF report extractor with mandatory human-in-the-loop review.

Fixes over v1:
- Preserves `panel` on `LabCandidate`.
- Handles English thousands (`1,250`) and European thousands (`1.250,5`) safely without
  1000x silent decimal corruption; flags ambiguous separators for review.
- Closes PyMuPDF document handle inside `try...finally` even on password-protected PDFs.
- Marks EVERY candidate `needs_review = True` so no unverified extraction enters `lab_observation`.
"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from vitalis.canonical import (
    Catalog,
    UnitError,
    map_marker,
    normalise_unit,
    to_canonical_value,
)

ALIAS_KEY = "lab_pdf"
ROW_TOLERANCE = 4.0

_RESULT_WORDS = {"resultat", "resultats", "resultado", "result", "ergebnis"}
_UNIT_WORDS = {"unitat", "unidad", "unidades", "unit", "units", "unite", "einheit"}
_REF_PREFIXES = ("interv", "ref", "valores", "valor", "range", "werte")

_DATE_PRIORITY = (
    "recep",
    "extracc",
    "extracci",
    "obtenc",
    "resultat",
    "resultado",
    "data",
    "fecha",
)
_DATE_RE = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b")
_ISO_DATE_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_ANY_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2}|\d{1,2}[/.-]\d{1,2}[/.-]\d{4})\b")

_PENALTY = {
    "no_metric": 0.5,
    "no_unit": 0.3,
    "unknown_unit": 0.35,
    "unit_not_convertible": 0.3,
    "bound": 0.3,
    "flag": 0.1,
    "ambiguous_separator": 0.25,
    "no_date": 0.25,
}


class LabPdfError(ValueError):
    """Raised when the upload is not a readable PDF."""


@dataclass(slots=True)
class LabQcIssue:
    code: str
    severity: str
    message: str
    rule_id: str = ""


@dataclass(slots=True)
class LabCandidate:
    marker_raw: str
    value_raw: str
    page: int
    source_line: str
    panel: str = "labs"
    metric_id: str | None = None
    value: float | None = None
    unit_raw: str = ""
    unit: str | None = None
    value_canonical: float | None = None
    ref_text: str | None = None
    ref_low: float | None = None
    ref_high: float | None = None
    flag_raw: str | None = None
    extract_confidence: float = 1.0
    mapping_confidence: float | None = None
    extraction_method: str = "pymupdf_table"
    loinc_code: str | None = None
    suggested_mappings: list[dict[str, Any]] = field(default_factory=list)
    needs_review: bool = True
    reasons: list[str] = field(default_factory=list)

    @property
    def reason(self) -> str | None:
        return ", ".join(self.reasons) if self.reasons else None


@dataclass(slots=True)
class LabExtraction:
    report_id: str
    reported_at: datetime | None
    page_count: int
    candidates: list[LabCandidate] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    qc_issues: list[LabQcIssue] = field(default_factory=list)
    skipped_non_numeric: int = 0
    extraction_method: str = "pymupdf_table"

    @property
    def needs_review(self) -> list[LabCandidate]:
        return [c for c in self.candidates if c.needs_review]


@dataclass(frozen=True, slots=True)
class _Columns:
    name_max: float
    result_max: float
    unit_max: float


def extract_lab_report(pdf_bytes: bytes, catalog: Catalog) -> LabExtraction:
    """Extract every candidate marker from a lab report PDF for mandatory human review."""
    import pymupdf

    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise LabPdfError(f"not a readable PDF: {exc}") from exc

    try:
        if doc.needs_pass:
            raise LabPdfError("PDF is password protected")

        aliases = catalog.alias_index()
        extraction = LabExtraction(
            report_id=f"lab-{hashlib.sha256(pdf_bytes).hexdigest()[:16]}",
            reported_at=None,
            page_count=doc.page_count,
        )
        reported_at = _find_report_date(doc)
        extraction.reported_at = reported_at
        if reported_at is None:
            extraction.warnings.append("no sample/report date found; every row needs a date")

        panel = "labs"
        for page_index in range(doc.page_count):
            page = doc[page_index]
            rows = _page_rows(page)
            columns = _detect_columns(rows, page.rect.width)
            if columns is None:
                continue
            for row in rows:
                parsed = _parse_row(row, columns)
                if parsed is None:
                    continue
                kind, text, value_raw, unit_raw, ref_text = parsed
                if kind == "section":
                    panel = text or "labs"
                    continue
                if kind != "row":
                    extraction.skipped_non_numeric += 1
                    continue
                candidate = _build_candidate(
                    marker_raw=text,
                    value_raw=value_raw,
                    unit_raw=unit_raw,
                    ref_text=ref_text,
                    page=page_index + 1,
                    panel=panel,
                    aliases=aliases,
                    catalog=catalog,
                    reported_at=reported_at,
                )
                if candidate is not None:
                    extraction.candidates.append(candidate)
                else:
                    extraction.skipped_non_numeric += 1
    finally:
        doc.close()

    if not extraction.candidates:
        extraction.warnings.append("no marker rows recognised; the table layout was not detected")

    from .lab_qc import apply_lab_qc

    apply_lab_qc(extraction, catalog)
    return extraction


def _build_candidate(
    *,
    marker_raw: str,
    value_raw: str,
    unit_raw: str,
    ref_text: str | None,
    page: int,
    panel: str,
    aliases: dict[tuple[str, str], str],
    catalog: Catalog,
    reported_at: datetime | None,
    loinc_hint: str | None = None,
    extraction_method: str = "pymupdf_table",
) -> LabCandidate | None:
    value, flag, bound, repairs = _parse_value(value_raw)
    if value is None:
        return None
    candidate = LabCandidate(
        marker_raw=marker_raw,
        value_raw=value_raw,
        page=page,
        panel=panel or "labs",
        source_line=f"{marker_raw} | {value_raw} | {unit_raw}".rstrip(" |")
        + (f" | {ref_text}" if ref_text else ""),
        value=value,
        unit_raw=unit_raw,
        ref_text=ref_text,
        flag_raw=flag,
        extraction_method=extraction_method,
        needs_review=True,
    )
    if bound:
        candidate.reasons.append(f"printed as a bound ({value_raw})")
    if flag:
        candidate.reasons.append(f"report flag {flag}")
    for repair in repairs:
        candidate.reasons.append(repair)

    match = map_marker(marker_raw, catalog, loinc_hint=loinc_hint, aliases=aliases)
    metric_id = match.metric_id
    candidate.loinc_code = match.loinc_code
    candidate.suggested_mappings = list(match.suggested_mappings)
    confidence = 1.0
    if metric_id is None:
        confidence -= _PENALTY["no_metric"]
        candidate.reasons.append("marker not in the catalogue")
    else:
        candidate.metric_id = metric_id
        candidate.mapping_confidence = match.confidence
        metric = catalog.get(metric_id)
        if not unit_raw:
            confidence -= _PENALTY["no_unit"]
            candidate.reasons.append("no unit printed")
        else:
            try:
                canonical_value, _declared = to_canonical_value(
                    metric_id, value, unit_raw, metric.ucum_unit
                )
                candidate.unit = metric.ucum_unit
                candidate.value_canonical = canonical_value
            except UnitError as exc:
                confidence -= (
                    _PENALTY["unit_not_convertible"]
                    if _is_known_unit(unit_raw)
                    else _PENALTY["unknown_unit"]
                )
                candidate.reasons.append(str(exc).split(" — ")[0])
        if candidate.value_canonical is not None and candidate.unit is not None:
            candidate.ref_low, candidate.ref_high = _convert_ref(
                metric_id, ref_text, candidate.unit_raw, candidate.unit
            )

    if bound:
        confidence -= _PENALTY["bound"]
    if flag:
        confidence -= _PENALTY["flag"]
    if repairs:
        confidence -= _PENALTY["ambiguous_separator"]
    if reported_at is None:
        confidence -= _PENALTY["no_date"]

    candidate.extract_confidence = round(max(0.0, min(1.0, confidence)), 2)
    return candidate


def _is_known_unit(raw: str) -> bool:
    try:
        normalise_unit(raw)
    except UnitError:
        return False
    return True


def _convert_ref(
    metric_id: str, ref_text: str | None, unit: str, canonical_unit: str
) -> tuple[float | None, float | None]:
    low, high = _parse_ref(ref_text)
    out: list[float | None] = []
    for bound in (low, high):
        if bound is None:
            out.append(None)
            continue
        try:
            out.append(to_canonical_value(metric_id, bound, unit, canonical_unit)[0])
        except UnitError:
            out.append(None)
    return out[0], out[1]


def _parse_ref(ref_text: str | None) -> tuple[float | None, float | None]:
    if not ref_text:
        return None, None
    text = ref_text.replace("[", " ").replace("]", " ").replace("(", " ").replace(")", " ")
    text = " ".join(text.split())
    single = re.match(r"^(<=|>=|<|>)\s*([\d.,]+)$", text)
    if single:
        bound = _to_float(single.group(2))
        return (bound, None) if single.group(1).startswith(">") else (None, bound)
    span = re.match(r"^([\d.,]+)\s*-\s*([\d.,]+)$", text)
    if span:
        return _to_float(span.group(1)), _to_float(span.group(2))
    return None, None


def _to_float_with_note(text: str) -> tuple[float | None, str | None]:
    """Parse numeric string safely distinguishing thousands separators from decimal commas."""
    cleaned = text.replace(" ", "")
    note: str | None = None
    if re.fullmatch(r"[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?", cleaned):
        cleaned = cleaned.replace(",", "")
        note = "thousands comma"
    elif re.fullmatch(r"[-+]?\d{1,3}(?:\.\d{3})+,\d+", cleaned):
        cleaned = cleaned.replace(".", "").replace(",", ".")
        note = "european thousands+decimal"
    elif "," in cleaned and "." not in cleaned:
        cleaned = cleaned.replace(",", ".")
        note = "decimal comma"
    try:
        val = float(cleaned)
    except ValueError:
        return None, note
    return (val if math.isfinite(val) else None), note


def _parse_value(raw: str) -> tuple[float | None, str | None, str | None, list[str]]:
    text = raw.strip()
    repairs: list[str] = []
    flag = None
    suffixed = re.match(r"^(.*?)\s*/\s*([A-Za-z]{1,3})$", text)
    if suffixed and re.search(r"\d", suffixed.group(1)):
        text = suffixed.group(1).strip()
        flag = suffixed.group(2).upper()
    bound = None
    inequality = re.match(r"^(<=|>=|<|>)\s*(.+)$", text)
    if inequality:
        bound, text = inequality.group(1), inequality.group(2).strip()
    val, note = _to_float_with_note(text)
    if note:
        repairs.append(note)
    return val, flag, bound, repairs


def _to_float(text: str) -> float | None:
    val, _ = _to_float_with_note(text)
    return val


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _page_rows(page) -> list[list[tuple[float, str]]]:
    words = page.get_text("words")
    ordered = sorted(words, key=lambda w: (round(w[1], 1), w[0]))
    rows: list[list[object]] = []
    for word in ordered:
        x0, y0 = float(word[0]), float(word[1])
        if rows and abs(y0 - float(rows[-1][0])) <= ROW_TOLERANCE:  # type: ignore[arg-type]
            rows[-1][1].append((x0, str(word[4])))  # type: ignore[union-attr]
        else:
            rows.append([y0, [(x0, str(word[4]))]])
    return [(sorted(cells, key=lambda c: c[0])) for _, cells in rows]  # type: ignore[misc]


def _detect_columns(rows: list[list[tuple[float, str]]], width: float) -> _Columns | None:
    for cells in rows[:40]:
        labels = [(x, _strip_accents(text).lower()) for x, text in cells]
        result_x = next((x for x, t in labels if t in _RESULT_WORDS and x > width * 0.35), None)
        if result_x is None:
            continue
        unit_x = next((x for x, t in labels if t in _UNIT_WORDS and x > result_x), None)
        ref_x = next((x for x, t in labels if x > result_x and t.startswith(_REF_PREFIXES)), None)
        if unit_x is None and ref_x is None:
            continue
        unit_max = (ref_x - 6) if ref_x is not None else (unit_x or result_x) + 90
        return _Columns(
            name_max=result_x - 6,
            result_max=(unit_x or ref_x or result_x + 90) - 4,
            unit_max=unit_max,
        )
    return None


def _parse_row(
    cells: list[tuple[float, str]], columns: _Columns
) -> tuple[str, str, str, str, str | None] | None:
    name = " ".join(text for x, text in cells if x < columns.name_max).strip()
    result = " ".join(text for x, text in cells if columns.name_max <= x < columns.result_max)
    unit = " ".join(text for x, text in cells if columns.result_max <= x < columns.unit_max)
    ref = " ".join(text for x, text in cells if x >= columns.unit_max)
    if not name or name.lower() in _UNIT_WORDS:
        return None
    if result.strip().lower() in _RESULT_WORDS:
        return None
    if not result.strip():
        if _is_section_header(name):
            return ("section", name, "", "", None)
        return None
    return ("row", name, result.strip(), unit.strip(), ref.strip() or None)


def _is_section_header(name: str) -> bool:
    letters = [ch for ch in name if ch.isalpha()]
    return len(letters) >= 3 and all(ch.isupper() for ch in letters)


def _find_report_date(doc) -> datetime | None:
    best: tuple[int, datetime] | None = None
    for page_index in range(doc.page_count):
        for cells in _page_rows(doc[page_index]):
            line = " ".join(text for _, text in cells)
            match = _ANY_DATE_RE.search(line)
            if not match:
                continue
            parsed = _parse_date(match.group(1))
            if parsed is None:
                continue
            lowered = _strip_accents(line).lower()
            rank = next(
                (index for index, label in enumerate(_DATE_PRIORITY) if label in lowered),
                len(_DATE_PRIORITY),
            )
            if best is None or rank < best[0]:
                best = (rank, parsed)
        if best is not None and best[0] <= 1:
            break
    return best[1] if best else None


def _parse_date(text: str) -> datetime | None:
    iso = _ISO_DATE_RE.match(text)
    if iso:
        try:
            return datetime(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)), tzinfo=UTC)
        except ValueError:
            return None
    day_month_year = _DATE_RE.match(text)
    if not day_month_year:
        return None
    a, b, year = (int(g) for g in day_month_year.groups())
    # Default DD/MM/YYYY unless middle token > 12 (MM/DD/YYYY)
    day, month = (a, b) if b <= 12 else (b, a)
    try:
        return datetime(year, month, day, tzinfo=UTC)
    except ValueError:
        return None


__all__ = [
    "ALIAS_KEY",
    "LabCandidate",
    "LabExtraction",
    "LabPdfError",
    "LabQcIssue",
    "extract_lab_report",
]
