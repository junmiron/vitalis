import type {
  AssistantChatRequest,
  AssistantChatResponse,
  HealthResponse,
  MetricBrief,
  ResearchPreviewConfigRequest,
  ResearchPreviewConfigResponse,
  TwinShapeQuery,
} from '../api/client';
import { demoMode } from './config';

type StagedAnswer = { question: string; language: string; response: AssistantChatResponse };

let responsesPromise: Promise<Record<string, unknown>> | null = null;
let stagedPromise: Promise<Record<string, StagedAnswer>> | null = null;
let demoResearchPreview = false;

function url(name: string): string {
  const base = import.meta.env.BASE_URL || '/';
  return new URL(`${base}demo/${name}`, window.location.href).href;
}

async function snapshot(): Promise<Record<string, unknown>> {
  responsesPromise ??= fetch(url('responses.json')).then((res) => {
    if (!res.ok) throw new Error(`Demo responses unavailable (${res.status})`);
    return res.json() as Promise<Record<string, unknown>>;
  });
  return responsesPromise;
}

function stagedAnswers(): Promise<Record<string, StagedAnswer>> {
  stagedPromise ??= fetch(url('assistant.json')).then((res) => {
    if (!res.ok) throw new Error(`Demo answers unavailable (${res.status})`);
    return res.json() as Promise<Record<string, StagedAnswer>>;
  });
  return stagedPromise;
}

async function staged<T>(path: string): Promise<T> {
  const responses = await snapshot();
  const value = responses[path];
  if (value === undefined || value === null) {
    throw new Error(`Demo response not staged: ${path}`);
  }
  return value as T;
}

async function optional<T>(path: string): Promise<T | null> {
  const responses = await snapshot();
  return (responses[path] ?? null) as T | null;
}

async function hash(text: string): Promise<string> {
  const normalized = text.split(/\s+/).filter(Boolean).join('|');
  const bytes = new TextEncoder().encode(normalized);
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return Array.from(new Uint8Array(digest))
    .map((byte) => byte.toString(16).padStart(2, '0'))
    .join('')
    .slice(0, 16);
}

function keyFor(body: AssistantChatRequest): string {
  const mode = body.research_preview ? 'research_preview' : 'standard';
  return `${body.question}|${body.language}|${body.window_days}|${mode}`;
}

function healthPayload(): HealthResponse {
  return {
    status: 'ok',
    api_version: '2.0.0',
    time_utc: new Date().toISOString(),
    records_total: 0,
    labs_total: 0,
    metrics_catalog: 0,
    llm_reachable: false,
    llm_models: [],
    research_preview_enabled: demoResearchPreview,
    csrf_token: '',
  };
}

function notStagedResponse(language: 'en' | 'es'): AssistantChatResponse {
  const answer =
    language === 'es'
      ? 'Esta demo tiene respuestas grabadas solo para las preguntas sugeridas. Selecciona una de las preguntas de ejemplo.'
      : 'This staged demo has recorded answers only for the suggested questions. Select one of the example prompts.';
  return {
    answer,
    epistemic_label: 'observed_data',
    evidence_ids: [],
    reference_topics: [],
    references: [],
    tool_traces: [],
    charts: [],
    reliability_warning:
      'The available data may be incomplete or inaccurate. Observations are fallible.',
    medical_disclaimer:
      'Educational and research use only. Not a medical device. Consult a qualified healthcare professional for medical interpretation.',
    language,
    mode: 'deterministic',
    model_id: 'vercel-demo-staged',
    research_preview: false,
  };
}

export const demoApi = {
  healthz: async () => healthPayload(),
  async metrics(): Promise<MetricBrief[]> {
    const { queryDemo } = await import('./duckdb');
    const rows = await queryDemo<MetricBrief>(
      "SELECT metric_id, label_en, label_es, category, COALESCE(loinc_code, '') AS loinc_code, ucum_unit FROM metric ORDER BY metric_id",
    );
    return rows.length > 0 ? rows : staged<MetricBrief[]>('/v1/catalog/metrics');
  },
  overview: (windowDays = 90) =>
    staged(`/v1/analytics/overview?window_days=${windowDays}`),
  refreshAnalysis: (windowDays = 90) =>
    staged(`/v1/analytics/overview?window_days=${windowDays}`),
  series: (metricId: string, windowDays = 90) =>
    staged(`/v1/analytics/series/${encodeURIComponent(metricId)}?window_days=${windowDays}`),
  trend: (metricId: string, windowDays = 90) =>
    staged(`/v1/analytics/trends/${encodeURIComponent(metricId)}?window_days=${windowDays}`),
  changePoints: (metricId?: string, windowDays = 180) =>
    staged(
      `/v1/analytics/change-points?window_days=${windowDays}${
        metricId ? `&metric_id=${encodeURIComponent(metricId)}` : ''
      }`,
    ),
  outliers: (windowDays = 90) => staged(`/v1/analytics/outliers?window_days=${windowDays}`),
  correlations: (windowDays = 90) =>
    staged(`/v1/analytics/correlations?window_days=${windowDays}`),
  correlationPair: (
    aMetric: string,
    bMetric: string,
    confounder?: string,
    windowDays = 180,
  ) =>
    staged(
      `/v1/analytics/correlations/pair?a_metric=${encodeURIComponent(aMetric)}&b_metric=${encodeURIComponent(bMetric)}&window_days=${windowDays}${
        confounder ? `&confounder=${encodeURIComponent(confounder)}` : ''
      }`,
    ),
  comparePeriods: (metricId: string, days = 30) =>
    staged(`/v1/analytics/compare?metric_id=${encodeURIComponent(metricId)}&days=${days}`),
  quality: (windowDays = 90) => staged(`/v1/analytics/quality?window_days=${windowDays}`),
  bodyModel: (
    preset: 'study' | 'studio' = 'study',
    presentation: 'masculine' | 'feminine' = 'masculine',
    windowDays = 3650,
    maxPoints = 400,
    _shape: TwinShapeQuery = {},
  ) =>
    staged(
      `/v1/analytics/body-model?preset=${preset}&presentation=${presentation}&window_days=${windowDays}&max_points=${maxPoints}`,
    ),
  referenceFor: (topicId: string, lang: 'en' | 'es') =>
    optional(`/v1/references/${encodeURIComponent(topicId)}?language=${lang}`),
  connectors: () => staged('/v1/imports/connectors'),
  importHistory: () => staged('/v1/imports/history'),
  quarantine: () => staged('/v1/imports/quarantine'),
  loadDemo: async () => ({ status: 'ok', demo: true }),
  uploadImport: async () => ({ status: 'ok', daily_rows_written: 0 }),
  manualEntry: async () => ({ status: 'ok' }),
  uploadLabPdf: async () => ({ status: 'ok', candidates: [] }),
  labReview: (status = 'pending') => staged(`/v1/labs/review?status=${status}`),
  confirmLabs: async () => ({ status: 'ok' }),
  rejectLabs: async () => ({ status: 'ok' }),
  labTimeline: () => staged('/v1/labs/timeline'),
  summarize: (windowDays: number, language: 'en' | 'es', plainLanguage = false) =>
    staged(
      `/v1/assistant/summarize?window_days=${windowDays}&language=${language}${
        plainLanguage ? '&plain_language=true' : ''
      }`,
    ),
  async chatStream(
    body: AssistantChatRequest,
    handlers: { onDelta: (chunk: string) => void; onDone: (resp: AssistantChatResponse) => void },
    signal?: AbortSignal,
  ): Promise<void> {
    if (!demoMode) throw new Error('Demo chat is not enabled');
    const [answers, key] = await Promise.all([stagedAnswers(), hash(keyFor(body))]);
    const answer = answers[key]?.response ?? notStagedResponse(body.language ?? 'en');
    const chunks = answer.answer.match(/.{1,10}/gs) ?? [answer.answer];
    for (const chunk of chunks) {
      if (signal?.aborted) return;
      handlers.onDelta(chunk);
      await new Promise((resolve) => setTimeout(resolve, 12));
    }
    if (signal?.aborted) return;
    handlers.onDone(answer);
  },
  auditEvents: () => staged('/v1/audit/events'),
  llmConfig: () => staged('/v1/assistant/llm-config'),
  updateLlmConfig: () => staged('/v1/assistant/llm-config'),
  testLlmConfig: async () => ({ ok: false, models: [], error: 'Demo mode' }),
  async setResearchPreview(
    body: ResearchPreviewConfigRequest,
  ): Promise<ResearchPreviewConfigResponse> {
    demoResearchPreview = Boolean(body.enabled);
    return {
      enabled: demoResearchPreview,
      notice_version: body.notice_version ?? '1.0',
      acknowledged_at: demoResearchPreview ? new Date().toISOString() : null,
    };
  },
  verifyAudit: () => staged('/v1/audit/verify'),
  importArchive: async () => ({ status: 'ok' }),
  purgeAll: async () => ({ status: 'ok', deleted: {} }),
};

export function demoEnabled(): boolean {
  return demoMode;
}
