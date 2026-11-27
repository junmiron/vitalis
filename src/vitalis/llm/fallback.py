"""Deterministic statistical narrative & Q&A fallback (zero-GPU & compliance safety net)."""

from __future__ import annotations

from vitalis.analytics import EvidencePacket

from .structured import (
    MEDICAL_DISCLAIMERS,
    RELIABILITY_WARNINGS,
    DataQueryAnswer,
    ExploratorySection,
    ExploratorySummary,
)


def build_deterministic_summary(
    packet: EvidencePacket, *, language: str = "en"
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
                lines.append(
                    f"- {f.metric_id}: {f.verdict} (slope {f.slope_per_30d:g} per 30 days, "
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
                        "Los datos disponibles muestran los siguientes desplazamientos temporales:\n"
                        if lang == "es"
                        else "The available data suggests the following observed temporal slopes:\n"
                    )
                    + "\n".join(lines),
                    evidence_ids=ids,
                )
            )

    if cps:
        cp = cps[0]
        body = (
            f"Se detectó un cambio de nivel en {cp.metric_id} ({cp.shape}): media previa {cp.pre_mean:g} "
            f"frente a media posterior {cp.post_mean:g} (diferencia {cp.delta:g})."
            if lang == "es"
            else f"A statistical level shift was observed in {cp.metric_id} ({cp.shape}): pre-segment "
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
        body = (
            f"Se observó una asociación estadística entre {c.a} y {c.b} (rho={c.rho_partial:g}, "
            f"retardo {c.lag_days} días, q={c.q_value:g}). La asociación estadística no implica causalidad."
            if lang == "es"
            else f"A statistical association was observed between {c.a} and {c.b} during the analysed "
            f"period (rho={c.rho_partial:g}, lag={c.lag_days} days, q={c.q_value:g}). "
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

    ref_topics = sorted({f.metric_id for f in packet.findings if f.metric_id})[:6]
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
