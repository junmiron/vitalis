"""Deterministic statistical narrative & Q&A fallback (zero-GPU & compliance safety net)."""

from __future__ import annotations

from vitalis.analytics import EvidencePacket
from vitalis.canonical import Catalog

from .structured import (
    MEDICAL_DISCLAIMERS,
    RELIABILITY_WARNINGS,
    DataQueryAnswer,
    ExploratorySection,
    ExploratorySummary,
)


def _metric_name(catalog: Catalog | None, metric_id: str | None, lang: str) -> str:
    if not metric_id:
        return ""
    if catalog is not None and metric_id in catalog:
        m = catalog.get(metric_id)
        return (m.label_es if lang == "es" else m.label_en) or metric_id
    return metric_id


def build_deterministic_summary(
    packet: EvidencePacket,
    *,
    language: str = "en",
    plain_language: bool = False,
    catalog: Catalog | None = None,
) -> ExploratorySummary:
    """Render a strictly grounded, deterministic summary directly from `EvidencePacket`."""
    lang = "es" if language == "es" else "en"
    trends = [f for f in packet.findings if f.type == "trend"]
    cps = [f for f in packet.findings if f.type == "change_point"]
    corrs = [f for f in packet.findings if f.type == "correlation"]
    low_cov = [m for m, cov in sorted(packet.coverage.items()) if cov < 0.70]

    sections: list[ExploratorySection] = []
    if trends:
        lines = []
        ids = []
        for f in trends[:5]:
            ids.append(f.id)
            if f.slope_per_30d is not None:
                name = _metric_name(catalog, f.metric_id, lang)
                if plain_language:
                    direction_en = (
                        "drifted upward"
                        if f.slope_per_30d > 0
                        else ("drifted downward" if f.slope_per_30d < 0 else "stayed roughly flat")
                    )
                    direction_es = (
                        "tendió a subir"
                        if f.slope_per_30d > 0
                        else ("tendió a bajar" if f.slope_per_30d < 0 else "se mantuvo estable")
                    )
                    lines.append(
                        f"- {name}: {direction_es} ({f.slope_per_30d:g} cada 30 días; "
                        f"datos disponibles en el {round((f.coverage or 0.0) * 100, 1)}% de los días)."
                        if lang == "es"
                        else f"- {name}: {direction_en} ({f.slope_per_30d:g} per 30 days; "
                        f"recorded on {round((f.coverage or 0.0) * 100, 1)}% of days)."
                    )
                else:
                    lines.append(
                        f"- {name}: {f.verdict} (slope {f.slope_per_30d:g} per 30 days, "
                        f"coverage {round((f.coverage or 0.0) * 100, 1)}%)"
                    )
        if lines:
            sections.append(
                ExploratorySection(
                    category="observed_data",
                    title="Tendencias temporales observadas"
                    if lang == "es"
                    else "Observed Temporal Trends",
                    body=(
                        (
                            "En palabras sencillas, tus mediciones registradas muestran estos movimientos a lo largo del tiempo:\n"
                            if plain_language
                            else "Los datos disponibles muestran los siguientes desplazamientos temporales:\n"
                        )
                        if lang == "es"
                        else (
                            "In plain words, your recorded measurements moved as follows over the window:\n"
                            if plain_language
                            else "The available data suggests the following observed temporal slopes:\n"
                        )
                    )
                    + "\n".join(lines),
                    evidence_ids=ids,
                )
            )

    if cps:
        cp = cps[0]
        cp_name = _metric_name(catalog, cp.metric_id, lang)
        if plain_language:
            body = (
                f"En {cp_name} se observó un cambio notable de nivel ({cp.shape}): el promedio anterior "
                f"fue {cp.pre_mean:g} y pasó a {cp.post_mean:g} (una diferencia de {cp.delta:g})."
                if lang == "es"
                else f"A noticeable shift was observed in {cp_name} ({cp.shape}): the earlier average "
                f"was {cp.pre_mean:g} compared with {cp.post_mean:g} afterward (a shift of {cp.delta:g})."
            )
        else:
            body = (
                f"Se detectó un cambio de nivel en {cp_name} ({cp.shape}): media previa {cp.pre_mean:g} "
                f"frente a media posterior {cp.post_mean:g} (diferencia {cp.delta:g})."
                if lang == "es"
                else f"A statistical level shift was observed in {cp_name} ({cp.shape}): pre-segment "
                f"mean {cp.pre_mean:g} vs post-segment mean {cp.post_mean:g} (delta {cp.delta:g})."
            )
        sections.append(
            ExploratorySection(
                category="observed_data",
                title="Cambios de régimen detectados" if lang == "es" else "Detected Level Shifts",
                body=body,
                evidence_ids=[cp.id],
            )
        )

    if corrs:
        c = corrs[0]
        name_a = _metric_name(catalog, c.a, lang)
        name_b = _metric_name(catalog, c.b, lang)
        rho_val = c.rho_partial if c.rho_partial is not None else 0.0
        if plain_language:
            rel_en = "moved in opposite directions" if rho_val < 0 else "tended to move together"
            rel_es = (
                "se movieron en direcciones opuestas"
                if rho_val < 0
                else "tendieron a moverse juntas"
            )
            lag_en = (
                f"with {name_b} measured {c.lag_days} days later"
                if c.lag_days > 0
                else "on the same calendar days"
            )
            lag_es = (
                f"midiéndose {name_b} {c.lag_days} días después"
                if c.lag_days > 0
                else "en los mismos días"
            )
            body = (
                f"En palabras sencillas: durante este periodo, {name_a} y {name_b} {rel_es} "
                f"({lag_es}; fuerza estadística rho={rho_val:g}, q={c.q_value:g}). "
                f"Esto solo describe cómo coincidieron en tus registros: la correlación no implica causalidad."
                if lang == "es"
                else f"In plain words: during this window, {name_a} and {name_b} {rel_en} "
                f"({lag_en}; statistical strength rho={rho_val:g}, q={c.q_value:g}). "
                f"This only describes how the two records lined up over time — correlation does not imply causation."
            )
        else:
            body = (
                f"Se observó una asociación estadística entre {name_a} y {name_b} (rho={rho_val:g}, "
                f"retardo {c.lag_days} días, q={c.q_value:g}). La asociación estadística no implica causalidad."
                if lang == "es"
                else f"A statistical association was observed between {name_a} and {name_b} during the analysed "
                f"period (rho={rho_val:g}, lag={c.lag_days} days, q={c.q_value:g}). "
                f"Correlation does not imply causation."
            )
        sections.append(
            ExploratorySection(
                category="statistical_association",
                title="Asociaciones estadísticas observadas"
                if lang == "es"
                else "Observed Statistical Associations",
                body=body,
                evidence_ids=[c.id],
            )
        )

    if not sections:
        fallback_id = packet.findings[0].id if packet.findings else "summary"
        sections.append(
            ExploratorySection(
                category="data_quality",
                title="Resumen de registros disponibles"
                if lang == "es"
                else "Recorded Data Overview",
                body=(
                    f"Se analizaron registros durante una ventana de {(packet.window.to - packet.window.from_).days + 1} días."
                    if lang == "es"
                    else f"Recorded historical measurements were analysed across a {(packet.window.to - packet.window.from_).days + 1}-day window."
                ),
                evidence_ids=[fallback_id],
            )
        )

    limitations = []
    if low_cov:
        limitations.append(
            f"Cobertura inferior al 70% en: {', '.join(low_cov[:6])}."
            if lang == "es"
            else f"Coverage below 70% recorded for: {', '.join(low_cov[:6])}."
        )
    limitations.append(
        "Resumen determinista sin inferencia de modelo local."
        if lang == "es"
        else "Generated deterministically from local statistics without model inference."
    )

    topic_set: set[str] = set()
    for f in packet.findings:
        if f.metric_id:
            topic_set.add(f.metric_id)
        if f.a:
            topic_set.add(f.a)
        if f.b:
            topic_set.add(f.b)
    ref_topics = sorted(topic_set)[:8]
    days = (packet.window.to - packet.window.from_).days + 1
    headline = (
        f"Resumen estadístico exploratorio de {days} días sobre datos históricos importados."
        if lang == "es"
        else f"Exploratory {days}-day statistical summary across your imported historical records."
    )
    return ExploratorySummary(
        headline=headline,
        sections=sections,
        limitations=limitations,
        reference_topics=ref_topics,
        reliability_warning=RELIABILITY_WARNINGS[lang],
        medical_disclaimer=MEDICAL_DISCLAIMERS[lang],
        language=lang,
        mode="deterministic",
    )


def build_deterministic_chat_answer(
    packet: EvidencePacket,
    *,
    question: str,
    language: str = "en",
    reason: str = "offline",
) -> DataQueryAnswer:
    lang = "es" if language == "es" else "en"
    q_lower = (question or "").lower()
    matched = [
        f
        for f in packet.findings
        if (f.metric_id and f.metric_id.lower() in q_lower)
        or (f.a and f.a.lower() in q_lower)
        or (f.b and f.b.lower() in q_lower)
    ]
    sample = matched[:3] if matched else packet.findings[:3]
    ids = [f.id for f in sample] or ["window"]
    snippets: list[str] = []
    topics: list[str] = []
    for f in sample:
        if f.metric_id:
            topics.append(f.metric_id)
        if f.type == "trend" and f.slope_per_30d is not None:
            snippets.append(f"{f.metric_id}: {f.verdict} ({f.slope_per_30d:g}/30d)")
        elif f.type == "correlation":
            snippets.append(
                f"{f.a} vs {f.b}: statistical association rho={f.rho_partial:g}, lag={f.lag_days}d (correlation does not imply causation)"
            )
        elif f.type == "change_point":
            snippets.append(f"{f.metric_id}: level shift delta={f.delta:g} ({f.shape})")
        elif f.type == "lab" and f.value is not None:
            snippets.append(f"{f.metric_id}: {f.value:g} {f.unit or ''}".strip())

    prefix = (
        "Resumen determinista de los registros locales"
        if lang == "es"
        else "Deterministic summary from your local records"
    )
    if reason == "offline":
        note = (
            " (el servidor LLM local no está conectado): "
            if lang == "es"
            else " (no local LLM server connected): "
        )
    else:
        note = (
            " (respaldo estadístico verificado): "
            if lang == "es"
            else " (verified statistical fallback): "
        )
    detail = (
        "; ".join(snippets)
        if snippets
        else (
            "Consulta las pestañas Explorador o Comparar para ver las series completas."
            if lang == "es"
            else "Open Explorer or Compare to inspect the full recorded series."
        )
    )
    return DataQueryAnswer(
        answer=f"{prefix}{note}{detail}.",
        epistemic_label="observed_data",
        evidence_ids=ids,
        reference_topics=sorted(set(topics)),
        reliability_warning=RELIABILITY_WARNINGS[lang],
        medical_disclaimer=MEDICAL_DISCLAIMERS[lang],
        language=lang,
        mode="deterministic",
    )


__all__ = ["build_deterministic_chat_answer", "build_deterministic_summary"]
