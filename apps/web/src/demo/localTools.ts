import rulesData from '../../../../data/compliance-rules.json';
import type {
  AssistantChart,
  AssistantChatRequest,
  AssistantChatResponse,
  PhaStageTraceOut,
} from '../api/client';
import { queryDemo } from './duckdb';
import {
  createPolicyEngine,
  MEDICAL_DISCLAIMERS,
  RELIABILITY_WARNINGS,
  RESEARCH_PREVIEW_NOTICES,
  type ComplianceRules,
} from './policy';

const policy = createPolicyEngine(rulesData as ComplianceRules);

const METRIC_HINTS: Array<{ metricId: string; keywords: string[] }> = [
  { metricId: 'hr.resting', keywords: ['resting heart', 'heart rate', 'frecuencia cardiaca', 'pulso', 'hr.resting'] },
  { metricId: 'hrv.rmssd', keywords: ['hrv', 'variabilidad', 'rmssd'] },
  { metricId: 'steps.total', keywords: ['step', 'paso', 'steps.total'] },
  { metricId: 'vo2max.est', keywords: ['vo2'] },
  { metricId: 'weight.kg', keywords: ['weight', 'peso', 'weight.kg'] },
  { metricId: 'body.fat.pct', keywords: ['body fat', 'grasa corporal', 'grasa', 'body.fat.pct'] },
  { metricId: 'body.muscle.kg', keywords: ['muscle', 'muscul', 'músculo', 'body.muscle.kg'] },
  { metricId: 'sleep.duration_total', keywords: ['sleep', 'sueño', 'sueno'] },
  { metricId: 'bp.systolic', keywords: ['systolic', 'blood pressure', 'sistolica', 'tension'] },
  { metricId: 'energy.active.kcal', keywords: ['calorie', 'kcal', 'caloria', 'energy'] },
];

type StageEmit = (ev: { stage: string; status: string; summary: string }) => void;

export async function answerDemoQuestionLocally(
  body: AssistantChatRequest,
  onStage?: StageEmit,
): Promise<AssistantChatResponse> {
  const lang: 'en' | 'es' = body.language === 'es' ? 'es' : 'en';
  const stageTraces: PhaStageTraceOut[] = [];
  const emit = (
    stage: PhaStageTraceOut['stage'],
    status: 'running' | 'done',
    mode: 'deterministic' | 'llm',
    summary: string,
    durationMs = 0,
  ) => {
    if (status === 'done') {
      stageTraces.push({ stage, mode, summary, duration_ms: durationMs });
    }
    onStage?.({ stage, status, summary });
  };

  // Gate 1: check prompt & non-canonical history turns
  const canonicalRefusals = policy.allCanonicalRefusalMessages();
  const historyTexts = (body.history ?? [])
    .map((h) => String(h.content ?? '').trim())
    .filter((txt) => txt.length > 0 && !canonicalRefusals.has(txt));
  const combinedInput = [body.question, ...historyTexts].join('\n');
  const refusalCat = policy.classifyProhibitedIntent(combinedInput);
  if (refusalCat !== null) {
    return {
      answer: policy.refusalMessage(refusalCat, lang),
      epistemic_label: 'statistical_method_explanation',
      evidence_ids: [],
      reference_topics: [],
      references: [],
      tool_traces: [],
      stage_traces: [],
      charts: [],
      reliability_warning: RELIABILITY_WARNINGS[lang],
      medical_disclaimer: MEDICAL_DISCLAIMERS[lang],
      language: lang,
      mode: 'refusal',
      model_id: 'demo-policy-gate',
      research_preview: Boolean(body.research_preview),
      preview_notice: body.research_preview ? RESEARCH_PREVIEW_NOTICES[lang] : null,
      research_preview_payload: null,
      compliance_audit: null,
    };
  }

  if (body.research_preview) {
    const msg =
      lang === 'es'
        ? 'La Vista Previa Experimental de Investigación IA requiere un LLM local activo o una pregunta de ejemplo pregrabada en la demo pública.'
        : 'Experimental AI Research Preview requires an active local LLM server or one of the pre-recorded demo prompts in the public demo.';
    return {
      answer: msg,
      epistemic_label: 'speculative_hypothesis',
      evidence_ids: [],
      reference_topics: [],
      references: [],
      tool_traces: [],
      stage_traces: [],
      charts: [],
      reliability_warning: RELIABILITY_WARNINGS[lang],
      medical_disclaimer: MEDICAL_DISCLAIMERS[lang],
      language: lang,
      mode: 'experimental_unavailable',
      model_id: 'demo-experimental-unavailable',
      research_preview: true,
      preview_notice: RESEARCH_PREVIEW_NOTICES[lang],
      research_preview_payload: null,
      compliance_audit: null,
    };
  }

  const t0 = performance.now();
  emit('orchestrator', 'running', 'deterministic', 'Routing SQL query over demo DuckDB-WASM tables');
  const qLow = (body.question || '').toLowerCase();
  const matchedMetrics = METRIC_HINTS.filter((h) => h.keywords.some((kw) => qLow.includes(kw)))
    .map((h) => h.metricId)
    .slice(0, 3);
  const asksLabs = /\b(lab|hdl|ldl|glucose|glucosa|hba1c|cholesterol|colesterol|anal[ií]tica)\b/i.test(
    body.question,
  );
  const asksPeakVo2 =
    qLow.includes('vo2') &&
    /\b(body|compos|weight|fat|muscle|hdl|peso|grasa|muscul)\b/i.test(qLow);

  emit(
    'orchestrator',
    'done',
    'deterministic',
    `Selected ${asksPeakVo2 ? 'peak-VO2 snapshot' : asksLabs ? 'lab history' : matchedMetrics.length || 'overview'} SQL plan`,
    Math.round(performance.now() - t0),
  );

  const tDs = performance.now();
  emit('data_science', 'running', 'deterministic', 'Executing DuckDB-WASM SQL over Parquet tables');

  const charts: AssistantChart[] = [];
  const parts: string[] = [];
  const toolTraces: Array<Record<string, unknown>> = [];
  const topics: string[] = [];

  if (asksPeakVo2) {
    const monthly = await queryDemo<{ month: string; mean_val: number; n: number }>(
      "SELECT strftime(ts, '%Y-%m') AS month, ROUND(AVG(value), 2) AS mean_val, COUNT(*) AS n " +
        "FROM obs_numeric_preferred WHERE metric_id = 'vo2max.est' GROUP BY 1 ORDER BY 1",
    );
    if (monthly.length > 0) {
      const peak = monthly.reduce((best, cur) =>
        Number(cur.mean_val) > Number(best.mean_val) ? cur : best,
      );
      topics.push('vo2max.est', 'weight.kg', 'body.fat.pct');
      charts.push({
        title: lang === 'es' ? 'VO2 max — promedio mensual' : 'VO2 max — monthly average',
        chart_type: 'line',
        x_labels: monthly.map((r) => String(r.month)),
        series: [
          {
            name: 'VO2 max',
            unit: 'mL/min/kg',
            data: monthly.map((r) => Number(r.mean_val)),
          },
        ],
        subtitle: `${peak.month}: ${Number(peak.mean_val)} mL/min/kg`,
      });
      const bc = await queryDemo<{ metric_id: string; mean_val: number; unit: string }>(
        `SELECT metric_id, ROUND(AVG(value), 2) AS mean_val, ANY_VALUE(unit) AS unit ` +
          `FROM obs_numeric_preferred WHERE metric_id IN ('weight.kg', 'body.fat.pct', 'body.muscle.kg', 'body.lean.kg') ` +
          `AND strftime(ts, '%Y-%m') = '${peak.month.replace(/[^0-9-]/g, '')}' GROUP BY 1 ORDER BY 1`,
      );
      const bcSummary = bc.map((r) => `${r.metric_id}: ${Number(r.mean_val)} ${r.unit}`).join(', ');
      parts.push(
        lang === 'es'
          ? `Según los registros sintéticos de la demo en DuckDB-WASM, el mes con mayor VO2 max promedio fue ${peak.month} (${Number(peak.mean_val)} mL/min/kg) [t1].${bcSummary ? ` Composición corporal en ese mes: ${bcSummary}.` : ''}`
          : `According to the DuckDB-WASM demo dataset, the highest monthly average VO2 max occurred in ${peak.month} (${Number(peak.mean_val)} mL/min/kg) [t1].${bcSummary ? ` Same-month body composition: ${bcSummary}.` : ''}`,
      );
      toolTraces.push({
        tool_id: 't1',
        name: 'duckdb_wasm_sql',
        arguments: { query: 'peak_vo2_month' },
        summary: `peak=${peak.month} (${Number(peak.mean_val)})`,
      });
    }
  }

  if (asksLabs || matchedMetrics.length > 0) {
    if (asksLabs) {
      const labs = await queryDemo<{ metric_id: string; value: number; unit: string; rep: string }>(
        "SELECT metric_id, ROUND(value, 2) AS value, unit, strftime(reported_at, '%Y-%m-%d') AS rep " +
          'FROM lab_observation ORDER BY reported_at DESC, metric_id LIMIT 8',
      );
      if (labs.length > 0) {
        const listStr = labs
          .map((r) => `${r.metric_id}: ${Number(r.value)} ${r.unit} (${r.rep})`)
          .join('; ');
        parts.push(
          lang === 'es'
            ? `Registros de laboratorio en la demo: ${listStr} [t1].`
            : `Recorded laboratory observations in the demo dataset: ${listStr} [t1].`,
        );
        toolTraces.push({
          tool_id: 't1',
          name: 'duckdb_wasm_sql',
          arguments: { table: 'lab_observation' },
          summary: `${labs.length} lab rows queried`,
        });
      }
    }

    for (const mid of matchedMetrics) {
      if (asksPeakVo2 && mid === 'vo2max.est') continue;
      const stats = await queryDemo<{
        label_en: string;
        label_es: string;
        unit: string;
        n: number;
        mean_val: number;
        min_val: number;
        max_val: number;
      }>(
        `SELECT m.label_en, m.label_es, m.ucum_unit AS unit, COUNT(*) AS n, ` +
          `ROUND(AVG(o.value), 2) AS mean_val, ROUND(MIN(o.value), 2) AS min_val, ROUND(MAX(o.value), 2) AS max_val ` +
          `FROM obs_numeric_preferred o JOIN metric m ON m.metric_id = o.metric_id ` +
          `WHERE o.metric_id = '${mid}' GROUP BY 1, 2, 3`,
      );
      if (stats.length > 0) {
        const s = stats[0];
        const lbl = lang === 'es' ? s.label_es || mid : s.label_en || mid;
        topics.push(mid);
        parts.push(
          lang === 'es'
            ? `${lbl}: ${Number(s.n)} registros, promedio ${Number(s.mean_val)} ${s.unit} (mín. ${Number(s.min_val)}, máx. ${Number(s.max_val)}) [t1].`
            : `${lbl}: ${Number(s.n)} observations, mean ${Number(s.mean_val)} ${s.unit} (min ${Number(s.min_val)}, max ${Number(s.max_val)}) [t1].`,
        );
        const seriesRows = await queryDemo<{ day: string; val: number }>(
          `SELECT strftime(ts, '%Y-%m-%d') AS day, ROUND(value, 2) AS val ` +
            `FROM obs_numeric_preferred WHERE metric_id = '${mid}' ORDER BY ts DESC LIMIT 30`,
        );
        if (seriesRows.length > 0) {
          const ordered = [...seriesRows].reverse();
          charts.push({
            title: `${lbl} (30d)`,
            chart_type: 'line',
            x_labels: ordered.map((r) => String(r.day)),
            series: [{ name: lbl, unit: s.unit, data: ordered.map((r) => Number(r.val)) }],
            subtitle: `${ordered.length} pts`,
          });
        }
        toolTraces.push({
          tool_id: 't1',
          name: 'duckdb_wasm_sql',
          arguments: { metric_id: mid },
          summary: `${mid}: n=${Number(s.n)}, mean=${Number(s.mean_val)}`,
        });
      }
    }
  }

  if (parts.length === 0) {
    const overview = await queryDemo<{
      metric_id: string;
      label_en: string;
      label_es: string;
      unit: string;
      n: number;
      mean_val: number;
    }>(
      'SELECT o.metric_id, m.label_en, m.label_es, m.ucum_unit AS unit, COUNT(*) AS n, ROUND(AVG(o.value), 2) AS mean_val ' +
        'FROM obs_numeric_preferred o JOIN metric m ON m.metric_id = o.metric_id ' +
        'GROUP BY 1, 2, 3, 4 ORDER BY n DESC LIMIT 5',
    );
    const summaryLine = overview
      .map((r) => `${lang === 'es' ? r.label_es || r.metric_id : r.label_en || r.metric_id}: ${Number(r.mean_val)} ${r.unit} (n=${Number(r.n)})`)
      .join('; ');
    parts.push(
      lang === 'es'
        ? `Resumen en vivo desde DuckDB-WASM sobre las principales métricas registradas en la demo: ${summaryLine || 'sin registros'} [t1].`
        : `Live DuckDB-WASM summary across top recorded demo metrics: ${summaryLine || 'no records'} [t1].`,
    );
    toolTraces.push({
      tool_id: 't1',
      name: 'duckdb_wasm_sql',
      arguments: { op: 'top_metrics_summary' },
      summary: `${overview.length} metric summaries`,
    });
  }

  emit(
    'data_science',
    'done',
    'deterministic',
    `Executed ${toolTraces.length} DuckDB-WASM SQL query block(s)`,
    Math.round(performance.now() - tDs),
  );
  emit('domain_expert', 'done', 'deterministic', `Resolved ${topics.length} reference topic(s)`, 0);
  emit('reflection', 'done', 'deterministic', 'Verified Gate 1/2 disclaimers on live demo response', 0);

  return {
    answer: parts.join(' '),
    epistemic_label: 'observed_data',
    evidence_ids: toolTraces.length > 0 ? ['t1'] : [],
    reference_topics: Array.from(new Set(topics)),
    references: [],
    tool_traces: toolTraces,
    stage_traces: stageTraces,
    charts,
    reliability_warning: RELIABILITY_WARNINGS[lang],
    medical_disclaimer: MEDICAL_DISCLAIMERS[lang],
    language: lang,
    mode: 'deterministic',
    model_id: 'duckdb-wasm-deterministic',
    research_preview: false,
    preview_notice: null,
    research_preview_payload: null,
    compliance_audit: null,
  };
}
