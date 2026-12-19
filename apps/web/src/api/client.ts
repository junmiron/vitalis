import type {
  AssistantChatRequest,
  BodyModelResponse,
  AssistantChatResponse,
  ChangePointRow,
  ConnectorInfo,
  CorrelationRow,
  HealthResponse,
  ImportResponse,
  LLMConfigResponse,
  LLMConfigUpdateRequest,
  LLMTestResponse,
  LabResolveRequest,
  LabResolveResponse,
  LabUploadResponse,
  ManualEntryRequest,
  ManualEntryResponse,
  MetricBrief,
  OutlierRow,
  OverviewResponse,
  PeriodComparisonResponse,
  PurgeResponse,
  QualityRow,
  ResearchPreviewConfigRequest,
  ResearchPreviewConfigResponse,
  SeriesResponse,
  TrendRow,
  TwinSolveRequest,
  TwinTimelineResponse,
} from './schema.generated';

export type {
  AssistantChart,
  AssistantChartSeries,
  AssistantChatRequest,
  BodyModelResponse,
  AssistantChatResponse,
  ChangePointRow,
  ComplianceAuditOut,
  ConnectorInfo,
  CorrelationRow,
  HealthResponse,
  HypothesisCardOut,
  ImportResponse,
  LLMConfigResponse,
  LLMConfigUpdateRequest,
  LLMTestResponse,
  LabResolveResponse,
  LabUploadResponse,
  LiteratureCardOut,
  ManualEntryResponse,
  MetricBrief,
  OutlierRow,
  OverviewResponse,
  PeriodComparisonResponse,
  PhaStageTraceOut,
  PurgeResponse,
  QualityRow,
  ResearchPreviewConfigRequest,
  ResearchPreviewConfigResponse,
  ResearchPreviewPayload,
  SeriesPointRow,
  SeriesResponse,
  TrendRow,
  TwinBodyStateOut,
  TwinDeltaPointOut,
  TwinInputsOut,
  TwinPointRow,
  TwinProvenanceFieldOut,
  TwinSolveRequest,
  TwinTimelineResponse,
} from './schema.generated';

export class ApiError extends Error {
  status: number;
  code: string;
  constructor(status: number, code = 'api_error', message = `HTTP ${status}`) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

let cachedCsrf = '';

function readCookie(name: string): string {
  const prefix = `${name}=`;
  for (const part of document.cookie.split(';')) {
    const trimmed = part.trim();
    if (trimmed.startsWith(prefix)) {
      return decodeURIComponent(trimmed.slice(prefix.length));
    }
  }
  return '';
}

function getCsrfToken(): string {
  return readCookie('vitalis_csrf') || cachedCsrf;
}

async function ensureCsrf(): Promise<string> {
  const existing = getCsrfToken();
  if (existing) return existing;
  const health = await request<HealthResponse>('/v1/healthz');
  cachedCsrf = health.csrf_token || '';
  return cachedCsrf;
}

async function parseError(res: Response): Promise<ApiError> {
  try {
    const body = (await res.json()) as { detail?: { code?: string; message?: string } | string };
    if (typeof body.detail === 'object' && body.detail) {
      return new ApiError(res.status, body.detail.code ?? 'api_error', body.detail.message ?? `HTTP ${res.status}`);
    }
    if (typeof body.detail === 'string') {
      return new ApiError(res.status, 'api_error', body.detail);
    }
  } catch {
    // ignore non-JSON error
  }
  return new ApiError(res.status, 'api_error', `HTTP ${res.status}`);
}

async function request<T>(path: string, init?: RequestInit, needsCsrf = false): Promise<T> {
  const headers = new Headers(init?.headers);
  if (!headers.has('Accept')) headers.set('Accept', 'application/json');
  if (needsCsrf) {
    const csrf = await ensureCsrf();
    if (csrf) headers.set('X-Vitalis-CSRF', csrf);
  }
  const res = await fetch(path, { ...init, headers, credentials: 'same-origin' });
  if (!res.ok) throw await parseError(res);
  return (await res.json()) as T;
}

export async function downloadBlob(path: string, filename: string, needsCsrf = false): Promise<void> {
  const headers = new Headers();
  if (needsCsrf) {
    const csrf = await ensureCsrf();
    if (csrf) headers.set('X-Vitalis-CSRF', csrf);
  }
  const res = await fetch(path, { headers, credentials: 'same-origin' });
  if (!res.ok) throw await parseError(res);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export interface EvidenceDetailItem {
  id: string;
  type: string;
  title: string;
  detail: string;
  link: string;
}

export interface SummaryEnvelope {
  summary: {
    headline: string;
    sections: Array<{ category: string; title: string; body: string; evidence_ids: string[] }>;
    limitations: string[];
    reference_topics: string[];
    reliability_warning: string;
    medical_disclaimer: string;
    language: string;
    mode: 'llm' | 'deterministic';
  };
  references: Array<{
    topic_id: string;
    title: string;
    summary: string;
    scope_note: string;
    sources: Array<{ title: string; publisher: string; url: string }>;
  }>;
  evidence_details?: Record<string, EvidenceDetailItem>;
  model_id: string;
}

export interface TwinShapeQuery {
  height_cm?: number;
  sex?: 'masculine' | 'feminine';
  age_years?: number;
  hip_cm?: number;
  waist_cm?: number;
  chest_cm?: number;
  calibration_date?: string;
}

const nativeApi = {
  async healthz(signal?: AbortSignal): Promise<HealthResponse> {
    const res = await request<HealthResponse>('/v1/healthz', { signal });
    if (res.csrf_token) cachedCsrf = res.csrf_token;
    return res;
  },
  metrics: (signal?: AbortSignal) => request<MetricBrief[]>('/v1/catalog/metrics', { signal }),
  overview: (windowDays = 90, signal?: AbortSignal) =>
    request<OverviewResponse>(`/v1/analytics/overview?window_days=${windowDays}`, { signal }),
  refreshAnalysis: (windowDays = 90) =>
    request<OverviewResponse>(`/v1/analytics/refresh?window_days=${windowDays}`, { method: 'POST' }, true),
  series: (metricId: string, windowDays = 90, signal?: AbortSignal) =>
    request<SeriesResponse>(
      `/v1/analytics/series/${encodeURIComponent(metricId)}?window_days=${windowDays}`,
      { signal },
    ),
  trend: (metricId: string, windowDays = 90, signal?: AbortSignal) =>
    request<TrendRow>(`/v1/analytics/trends/${encodeURIComponent(metricId)}?window_days=${windowDays}`, { signal }),
  changePoints: (metricId?: string, windowDays = 180, signal?: AbortSignal) =>
    request<ChangePointRow[]>(
      `/v1/analytics/change-points?window_days=${windowDays}${metricId ? `&metric_id=${encodeURIComponent(metricId)}` : ''}`,
      { signal },
    ),
  outliers: (windowDays = 90, signal?: AbortSignal) =>
    request<OutlierRow[]>(`/v1/analytics/outliers?window_days=${windowDays}`, { signal }),
  correlations: (windowDays = 90, signal?: AbortSignal) =>
    request<CorrelationRow[]>(`/v1/analytics/correlations?window_days=${windowDays}`, { signal }),
  correlationPair: (aMetric: string, bMetric: string, confounder?: string, windowDays = 180) =>
    request<CorrelationRow | null>(
      `/v1/analytics/correlations/pair?a_metric=${encodeURIComponent(aMetric)}&b_metric=${encodeURIComponent(bMetric)}&window_days=${windowDays}${confounder ? `&confounder=${encodeURIComponent(confounder)}` : ''}`,
    ),
  comparePeriods: (metricId: string, days = 30, signal?: AbortSignal) =>
    request<PeriodComparisonResponse>(
      `/v1/analytics/compare?metric_id=${encodeURIComponent(metricId)}&days=${days}`,
      { signal },
    ),
  quality: (windowDays = 90, signal?: AbortSignal) =>
    request<QualityRow[]>(`/v1/analytics/quality?window_days=${windowDays}`, { signal }),
  bodyModel: (
    preset: 'study' | 'studio' = 'study',
    presentation: 'masculine' | 'feminine' = 'masculine',
    windowDays = 3650,
    maxPoints = 400,
    shape: TwinShapeQuery = {},
    signal?: AbortSignal,
  ) => {
    const params = new URLSearchParams({
      preset,
      presentation,
      window_days: String(windowDays),
      max_points: String(maxPoints),
    });
    for (const [key, value] of Object.entries(shape)) {
      if (value !== undefined && value !== null) params.set(key, String(value));
    }
    return request<BodyModelResponse>(`/v1/analytics/body-model?${params.toString()}`, { signal });
  },
  twinsTimeline: (
    presentation: 'masculine' | 'feminine' = 'masculine',
    windowDays = 3650,
    maxPoints = 200,
    shape: TwinShapeQuery & { use_filtered?: boolean; engine?: 'auto' | 'anny' | 'studio_morph' } = {},
    signal?: AbortSignal,
  ) => {
    const params = new URLSearchParams({
      presentation,
      window_days: String(windowDays),
      max_points: String(maxPoints),
      use_filtered: String(shape.use_filtered ?? true),
      engine: shape.engine ?? 'auto',
    });
    if (shape.height_cm !== undefined) params.set('height_cm', String(shape.height_cm));
    if (shape.sex !== undefined) params.set('sex', shape.sex);
    if (shape.age_years !== undefined) params.set('age_years', String(shape.age_years));
    if (shape.hip_cm !== undefined) params.set('hip_cm', String(shape.hip_cm));
    if (shape.waist_cm !== undefined) params.set('waist_cm', String(shape.waist_cm));
    if (shape.chest_cm !== undefined) params.set('chest_cm', String(shape.chest_cm));
    if (shape.calibration_date !== undefined) params.set('calibration_date', shape.calibration_date);
    return request<TwinTimelineResponse>(`/v1/twins/timeline?${params.toString()}`, { signal });
  },
  twinsSolve: (body: TwinSolveRequest, signal?: AbortSignal) =>
    request<TwinTimelineResponse>(
      '/v1/twins/solve',
      { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal },
      true,
    ),
  twinBaseMeshUrl: (
    presentation: 'masculine' | 'feminine' = 'masculine',
    engine: 'auto' | 'anny' | 'studio_morph' = 'auto',
  ) => `/v1/twins/base-mesh?presentation=${encodeURIComponent(presentation)}&engine=${encodeURIComponent(engine)}`,
  twinDeltaUrl: (deltaKey: string) => `/v1/twins/deltas/${encodeURIComponent(deltaKey)}`,
  referenceFor: (topicId: string, lang: 'en' | 'es', signal?: AbortSignal) =>
    request<{
      topic_id: string;
      title: string;
      summary: string;
      scope_note: string;
      sources: Array<{ title: string; publisher: string; url: string }>;
    }>(`/v1/references/${encodeURIComponent(topicId)}?language=${lang}`, { signal }),
  connectors: (signal?: AbortSignal) => request<ConnectorInfo[]>('/v1/imports/connectors', { signal }),
  importHistory: (signal?: AbortSignal) =>
    request<Array<Record<string, unknown>>>('/v1/imports/history', { signal }),
  quarantine: (signal?: AbortSignal) =>
    request<Array<Record<string, unknown>>>('/v1/imports/quarantine', { signal }),
  loadDemo: (reset = false, confirm?: 'DELETE ALL DATA') => {
    const idempotencyKey =
      typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
        ? crypto.randomUUID()
        : `demo-${Date.now()}-${Math.random().toString(36).slice(2)}`;
    return request<Record<string, unknown>>(
      '/v1/imports/demo',
      {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Idempotency-Key': idempotencyKey,
        },
        body: JSON.stringify(reset ? { reset: true, confirm } : {}),
      },
      true,
    );
  },
  uploadImport: (sourceId: string, file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<ImportResponse>(`/v1/imports/${encodeURIComponent(sourceId)}`, { method: 'POST', body: fd }, true);
  },
  manualEntry: (body: ManualEntryRequest) =>
    request<ManualEntryResponse>(
      '/v1/imports/manual',
      { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) },
      true,
    ),
  uploadLabPdf: (file: File, useVision = false) => {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('use_vision', String(useVision));
    return request<LabUploadResponse>('/v1/labs/upload', { method: 'POST', body: fd }, true);
  },
  labReview: (status = 'pending', signal?: AbortSignal) =>
    request<Array<Record<string, unknown>>>(`/v1/labs/review?status=${status}`, { signal }),
  confirmLabs: (body: LabResolveRequest) =>
    request<LabResolveResponse>(
      '/v1/labs/review/confirm',
      { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) },
      true,
    ),
  rejectLabs: (body: LabResolveRequest) =>
    request<LabResolveResponse>(
      '/v1/labs/review/reject',
      { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) },
      true,
    ),
  labTimeline: (signal?: AbortSignal) =>
    request<Array<Record<string, unknown>>>('/v1/labs/timeline', { signal }),
  summarize: (windowDays: number, language: 'en' | 'es', plainLanguage = false) =>
    request<SummaryEnvelope>(
      '/v1/assistant/summarize',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          window_days: windowDays,
          language,
          plain_language: plainLanguage,
        }),
      },
      true,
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
    const csrf = await ensureCsrf();
    const headers: Record<string, string> = {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
    };
    if (csrf) headers['X-Vitalis-CSRF'] = csrf;
    const res = await fetch('/v1/assistant/chat/stream', {
      method: 'POST',
      headers,
      body: JSON.stringify(body),
      credentials: 'same-origin',
      signal,
    });
    if (!res.ok) throw await parseError(res);
    if (!res.body) throw new ApiError(500, 'stream_missing', 'No stream body returned');

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    const processLines = (lines: string[]) => {
      for (const raw of lines) {
        const line = raw.trim();
        if (!line.startsWith('data:')) continue;
        const jsonPart = line.slice(5).trim();
        if (!jsonPart) continue;
        const msg = JSON.parse(jsonPart) as {
          event?: string;
          code?: string;
          message?: string;
          stage?: string;
          status?: string;
          summary?: string;
          delta?: string;
          done?: boolean;
          response?: AssistantChatResponse;
        };
        if (msg.event === 'error') {
          throw new ApiError(500, msg.code || 'stream_error', msg.message || 'Assistant stream error');
        }
        if (typeof msg.stage === 'string' && typeof msg.status === 'string') {
          handlers.onStage?.({
            stage: msg.stage,
            status: msg.status,
            summary: msg.summary ?? '',
          });
        }
        if (typeof msg.delta === 'string') handlers.onDelta(msg.delta);
        if (msg.done && msg.response) handlers.onDone(msg.response);
      }
    };

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n');
      buffer = lines.pop() ?? '';
      processLines(lines);
    }
    if (buffer.trim()) processLines([buffer]);
  },
  auditEvents: (signal?: AbortSignal) =>
    request<Array<Record<string, unknown>>>('/v1/audit/events', { signal }),
  llmConfig: (signal?: AbortSignal) =>
    request<LLMConfigResponse>('/v1/assistant/llm-config', { signal }),
  updateLlmConfig: (body: LLMConfigUpdateRequest) =>
    request<LLMConfigResponse>(
      '/v1/assistant/llm-config',
      { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) },
      true,
    ),
  testLlmConfig: (baseUrl?: string) =>
    request<LLMTestResponse>(
      '/v1/assistant/llm-config/test',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ base_url: baseUrl || null }),
      },
      true,
    ),
  setResearchPreview: (body: ResearchPreviewConfigRequest) =>
    request<ResearchPreviewConfigResponse>(
      '/v1/assistant/research-preview',
      { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) },
      true,
    ),
  verifyAudit: () =>
    request<{ ok: boolean; checked: number; broken_seq: number | null; reason: string }>('/v1/audit/verify'),
  importArchive: (file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<Record<string, unknown>>('/v1/import', { method: 'POST', body: fd }, true);
  },
  purgeAll: (confirm: string) =>
    request<PurgeResponse>(
      '/v1/data/purge',
      { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ confirm }) },
      true,
    ),
};

export type NativeApi = typeof nativeApi;

export const api = new Proxy(nativeApi, {
  get(target, prop, receiver) {
    const override = typeof window === 'undefined' ? undefined : window.__VITALIS_DEMO_API__;
    if (override && typeof prop === 'string' && prop in override) return override[prop];
    return Reflect.get(target, prop, receiver);
  },
}) as NativeApi;
