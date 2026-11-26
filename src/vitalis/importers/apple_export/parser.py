"""Hardened streaming XML parser for Apple Health `export.xml`."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, BinaryIO

from lxml import etree

from ..guards import IngestionSecurityError, safe_iterparse
from ..protocol import payload_hash

_TS_FORMAT = "%Y-%m-%d %H:%M:%S %z"


class ExportParseError(ValueError):
    """Raised when `export.xml` is empty or malformed."""


@dataclass(slots=True)
class RawAppleRecord:
    kind: str
    type_id: str
    start_dt: datetime | None = None
    end_dt: datetime | None = None
    value_raw: str | None = None
    unit: str | None = None
    source_name: str | None = None
    metadata: dict[str, str] = field(default_factory=dict)

    @property
    def payload_hash(self) -> str:
        return payload_hash(
            {
                "kind": self.kind,
                "type_id": self.type_id,
                "start": _iso(self.start_dt),
                "end": _iso(self.end_dt),
                "value": self.value_raw,
                "unit": self.unit,
                "source_name": self.source_name,
                "metadata": dict(sorted(self.metadata.items())),
            }
        )


def parse_apple_timestamp(text: str | None) -> datetime | None:
    if not text:
        return None
    raw = text.strip()
    try:
        return datetime.strptime(raw, _TS_FORMAT)
    except ValueError:
        try:
            dt = datetime.fromisoformat(raw)
            return dt if dt.tzinfo is not None else None
        except ValueError:
            return None


def iter_export_records(xml_file: BinaryIO) -> Iterator[RawAppleRecord]:
    """Yield top-level `<Record>` elements from `export.xml` with XXE & memory pruning."""
    try:
        context = safe_iterparse(xml_file)
        _, root = next(context)
    except StopIteration as exc:
        raise ExportParseError("export.xml is empty") from exc
    except IngestionSecurityError:
        raise
    except etree.XMLSyntaxError as exc:
        raise ExportParseError(f"malformed export.xml: {exc}") from exc

    try:
        for event, elem in context:
            if event != "end":
                continue
            if elem.getparent() is not root:
                continue
            if _localname(elem.tag) == "Record":
                yield _record_from_elem(elem)
            root.remove(elem)
    except etree.XMLSyntaxError as exc:
        raise ExportParseError(f"malformed export.xml: {exc}") from exc


def _localname(tag: Any) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _record_from_elem(elem: etree._Element) -> RawAppleRecord:
    type_id = elem.get("type") or ""
    if type_id.startswith("HKQuantityTypeIdentifier"):
        kind = "quantity"
    elif type_id.startswith("HKCategoryTypeIdentifier"):
        kind = "category"
    else:
        kind = "other"
    return RawAppleRecord(
        kind=kind,
        type_id=type_id,
        start_dt=parse_apple_timestamp(elem.get("startDate")),
        end_dt=parse_apple_timestamp(elem.get("endDate")),
        value_raw=elem.get("value"),
        unit=elem.get("unit"),
        source_name=elem.get("sourceName"),
        metadata=_metadata_of(elem),
    )


def _metadata_of(elem: etree._Element) -> dict[str, str]:
    return {child.get("key", ""): child.get("value", "") for child in elem.findall("MetadataEntry")}


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt is not None else None


__all__ = ["ExportParseError", "RawAppleRecord", "iter_export_records", "parse_apple_timestamp"]
