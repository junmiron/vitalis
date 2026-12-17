import type {
  AssistantChatRequest,
  AssistantChatResponse,
  BodyModelResponse,
  TwinSolveRequest,
  TwinTimelineResponse,
  ChangePointRow,
  ConnectorInfo,
  CorrelationRow,
  HealthResponse,
  ImportResponse,
  LLMConfigResponse,
  LLMTestResponse,
  LabResolveResponse,
  LabUploadResponse,
  ManualEntryResponse,
  MetricBrief,
  NativeApi,
  OutlierRow,
  OverviewResponse,
  PeriodComparisonResponse,
  PurgeResponse,
  QualityRow,
  ResearchPreviewConfigRequest,
  ResearchPreviewConfigResponse,
  SeriesResponse,
  SummaryEnvelope,
  TrendRow,
  TwinShapeQuery,
} from '../api/client';
import { demoMode } from './config';
import { answerDemoQuestionLocally } from './localTools';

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

export const demoApi: NativeApi = {
  healthz: async () => healthPayload(),
  async metrics(): Promise<MetricBrief[]> {
    const { queryDemo } = await import('./duckdb');
    const rows = await queryDemo<MetricBrief>(
      "SELECT metric_id, label_en, label_es, category, COALESCE(loinc_code, '') AS loinc_code, ucum_unit FROM metric ORDER BY metric_id",
    );
    return rows.length > 0 ? rows : staged<MetricBrief[]>('/v1/catalog/metrics');
  },
  overview: (windowDays = 90) =>
    staged<OverviewResponse>(`/v1/analytics/overview?window_days=${windowDays}`),
  refreshAnalysis: (windowDays = 90) =>
    staged<OverviewResponse>(`/v1/analytics/overview?window_days=${windowDays}`),
  series: (metricId: string, windowDays = 90) =>
    staged<SeriesResponse>(
      `/v1/analytics/series/${encodeURIComponent(metricId)}?window_days=${windowDays}`,
    ),
  trend: (metricId: string, windowDays = 90) =>
    staged<TrendRow>(
      `/v1/analytics/trends/${encodeURIComponent(metricId)}?window_days=${windowDays}`,
    ),
  changePoints: (metricId?: string, windowDays = 180) =>
    staged<ChangePointRow[]>(
      `/v1/analytics/change-points?window_days=${windowDays}${
        metricId ? `&metric_id=${encodeURIComponent(metricId)}` : ''
      }`,
    ),
  outliers: (windowDays = 90) =>
    staged<OutlierRow[]>(`/v1/analytics/outliers?window_days=${windowDays}`),
  correlations: (windowDays = 90) =>
    staged<CorrelationRow[]>(`/v1/analytics/correlations?window_days=${windowDays}`),
  correlationPair: (
    aMetric: string,
    bMetric: string,
    confounder?: string,
    windowDays = 180,
  ) =>
    optional<CorrelationRow>(
      `/v1/analytics/correlations/pair?a_metric=${encodeURIComponent(aMetric)}&b_metric=${encodeURIComponent(bMetric)}&window_days=${windowDays}${
        confounder ? `&confounder=${encodeURIComponent(confounder)}` : ''
      }`,
    ),
  comparePeriods: (metricId: string, days = 30) =>
    staged<PeriodComparisonResponse>(
      `/v1/analytics/compare?metric_id=${encodeURIComponent(metricId)}&days=${days}`,
    ),
  quality: (windowDays = 90) =>
    staged<QualityRow[]>(`/v1/analytics/quality?window_days=${windowDays}`),
  bodyModel: (
    preset: 'study' | 'studio' = 'study',
    presentation: 'masculine' | 'feminine' = 'masculine',
    windowDays = 3650,
    maxPoints = 400,
    _shape: TwinShapeQuery = {},
  ) =>
    staged<BodyModelResponse>(
      `/v1/analytics/body-model?preset=${preset}&presentation=${presentation}&window_days=${windowDays}&max_points=${maxPoints}`,
    ),
  twinsTimeline: async (
    presentation: 'masculine' | 'feminine' = 'masculine',
  ): Promise<TwinTimelineResponse> => ({
    engine: 'demo-static',
    model_version: 'static-demo',
    solver_version: 'twin-v2.0',
    presentation,
    vertex_count: 0,
    triangle_count: 0,
    etag: 'demo-static',
    points: [],
  }),
  twinsSolve: async (body: TwinSolveRequest): Promise<TwinTimelineResponse> => ({
    engine: 'demo-static',
    model_version: 'static-demo',
    solver_version: 'twin-v2.0',
    presentation: body.presentation ?? 'masculine',
    vertex_count: 0,
    triangle_count: 0,
    etag: 'demo-static',
    points: [],
  }),
  twinBaseMeshUrl: (presentation: 'masculine' | 'feminine' = 'masculine') =>
    `/v1/twins/base-mesh?presentation=${presentation}`,
  twinDeltaUrl: (deltaKey: string) => `/v1/twins/deltas/${deltaKey}`,
  async referenceFor(topicId: string, lang: 'en' | 'es') {
    const res = await optional<{
      topic_id: string;
      title: string;
      summary: string;
      scope_note: string;
      sources: Array<{ title: string; publisher: string; url: string }>;
    }>(`/v1/references/${encodeURIComponent(topicId)}?language=${lang}`);
    if (res) return res;
    return {
      topic_id: topicId,
      title: topicId,
      summary:
        lang === 'es'
          ? 'Tema educativo no incluido en la instantánea estática de la demo.'
          : 'Educational reference entry not staged in the static demo snapshot.',
      scope_note:
        lang === 'es'
          ? 'Recurso educativo general.'
          : 'General educational reference only.',
      sources: [],
    };
  },
  connectors: () => staged<ConnectorInfo[]>('/v1/imports/connectors'),
  importHistory: () => staged<Array<Record<string, unknown>>>('/v1/imports/history'),
  quarantine: () => staged<Array<Record<string, unknown>>>('/v1/imports/quarantine'),
  loadDemo: async () => ({ status: 'ok', demo: true }),
  uploadImport: async (sourceId: string, file: File): Promise<ImportResponse> => ({
    source_id: sourceId,
    input_name: file.name,
    input_sha256: 'demo-readonly',
    records_total: 0,
    observations_written: 0,
    daily_rows_written: 0,
    skipped_existing: 0,
    skipped_duplicate_file: true,
    quarantined_count: 0,
    quarantined: [],
  }),
  manualEntry: async (body): Promise<ManualEntryResponse> => ({
    metric_id: body.metric_id,
    value: body.value,
    unit: body.unit || '',
    day: new Date().toISOString().slice(0, 10),
    source_system: 'demo-readonly',
  }),
  uploadLabPdf: async (): Promise<LabUploadResponse> => ({
    report_id: 'demo-readonly',
    page_count: 0,
    reported_at: null,
    queued: 0,
    warnings: [],
    extraction_method: 'pymupdf_table',
  }),
  labReview: (status = 'pending') =>
    staged<Array<Record<string, unknown>>>(`/v1/labs/review?status=${status}`),
  confirmLabs: async (): Promise<LabResolveResponse> => ({ confirmed: 0, rejected: 0, skipped: 0 }),
  rejectLabs: async (): Promise<LabResolveResponse> => ({ confirmed: 0, rejected: 0, skipped: 0 }),
  labTimeline: () => staged<Array<Record<string, unknown>>>('/v1/labs/timeline'),
  summarize: (windowDays: number, language: 'en' | 'es', plainLanguage = false) =>
    staged<SummaryEnvelope>(
      `/v1/assistant/summarize?window_days=${windowDays}&language=${language}${
        plainLanguage ? '&plain_language=true' : ''
      }`,
    ),
  async chatStream(
    body: AssistantChatRequest,
    handlers: {
      onStage?: (ev: { stage: string; status: string; summary: string }) => void;
      onDelta: (chunk: string) => void;
      onDone: (resp: AssistantChatResponse) => void;
    },
    signal?: AbortSignal,
  ): Promise<void> {
    if (!__VITE_DEMO_MODE__) throw new Error('Demo chat is not enabled');
    const [answers, key] = await Promise.all([stagedAnswers(), hash(keyFor(body))]);
    let answer = answers[key]?.response;
    if (!answer) {
      const { isWebGpuEngineReady, runWebGpuDemoTurn } = await import('./webgpuEngine');
      answer = isWebGpuEngineReady()
        ? await runWebGpuDemoTurn(body, handlers.onStage, signal)
        : await answerDemoQuestionLocally(body, handlers.onStage);
    }
    const chunks = answer.answer.match(/.{1,12}/gs) ?? [answer.answer];
    for (const chunk of chunks) {
      if (signal?.aborted) return;
      handlers.onDelta(chunk);
      await new Promise((resolve) => setTimeout(resolve, 10));
    }
    if (signal?.aborted) return;
    handlers.onDone(answer);
  },
  auditEvents: () => staged<Array<Record<string, unknown>>>('/v1/audit/events'),
  llmConfig: () => staged<LLMConfigResponse>('/v1/assistant/llm-config'),
  updateLlmConfig: () => staged<LLMConfigResponse>('/v1/assistant/llm-config'),
  testLlmConfig: async (): Promise<LLMTestResponse> => ({
    reachable: false,
    base_url: 'demo://offline',
    models: [],
    error: 'Demo mode',
  }),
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
  verifyAudit: () =>
    staged<{ ok: boolean; checked: number; broken_seq: number | null; reason: string }>(
      '/v1/audit/verify',
    ),
  importArchive: async () => ({ status: 'demo-readonly' }),
  purgeAll: async (): Promise<PurgeResponse> => ({ status: 'ok', deleted: {} }),
};

export function demoEnabled(): boolean {
  return demoMode;
}
