/* AUTO-GENERATED from FastAPI OpenAPI schema via scripts/gen_api_types.py — DO NOT EDIT. */

export interface AssistantChart {
  title: string;
  chart_type?: "line" | "bar";
  x_labels?: Array<string>;
  series?: Array<AssistantChartSeries>;
  subtitle?: string | null;
}

export interface AssistantChartSeries {
  name: string;
  unit?: string;
  data?: Array<number | null>;
}

export interface AssistantChatRequest {
  question: string;
  history?: Array<ChatTurn>;
  window_days?: number;
  language?: "en" | "es";
  research_preview?: boolean;
}

export interface AssistantChatResponse {
  answer: string;
  epistemic_label: string;
  evidence_ids?: Array<string>;
  reference_topics?: Array<string>;
  references?: Array<Record<string, unknown>>;
  tool_traces?: Array<Record<string, unknown>>;
  stage_traces?: Array<PhaStageTraceOut>;
  charts?: Array<AssistantChart>;
  reliability_warning: string;
  medical_disclaimer: string;
  language: "en" | "es";
  mode: "llm" | "deterministic" | "refusal" | "experimental_unavailable" | "experimental_blocked" | "research_preview";
  model_id: string;
  research_preview?: boolean;
  preview_notice?: string | null;
  research_preview_payload?: ResearchPreviewPayload | null;
  compliance_audit?: ComplianceAuditOut | null;
}

export interface BodyModelResponse {
  window_days: number;
  preset?: "study" | "studio";
  presentation?: "masculine" | "feminine";
  preset_default?: "study" | "studio";
  fixture?: boolean;
  reference: TwinReferenceOut;
  coverage: TwinCoverage;
  points?: Array<TwinPointRow>;
}

export interface Body_import_data_archive_v1_import_post {
  file: string;
}

export interface Body_import_file_endpoint_v1_imports__source_id__post {
  file: string;
}

export interface Body_upload_lab_pdf_v1_labs_upload_post {
  file: string;
  use_vision?: boolean;
}

export interface ChangePointRow {
  metric_id: string;
  cp_date?: string | null;
  pre_mean: number;
  post_mean: number;
  delta: number;
  effect_size?: number | null;
  shape: string;
}

export interface ChatTurn {
  role: "user" | "assistant";
  content: string;
}

export interface ComplianceAuditOut {
  checked_numbers?: number;
  citations_verified?: number;
  causal_violations?: number;
  clinical_violations?: number;
  retries?: number;
  loopback_only?: boolean;
}

export interface ConnectorInfo {
  source_id: string;
  accepted_extensions: Array<string>;
  max_file_mb: number;
}

export interface CorrelationRow {
  a_metric: string;
  b_metric: string;
  lag_days: number;
  rho: number;
  rho_partial?: number | null;
  q_value?: number | null;
  n_days: number;
  stability: string;
  method: string;
  confounders?: Array<string>;
}

export interface DemoLoadRequest {
  reset?: boolean;
  confirm?: string | null;
}

export interface HTTPValidationError {
  detail?: Array<ValidationError>;
}

export interface HealthResponse {
  status?: string;
  api_version?: string;
  time_utc: string;
  records_total?: number;
  labs_total?: number;
  metrics_catalog?: number;
  llm_reachable?: boolean;
  llm_models?: Array<string>;
  research_preview_enabled?: boolean;
  csrf_token?: string;
}

export interface HypothesisCardOut {
  kind: string;
  hypothesis: string;
  supporting_evidence_ids?: Array<string>;
  counter_evidence_or_limits: string;
  next_data_check: string;
}

export interface ImportResponse {
  source_id: string;
  input_name: string;
  input_sha256: string;
  records_total: number;
  observations_written: number;
  daily_rows_written: number;
  skipped_existing?: number;
  skipped_duplicate_file?: boolean;
  quarantined_count?: number;
  quarantined?: Array<Record<string, unknown>>;
  warnings?: Array<string>;
}

export interface LLMConfigResponse {
  base_url: string;
  model: string;
  available_models?: Array<string>;
  reachable?: boolean;
  temperature?: number;
  top_p?: number;
  top_k?: number;
  max_tokens?: number;
  auto_fallback_to_first_loaded?: boolean;
}

export interface LLMConfigUpdateRequest {
  base_url: string;
  model: string;
  temperature?: number;
  top_p?: number;
  top_k?: number;
  max_tokens?: number;
  auto_fallback_to_first_loaded?: boolean;
}

export interface LLMTestRequest {
  base_url?: string | null;
}

export interface LLMTestResponse {
  reachable: boolean;
  base_url: string;
  models?: Array<string>;
  error?: string | null;
}

export interface LabResolveRequest {
  ids: Array<number>;
  metric_id?: string | null;
  value?: number | null;
  reported_at?: string | null;
}

export interface LabResolveResponse {
  confirmed?: number;
  rejected?: number;
  skipped?: number;
}

export interface LabUploadResponse {
  report_id: string;
  page_count: number;
  reported_at?: string | null;
  queued: number;
  warnings?: Array<string>;
  extraction_method?: "pymupdf_table" | "medgemma2_vision";
}

export interface LiteratureCardOut {
  topic_id: string;
  title: string;
  general_concept: string;
  scope_note: string;
  sources?: Array<Record<string, string>>;
}

export interface ManualEntryRequest {
  metric_id: string;
  value: number;
  unit?: string | null;
  observed_at: string;
}

export interface ManualEntryResponse {
  metric_id: string;
  value: number;
  unit: string;
  day: string;
  source_system?: string;
}

export interface MetricBrief {
  metric_id: string;
  label_en: string;
  label_es: string;
  category: string;
  loinc_code: string;
  ucum_unit: string;
}

export interface MultivariateShiftRow {
  day: string;
  distance: number;
  metrics_included?: Array<string>;
}

export interface OutlierRow {
  metric_id: string;
  day: string;
  method: string;
  magnitude: string;
  z_or_score: number;
  persisted_days: number;
  direction: string;
  value: number;
  baseline_median: number;
}

export interface OverviewResponse {
  packet_id: string;
  as_of_day: string;
  window_days: number;
  from_cache: boolean;
  summary: Record<string, number>;
  trends?: Array<TrendRow>;
  change_points?: Array<ChangePointRow>;
  outliers?: Array<OutlierRow>;
  multivariate_shifts?: Array<MultivariateShiftRow>;
  correlations?: Array<CorrelationRow>;
  quality?: Array<QualityRow>;
}

export interface PeriodComparisonResponse {
  metric_id: string;
  period_a_start: string;
  period_a_end: string;
  period_b_start: string;
  period_b_end: string;
  n_a: number;
  n_b: number;
  median_a?: number | null;
  median_b?: number | null;
  iqr_a?: number | null;
  iqr_b?: number | null;
  mean_a?: number | null;
  mean_b?: number | null;
  hodges_lehmann_shift?: number | null;
  mann_whitney_p?: number | null;
  cliffs_delta?: number | null;
  weekday_profile?: Array<Record<string, unknown>>;
  series_a?: Array<SeriesPointRow>;
  series_b?: Array<SeriesPointRow>;
}

export interface PhaStageTraceOut {
  stage: "orchestrator" | "data_science" | "domain_expert" | "reflective_companion" | "reflection";
  mode: "deterministic" | "llm";
  summary: string;
  duration_ms?: number;
}

export interface PurgeRequest {
  confirm: string;
}

export interface PurgeResponse {
  status?: string;
  deleted?: Record<string, number>;
}

export interface QualityRow {
  metric_id: string;
  n_days: number;
  window_days: number;
  coverage: number;
  longest_gap_days: number;
  first_day?: string | null;
  last_day?: string | null;
  sources?: Array<string>;
}

export interface ResearchPreviewConfigRequest {
  enabled: boolean;
  acknowledged?: boolean;
  notice_version?: string;
}

export interface ResearchPreviewConfigResponse {
  enabled: boolean;
  acknowledged_at?: string | null;
  notice_version?: string;
}

export interface ResearchPreviewPayload {
  observed_summary: string;
  observed_evidence_ids?: Array<string>;
  hypotheses?: Array<HypothesisCardOut>;
  literature_cards?: Array<LiteratureCardOut>;
  reflective_notes?: Array<string>;
  data_quality_notes?: Array<string>;
  questions_for_professional?: Array<string>;
  stage_traces?: Array<PhaStageTraceOut>;
  preview_notice: string;
  reliability_warning: string;
  medical_disclaimer: string;
  language?: "en" | "es";
}

export interface SeriesPointRow {
  date: string;
  value: number;
  unit: string;
  source_system: string;
}

export interface SeriesResponse {
  metric_id: string;
  unit: string;
  window_days: number;
  points?: Array<SeriesPointRow>;
}

export interface SummarizeRequest {
  window_days?: number;
  language?: "en" | "es";
  plain_language?: boolean;
}

export interface TrendRow {
  metric_id: string;
  window_days: number;
  n_points: number;
  coverage: number;
  slope_per_30d?: number | null;
  ci_low?: number | null;
  ci_high?: number | null;
  mk_pvalue?: number | null;
  mk_tau?: number | null;
  verdict: string;
  pct_change?: number | null;
  flags?: Array<string>;
}

export interface TwinBodyStateOut {
  day: string;
  presentation_selected: "masculine" | "feminine";
  sex_physiology: "masculine" | "feminine";
  age_years: TwinProvenanceFieldOut;
  height_cm: TwinProvenanceFieldOut;
  mass_kg: TwinProvenanceFieldOut;
  fat_mass_kg: TwinProvenanceFieldOut;
  ffm_kg: TwinProvenanceFieldOut;
  total_muscle_kg: TwinProvenanceFieldOut;
  skeletal_muscle_kg: TwinProvenanceFieldOut;
  water_kg?: TwinProvenanceFieldOut | null;
  bone_kg?: TwinProvenanceFieldOut | null;
  visceral_rating?: TwinProvenanceFieldOut | null;
  subcutaneous_pct?: TwinProvenanceFieldOut | null;
  circumferences?: Record<string, TwinProvenanceFieldOut>;
  athletic_index?: number | null;
  vo2max_est?: number | null;
  weekly_activity_minutes?: number | null;
  composition_tier: "C0" | "C1" | "C2" | "C3";
  geometry_tier: "G0" | "G1" | "G2";
  flags?: Array<string>;
  raw_mass_kg?: number | null;
  raw_fat_mass_kg?: number | null;
  raw_ffm_kg?: number | null;
}

export interface TwinCoverage {
  dates: number;
  weight: number;
  body_fat: number;
}

export interface TwinDeltaPointOut {
  date: string;
  inputs_hash: string;
  state: TwinBodyStateOut;
  theta: Record<string, number>;
  achieved: Record<string, number>;
  uncertainty_sd: Record<string, number>;
  delta_key: string;
  delta_scale: number;
  delta_bytes: number;
  out_of_envelope?: boolean;
}

export interface TwinInputsOut {
  height_cm: number;
  weight_kg: number;
  body_fat_pct?: number | null;
  fat_mass_kg: number;
  muscle_kg: number;
  bmi?: number | null;
  visceral_fat?: number | null;
  waist_cm?: number | null;
  chest_cm?: number | null;
  sex?: "masculine" | "feminine" | null;
  age_years?: number | null;
  hip_cm?: number | null;
  source_system: string;
  mixed_source?: boolean;
}

export interface TwinPointRow {
  date: string;
  inputs: TwinInputsOut;
  morphs: Record<string, number>;
  estimated?: Array<string>;
  model_approximate?: boolean;
}

export interface TwinProvenanceFieldOut {
  value: number;
  sd: number;
  source_system: string;
  quality: "measured" | "device_estimate" | "derived" | "imputed";
}

export interface TwinReferenceOut {
  height_cm: number;
  weight_kg: number;
  fat_mass_kg: number;
  lean_mass_kg: number;
  muscle_kg: number;
  waist_cm: number;
}

export interface TwinSolveRequest {
  date_from?: string | null;
  date_to?: string | null;
  presentation?: "masculine" | "feminine";
  sex?: "masculine" | "feminine" | null;
  window_days?: number;
  max_points?: number;
  engine?: "auto" | "anny" | "studio_morph";
  use_filtered?: boolean;
  height_cm?: number | null;
  age_years?: number | null;
  waist_cm?: number | null;
  hip_cm?: number | null;
  chest_cm?: number | null;
  calibration_date?: string | null;
  idempotency_key?: string | null;
}

export interface TwinTimelineResponse {
  engine: string;
  model_version: string;
  solver_version: string;
  presentation: "masculine" | "feminine";
  vertex_count: number;
  triangle_count: number;
  etag: string;
  points?: Array<TwinDeltaPointOut>;
}

export interface ValidationError {
  loc: Array<string | number>;
  msg: string;
  type: string;
  input?: unknown;
  ctx?: Record<string, unknown>;
}
