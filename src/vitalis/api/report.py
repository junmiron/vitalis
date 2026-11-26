"""Offline Historical Data & Statistical Summary report renderer (HTML + PyMuPDF PDF).

Strictly non-medical: zero domain scores, zero health-age, zero urgency tiers, zero conditions/meds.
Embeds the verbatim Educational/Non-Medical + AI & Data Reliability notices.
"""

from __future__ import annotations

import html
from dataclasses import dataclass, field
from datetime import date, datetime

import pymupdf

from vitalis.llm.structured import MEDICAL_DISCLAIMERS, RELIABILITY_WARNINGS

PAGE_W, PAGE_H = 595.0, 842.0
MARGIN = 38.0
INK = (0.08, 0.11, 0.16)
MUTED = (0.38, 0.43, 0.49)
LINE = (0.82, 0.85, 0.88)
ACCENT = (0.13, 0.32, 0.55)
BAND = (0.94, 0.96, 0.99)

STRINGS = {
    "en": {
        "title": "Vitalis — Historical Data & Statistical Summary",
        "subtitle": "Generated locally from imported offline files. Educational & exploratory use only.",
        "window": "Data window",
        "generated": "Generated (UTC)",
        "trends": "Observed Temporal Trends",
        "changepoints": "Detected Level Shifts",
        "correlations": "Observed Statistical Associations (Non-Causal)",
        "labs": "Confirmed Laboratory Records (Report Bounds Printed Verbatim)",
        "annex": "Methodology & Reliability Annex",
        "corr_note": "Note: Observed statistical associations over the analysed period do not imply causation.",
        "none": "No records in window.",
        "page": "Page",
    },
    "es": {
        "title": "Vitalis — Resumen Estadístico y de Datos Históricos",
        "subtitle": "Generado localmente a partir de archivos importados sin conexión. Uso educativo y exploratorio.",
        "window": "Ventana de datos",
        "generated": "Generado (UTC)",
        "trends": "Tendencias Temporales Observadas",
        "changepoints": "Cambios de Nivel Detectados",
        "correlations": "Asociaciones Estadísticas Observadas (No Causales)",
        "labs": "Registros de Laboratorio Confirmados",
        "annex": "Anexo Metodológico y de Fiabilidad",
        "corr_note": "Nota: Las asociaciones estadísticas observadas no implican causalidad.",
        "none": "Sin registros en la ventana.",
        "page": "Página",
    },
}


@dataclass(slots=True)
class SummaryReportData:
    lang: str
    window_start: date
    window_end: date
    generated_at: datetime
    trends: list[dict[str, object]] = field(default_factory=list)
    change_points: list[dict[str, object]] = field(default_factory=list)
    correlations: list[dict[str, object]] = field(default_factory=list)
    labs: list[dict[str, object]] = field(default_factory=list)
    metric_count: int = 0


def render_summary_html(data: SummaryReportData) -> str:
    lang = "es" if data.lang == "es" else "en"
    s = STRINGS[lang]
    e = html.escape

    def ul(items: list[str]) -> str:
        if not items:
            return f"<p><em>{e(s['none'])}</em></p>"
        return "<ul>" + "".join(f"<li>{e(item)}</li>" for item in items) + "</ul>"

    trend_lines = [
        f"{t['metric_id']}: {t['verdict']} (slope {t['slope_per_30d']}/30d, coverage {round(float(t['coverage']) * 100, 1)}%)"
        for t in data.trends[:12]
    ]
    cp_lines = [
        f"{c['metric_id']} ({c['cp_date']}): {c['pre_mean']} -> {c['post_mean']} (delta {c['delta']}, {c['shape']})"
        for c in data.change_points[:10]
    ]
    corr_lines = [
        f"{c['a_metric']} vs {c['b_metric']}: rho={c['rho']}, lag={c['lag_days']}d, q={c['q_value']} ({c['stability']})"
        for c in data.correlations[:10]
    ]
    lab_lines = [
        f"{lab['metric_id']}: {lab['value']} {lab['unit']} (printed ref: {lab['ref_text'] or 'n/a'}, {lab['reported_at']})"
        for lab in data.labs[:12]
    ]

    return f"""<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8" />
<title>{e(s["title"])}</title>
<style>
  body {{ font-family: system-ui, sans-serif; max-width: 820px; margin: 2rem auto; color: #1e293b; line-height: 1.5; }}
  h1 {{ color: #0f172a; margin-bottom: 0.25rem; }}
  .meta {{ color: #475569; font-size: 0.9rem; margin-bottom: 1.5rem; }}
  .notice {{ background: #f8fafc; border-left: 4px solid #334155; padding: 0.75rem 1rem; margin: 1rem 0; font-size: 0.9rem; }}
  h2 {{ color: #1e3a8a; border-bottom: 1px solid #cbd5e1; padding-bottom: 0.25rem; margin-top: 1.5rem; }}
</style>
</head>
<body>
  <h1>{e(s["title"])}</h1>
  <div class="meta">{e(s["subtitle"])}<br />{e(s["window"])}: {data.window_start} – {data.window_end} | {e(s["generated"])}: {data.generated_at.strftime("%Y-%m-%d %H:%M UTC")}</div>
  <div class="notice"><strong>{e(MEDICAL_DISCLAIMERS[lang])}</strong><br />{e(RELIABILITY_WARNINGS[lang])}</div>
  <h2>{e(s["trends"])}</h2>
  {ul(trend_lines)}
  <h2>{e(s["changepoints"])}</h2>
  {ul(cp_lines)}
  <h2>{e(s["correlations"])}</h2>
  <p><em>{e(s["corr_note"])}</em></p>
  {ul(corr_lines)}
  <h2>{e(s["labs"])}</h2>
  {ul(lab_lines)}
  <h2>{e(s["annex"])}</h2>
  <p>Catalogue metrics: {data.metric_count}. Estimators: calendar-day Theil-Sen + Hamed-Rao Mann-Kendall, AR(1) optimal partitioning, rolling MAD z-scores, Bartlett + Benjamini-Hochberg FDR.</p>
</body>
</html>"""


def render_summary_pdf(data: SummaryReportData) -> bytes:
    lang = "es" if data.lang == "es" else "en"
    s = STRINGS[lang]
    doc = pymupdf.open()
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    y = MARGIN

    def line_out(text: str, *, size: float = 9.5, bold: bool = False, color=INK) -> None:
        nonlocal y, page
        if y > PAGE_H - MARGIN - 24:
            page = doc.new_page(width=PAGE_W, height=PAGE_H)
            y = MARGIN
        page.insert_text(
            (MARGIN, y),
            text[:110],
            fontsize=size,
            fontname="hebo" if bold else "helv",
            color=color,
        )
        y += size + 5

    line_out(s["title"], size=14, bold=True, color=ACCENT)
    line_out(s["subtitle"], size=9, color=MUTED)
    line_out(
        f"{s['window']}: {data.window_start} to {data.window_end} | {s['generated']}: {data.generated_at.strftime('%Y-%m-%d %H:%M')}",
        size=8.5,
        color=MUTED,
    )
    y += 4
    line_out(MEDICAL_DISCLAIMERS[lang], size=8.5, bold=True)
    line_out(RELIABILITY_WARNINGS[lang], size=8.0, color=MUTED)
    y += 8

    line_out(s["trends"], size=11, bold=True, color=ACCENT)
    for t in data.trends[:12] or []:
        line_out(
            f"- {t['metric_id']}: {t['verdict']} (slope {t['slope_per_30d']}/30d, cov {round(float(t['coverage']) * 100, 1)}%)"
        )
    if not data.trends:
        line_out(s["none"], color=MUTED)
    y += 6

    line_out(s["changepoints"], size=11, bold=True, color=ACCENT)
    for c in data.change_points[:10]:
        line_out(
            f"- {c['metric_id']} ({c['cp_date']}): {c['pre_mean']} -> {c['post_mean']} (delta {c['delta']})"
        )
    if not data.change_points:
        line_out(s["none"], color=MUTED)
    y += 6

    line_out(s["correlations"], size=11, bold=True, color=ACCENT)
    line_out(s["corr_note"], size=8.5, color=MUTED)
    for c in data.correlations[:10]:
        line_out(
            f"- {c['a_metric']} vs {c['b_metric']}: rho={c['rho']}, lag={c['lag_days']}d, q={c['q_value']}"
        )
    if not data.correlations:
        line_out(s["none"], color=MUTED)
    y += 6

    line_out(s["labs"], size=11, bold=True, color=ACCENT)
    for lab in data.labs[:10]:
        line_out(
            f"- {lab['metric_id']}: {lab['value']} {lab['unit']} (ref {lab['ref_text'] or 'n/a'}, {lab['reported_at']})"
        )
    if not data.labs:
        line_out(s["none"], color=MUTED)

    try:
        return doc.tobytes()
    finally:
        doc.close()


__all__ = ["SummaryReportData", "render_summary_html", "render_summary_pdf"]
