"""Pure-Python Protocol and data contract for opt-in lab vision extractors.

Strict layering rule: this module must NEVER import `httpx` or `vitalis.llm`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class RawVisionRow:
    marker_raw: str
    value_raw: str
    unit_raw: str = ""
    ref_text: str | None = None
    flag_raw: str | None = None
    panel: str = "labs"
    page: int = 1
    loinc_hint: str | None = None
    reported_date: str | None = None


@runtime_checkable
class LabVisionExtractor(Protocol):
    async def extract_rows(
        self,
        file_bytes: bytes,
        ext: str,
        *,
        max_pages: int = 5,
    ) -> list[RawVisionRow]: ...


__all__ = ["LabVisionExtractor", "RawVisionRow"]
