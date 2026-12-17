"""Zero-network curated educational reference catalog loader.

Keyed strictly by `metric_id` or statistical `method_id` — never by user values or outlier flags.
All URLs are validated at load time against the approved educational domain allowlist.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote_plus, urlparse

import yaml

_SEARCH_TOKEN_RE = re.compile(r"[a-z0-9\u00c0-\u024f]+")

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

    def for_pair(self, a_metric: str, b_metric: str) -> ReferenceEntry | None:
        """Look up curated educational reading for a metric pair regardless of order."""
        key = "+".join(sorted((a_metric, b_metric)))
        return self.entries.get(key)

    def search(self, query: str, *, language: str = "en", limit: int = 5) -> list[ReferenceEntry]:
        """Search educational topics deterministically across topic IDs, titles, and summaries."""
        raw = (query or "").strip().lower()
        if not raw or limit <= 0:
            return []
        if raw in self.entries:
            return [self.entries[raw]]

        lang = "es" if language == "es" else "en"
        tokens = [tok for tok in _SEARCH_TOKEN_RE.findall(raw) if len(tok) >= 2]
        if not tokens:
            return []

        scored: list[tuple[int, str, ReferenceEntry]] = []
        for entry in self.entries.values():
            tid_low = entry.topic_id.lower()
            title_primary = (entry.title_es if lang == "es" else entry.title_en).lower()
            title_secondary = (entry.title_en if lang == "es" else entry.title_es).lower()
            summary_primary = (entry.summary_es if lang == "es" else entry.summary_en).lower()
            summary_secondary = (entry.summary_en if lang == "es" else entry.summary_es).lower()

            score = 0
            if raw == title_primary:
                score += 18
            elif title_primary.startswith(raw):
                score += 14
            elif raw in tid_low:
                score += 12
            if raw in title_primary:
                score += 10
            elif raw in title_secondary:
                score += 7
            if entry.kind == "metric" and score > 0:
                score += 6

            for tok in tokens:
                if tok in tid_low:
                    score += 5
                if tok in title_primary:
                    score += 4
                elif tok in title_secondary:
                    score += 3
                if tok in summary_primary:
                    score += 2
                elif tok in summary_secondary:
                    score += 1

            if score > 0:
                scored.append((-score, len(title_primary), entry.topic_id, entry))

        scored.sort(key=lambda item: (item[0], item[1], item[2]))
        return [item[3] for item in scored[:limit]]


def build_pair_educational_links(
    label_a: str, label_b: str, *, language: str = "en"
) -> dict[str, object]:
    """Build strictly-allowlisted OpenMD & PubMed educational search links for any metric pair."""
    lang = "es" if language == "es" else "en"
    q_openmd = quote_plus(f"{label_a} {label_b}")
    q_pubmed = quote_plus(f'"{label_a}" AND "{label_b}"')
    title = f"{label_a} & {label_b}"
    return {
        "topic_id": f"pair:{label_a}+{label_b}",
        "kind": "pair",
        "title": (
            f"{title} — Lectura Educativa" if lang == "es" else f"{title} — Educational Reading"
        ),
        "summary": (
            "Enlaces de búsqueda educativa en acceso abierto sobre la relación general entre estas dos métricas. No constituye consejo médico."
            if lang == "es"
            else "Open-access educational reference searches on general physiology and literature covering these two metrics. Educational only; not medical advice."
        ),
        "scope_note": (
            "Recurso educativo general; no constituye diagnóstico ni aplica directamente a tus mediciones."
            if lang == "es"
            else "General educational background only; does not diagnose or apply directly to your personal measurements."
        ),
        "sources": [
            {
                "title": f"{title} — OpenMD",
                "publisher": "OpenMD",
                "url": f"https://openmd.com/search?q={q_openmd}",
            },
            {
                "title": f"{title} — PubMed",
                "publisher": "NIH / PubMed",
                "url": f"https://pubmed.ncbi.nlm.nih.gov/?term={q_pubmed}",
            },
        ],
    }


def load_reference_catalog(path: str | Path) -> ReferenceCatalog:
    p = Path(path)
    if not p.exists():
        raise ReferenceCatalogError(f"educational references file not found: {p}")
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    # The allowlist is a security boundary: the references file must not be able to
    # declare its own approved domains.
    domains = frozenset(ALLOWED_EDUCATIONAL_DOMAINS)
    entries: dict[str, ReferenceEntry] = {}

    for kind, section_key in (("metric", "metrics"), ("method", "methods"), ("pair", "pairs")):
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
    "build_pair_educational_links",
    "load_reference_catalog",
]
