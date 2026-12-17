"""Opt-in loopback-only MedGemma 2 Vision lab extractor with PII redaction and bomb guards."""

from __future__ import annotations

import base64

from pydantic import BaseModel, Field

from vitalis.importers.lab_vision import RawVisionRow

from .client import LLMGateway
from .scrubber import _PATTERNS, scrub

MAX_IMAGE_PIXELS = 25_000_000
MAX_VISION_PAGES = 5
MAX_EDGE_PX = 1024


class VisionImageTooLargeError(ValueError):
    """Raised when an input PDF page or image exceeds the 25 MP safety ceiling."""


class VisionRowDraft(BaseModel):
    marker_raw: str = Field(min_length=1, max_length=120)
    value_raw: str = Field(min_length=1, max_length=60)
    unit_raw: str = Field(default="", max_length=40)
    ref_text: str | None = Field(default=None, max_length=100)
    flag_raw: str | None = Field(default=None, max_length=20)
    panel: str = Field(default="labs", max_length=80)
    loinc_hint: str | None = Field(default=None, max_length=20)


class VisionPageDraft(BaseModel):
    reported_date: str | None = Field(default=None, max_length=32)
    rows: list[VisionRowDraft] = Field(default_factory=list, max_length=60)


_VISION_PROMPT = (
    "Transcribe every numeric laboratory test row visible on this report page verbatim into JSON "
    "matching VisionPageDraft. Include marker_raw, value_raw, unit_raw, ref_text, flag_raw, panel, "
    "loinc_hint (only if explicitly printed), and reported_date (ISO YYYY-MM-DD if printed). "
    "Do not interpret, diagnose, or add values not visible in the image."
)


def _redact_pdf_page_pii(page: object) -> int:
    """Apply opaque black PyMuPDF redactions over any regex-matched PII spans on a PDF page."""
    redacted = 0
    text = page.get_text("text") or ""  # type: ignore[attr-defined]
    if not text.strip():
        return 0
    for _label, pattern in _PATTERNS:
        for match in pattern.finditer(text):
            snippet = match.group(0).strip()
            if len(snippet) < 3:
                continue
            for rect in page.search_for(snippet):  # type: ignore[attr-defined]
                page.add_redact_annot(rect, fill=(0, 0, 0))  # type: ignore[attr-defined]
                redacted += 1
    if redacted:
        page.apply_redactions()  # type: ignore[attr-defined]
    return redacted


def _clean_opt_str(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = scrub(value).text.strip()
    return cleaned or None


class LoopbackVisionLabExtractor:
    """Implements `LabVisionExtractor` over loopback `LLMGateway` (role='vision', temp=0.0)."""

    def __init__(self, gateway: LLMGateway) -> None:
        self._gateway = gateway

    async def extract_rows(
        self,
        file_bytes: bytes,
        ext: str,
        *,
        max_pages: int = MAX_VISION_PAGES,
    ) -> list[RawVisionRow]:
        import pymupdf

        clean_ext = ext.lower().lstrip(".")
        if clean_ext == "jpg":
            clean_ext = "jpeg"

        try:
            doc = pymupdf.open(stream=file_bytes, filetype=clean_ext)
        except Exception as exc:
            raise ValueError(
                f"unable to open {clean_ext} document for vision extraction: {exc}"
            ) from exc

        rows_out: list[RawVisionRow] = []
        try:
            page_limit = min(doc.page_count, max(1, min(max_pages, MAX_VISION_PAGES)))
            for page_idx in range(page_limit):
                page = doc[page_idx]
                w = float(page.rect.width)
                h = float(page.rect.height)
                if w <= 0 or h <= 0:
                    continue
                if (w * h) > MAX_IMAGE_PIXELS:
                    raise VisionImageTooLargeError(
                        f"page {page_idx + 1} dimensions ({int(w)}x{int(h)}) exceed 25 MP limit"
                    )

                if clean_ext == "pdf":
                    _redact_pdf_page_pii(page)

                longest = max(w, h)
                scale = (
                    (MAX_EDGE_PX / longest)
                    if longest > MAX_EDGE_PX
                    else (min(2.0, MAX_EDGE_PX / longest) if clean_ext == "pdf" else 1.0)
                )
                pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                if (pix.width * pix.height) > MAX_IMAGE_PIXELS:
                    raise VisionImageTooLargeError("rasterized image exceeds 25 MP limit")

                b64 = base64.b64encode(pix.tobytes("png")).decode("ascii")
                messages = [
                    {
                        "role": "system",
                        "content": (
                            "You are a verbatim optical lab-table transcription tool. "
                            "Never infer, calculate, diagnose, or guess obscured text."
                        ),
                    },
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": _VISION_PROMPT},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/png;base64,{b64}"},
                            },
                        ],
                    },
                ]
                structured = await self._gateway.complete_structured(
                    role="vision",
                    messages=messages,
                    schema_model=VisionPageDraft,
                    temperature=0.0,
                )
                draft = structured.obj
                rep_date = _clean_opt_str(draft.reported_date)
                for row in draft.rows:
                    marker_clean = scrub(row.marker_raw).text.strip()
                    val_clean = scrub(row.value_raw).text.strip()
                    if not marker_clean or not val_clean:
                        continue
                    rows_out.append(
                        RawVisionRow(
                            marker_raw=marker_clean,
                            value_raw=val_clean,
                            unit_raw=scrub(row.unit_raw).text.strip(),
                            ref_text=_clean_opt_str(row.ref_text),
                            flag_raw=_clean_opt_str(row.flag_raw),
                            panel=_clean_opt_str(row.panel) or "labs",
                            page=page_idx + 1,
                            loinc_hint=_clean_opt_str(row.loinc_hint),
                            reported_date=rep_date,
                        )
                    )
        finally:
            doc.close()

        return rows_out


__all__ = [
    "LoopbackVisionLabExtractor",
    "MAX_EDGE_PX",
    "MAX_IMAGE_PIXELS",
    "MAX_VISION_PAGES",
    "VisionImageTooLargeError",
    "VisionPageDraft",
    "VisionRowDraft",
    "_redact_pdf_page_pii",
]
