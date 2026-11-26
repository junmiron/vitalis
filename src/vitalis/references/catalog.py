"""Zero-network curated educational reference catalog loader.

Keyed strictly by `metric_id` or statistical `method_id` — never by user values or outlier flags.
All URLs are validated at load time against the approved educational domain allowlist.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import yaml

ALLOWED_EDUCATIONAL_DOMAINS = frozenset(
    {
        "medlineplus.gov",
        "nih.gov",
        "ncbi.nlm.nih.gov",
        "pubmed.ncbi.nlm.nih.gov",
        "cdc.gov",
        "nhs.uk",
        "openmd.com",
        "doi.org",
    }
)


class ReferenceCatalogError(ValueError):
    """Raised when the educational reference catalog fails schema or domain validation."""


@dataclass(frozen=True, slots=True)
class ReferenceLink:
    title: str
    publisher: str
    url: str


@dataclass(frozen=True, slots=True)
class ReferenceEntry:
    topic_id: str
    kind: str  # metric | method
    title_en: str
    title_es: str
    summary_en: str
    summary_es: str
    sources: tuple[ReferenceLink, ...] = field(default_factory=tuple)

    def as_dict(self, language: str = "en") -> dict[str, object]:
        lang = "es" if language == "es" else "en"
        return {
            "topic_id": self.topic_id,
            "kind": self.kind,
            "title": self.title_es if lang == "es" else self.title_en,
            "summary": self.summary_es if lang == "es" else self.summary_en,
            "scope_note": (
                "Recurso educativo general; no constituye diagnóstico ni aplica directamente a tus mediciones."
                if lang == "es"
                else "General educational background only; does not diagnose or apply directly to your personal measurements."
            ),
            "sources": [
                {"title": s.title, "publisher": s.publisher, "url": s.url} for s in self.sources
            ],
        }


def _host_allowed(url: str, allowed_domains: frozenset[str]) -> bool:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        return False
    host = parsed.hostname.lower().rstrip(".")
    return any(host == d or host.endswith(f".{d}") for d in allowed_domains)


@dataclass
class ReferenceCatalog:
    entries: dict[str, ReferenceEntry] = field(default_factory=dict)

    def get(self, topic_id: str) -> ReferenceEntry | None:
        return self.entries.get(topic_id)

    def list_all(self, kind: str | None = None) -> list[ReferenceEntry]:
        items = list(self.entries.values())
        if kind:
            items = [e for e in items if e.kind == kind]
        return sorted(items, key=lambda e: (e.kind, e.topic_id))

    def for_metrics(self, metric_ids: list[str]) -> list[ReferenceEntry]:
        """Deterministic metric-presence lookup — strictly blind to metric values."""
        seen: set[str] = set()
        out: list[ReferenceEntry] = []
        for mid in sorted(set(metric_ids)):
            if mid in self.entries and mid not in seen:
                seen.add(mid)
                out.append(self.entries[mid])
        return out


def load_reference_catalog(path: str | Path) -> ReferenceCatalog:
    p = Path(path)
    if not p.exists():
        raise ReferenceCatalogError(f"educational references file not found: {p}")
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    domains = frozenset(raw.get("allowed_domains") or ALLOWED_EDUCATIONAL_DOMAINS)
    entries: dict[str, ReferenceEntry] = {}

    for kind, section_key in (("metric", "metrics"), ("method", "methods")):
        section = raw.get(section_key) or {}
        for topic_id, item in section.items():
            if not isinstance(item, dict):
                raise ReferenceCatalogError(f"invalid reference entry for {topic_id!r}")
            links: list[ReferenceLink] = []
            for src in item.get("sources") or []:
                url = str(src.get("url") or "").strip()
                if not _host_allowed(url, domains):
                    raise ReferenceCatalogError(
                        f"disallowed or non-HTTPS educational URL for {topic_id!r}: {url!r}"
                    )
                links.append(
                    ReferenceLink(
                        title=str(src.get("title") or "").strip(),
                        publisher=str(src.get("publisher") or "").strip(),
                        url=url,
                    )
                )
            entries[str(topic_id)] = ReferenceEntry(
                topic_id=str(topic_id),
                kind=kind,
                title_en=str(item.get("title_en") or topic_id),
                title_es=str(item.get("title_es") or item.get("title_en") or topic_id),
                summary_en=str(item.get("summary_en") or ""),
                summary_es=str(item.get("summary_es") or item.get("summary_en") or ""),
                sources=tuple(links),
            )
    return ReferenceCatalog(entries=entries)


__all__ = [
    "ALLOWED_EDUCATIONAL_DOMAINS",
    "ReferenceCatalog",
    "ReferenceCatalogError",
    "ReferenceEntry",
    "ReferenceLink",
    "load_reference_catalog",
]
