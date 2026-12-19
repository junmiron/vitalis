"""Pydantic v2 API schemas for Vitalis v2 (strictly non-medical, offline portfolio edition)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

API_VERSION = "2.1.0"


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    api_version: str = API_VERSION
    time_utc: datetime
    records_total: int = 0
    labs_total: int = 0
    metrics_catalog: int = 0
    llm_reachable: bool = False
    llm_models: list[str] = Field(default_factory=list)
    research_preview_enabled: bool = False
    csrf_token: str = ""


class ConnectorInfo(BaseModel):
    source_id: str
    accepted_extensions: list[str]
    max_file_mb: int


class ImportResponse(BaseModel):
    source_id: str
    input_name: str
    input_sha256: str
    records_total: int
    observations_written: int
    daily_rows_written: int
    skipped_existing: int = 0
    skipped_duplicate_file: bool = False
    quarantined_count: int = 0
    quarantined: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ManualEntryRequest(BaseModel):
    metric_id: str
    value: float
    unit: str | None = None
    observed_at: datetime


class ManualEntryResponse(BaseModel):
    metric_id: str
    value: float
    unit: str
    day: date
    source_system: str = "manual"


class MetricBrief(BaseModel):
    metric_id: str
    label_en: str
    label_es: str
    category: str
    loinc_code: str
    ucum_unit: str


class SeriesPointRow(BaseModel):
    date: date
    value: float
    unit: str
    source_system: str


class SeriesResponse(BaseModel):
    metric_id: str
    unit: str
    window_days: int
    points: list[SeriesPointRow] = Field(default_factory=list)


class TrendRow(BaseModel):
    metric_id: str
    window_days: int
    n_points: int
    coverage: float
    slope_per_30d: float | None = None
    ci_low: float | None = None
    ci_high: float | None = None
    mk_pvalue: float | None = None
    mk_tau: float | None = None
    verdict: str
    pct_change: float | None = None
    flags: list[str] = Field(default_factory=list)


class ChangePointRow(BaseModel):
    metric_id: str
    cp_date: date | None = None
    pre_mean: float
    post_mean: float
    delta: float
    effect_size: float | None = None
    shape: str


class OutlierRow(BaseModel):
    metric_id: str
    day: date
    method: str
    magnitude: str
    z_or_score: float
    persisted_days: int
    direction: str
    value: float
    baseline_median: float


class MultivariateShiftRow(BaseModel):
    day: date
    distance: float
    metrics_included: list[str] = Field(default_factory=list)


class CorrelationRow(BaseModel):
    a_metric: str
    b_metric: str
    lag_days: int
    rho: float
    rho_partial: float | None = None
    q_value: float | None = None
    n_days: int
    stability: str
    method: str
    confounders: list[str] = Field(default_factory=list)


class QualityRow(BaseModel):
    metric_id: str
    n_days: int
    window_days: int
    coverage: float
    longest_gap_days: int
    first_day: date | None = None
    last_day: date | None = None
    sources: list[str] = Field(default_factory=list)


class OverviewResponse(BaseModel):
    packet_id: str
    as_of_day: date
    window_days: int
    from_cache: bool
    summary: dict[str, int]
    trends: list[TrendRow] = Field(default_factory=list)
    change_points: list[ChangePointRow] = Field(default_factory=list)
    outliers: list[OutlierRow] = Field(default_factory=list)
    multivariate_shifts: list[MultivariateShiftRow] = Field(default_factory=list)
    correlations: list[CorrelationRow] = Field(default_factory=list)
    quality: list[QualityRow] = Field(default_factory=list)


class PeriodComparisonResponse(BaseModel):
    metric_id: str
    period_a_start: date
    period_a_end: date
    period_b_start: date
    period_b_end: date
    n_a: int
    n_b: int
    median_a: float | None = None
    median_b: float | None = None
    iqr_a: float | None = None
    iqr_b: float | None = None
    mean_a: float | None = None
    mean_b: float | None = None
    hodges_lehmann_shift: float | None = None
    mann_whitney_p: float | None = None
    cliffs_delta: float | None = None
    weekday_profile: list[dict[str, Any]] = Field(default_factory=list)
    series_a: list[SeriesPointRow] = Field(default_factory=list)
    series_b: list[SeriesPointRow] = Field(default_factory=list)


class LabUploadResponse(BaseModel):
    report_id: str
    page_count: int
    reported_at: datetime | None = None
    queued: int
    warnings: list[str] = Field(default_factory=list)
    extraction_method: Literal["pymupdf_table", "medgemma2_vision"] = "pymupdf_table"


class LabResolveRequest(BaseModel):
    ids: list[int] = Field(min_length=1)
    metric_id: str | None = None
    value: float | None = None
    reported_at: str | None = None


class LabResolveResponse(BaseModel):
    confirmed: int = 0
    rejected: int = 0
    skipped: int = 0


class SummarizeRequest(BaseModel):
    window_days: int = Field(default=90, ge=14, le=365)
    language: Literal["en", "es"] = "en"
    plain_language: bool = False


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=1200)


class ResearchPreviewConfigRequest(BaseModel):
    enabled: bool
    acknowledged: bool = False
    notice_version: str = "1.0"


class ResearchPreviewConfigResponse(BaseModel):
    enabled: bool
    acknowledged_at: str | None = None
    notice_version: str = "1.0"


class HypothesisCardOut(BaseModel):
    kind: str
    hypothesis: str
    supporting_evidence_ids: list[str] = Field(default_factory=list)
    counter_evidence_or_limits: str
    next_data_check: str


class LiteratureCardOut(BaseModel):
    topic_id: str
    title: str
    general_concept: str
    scope_note: str
    sources: list[dict[str, str]] = Field(default_factory=list)


class PhaStageTraceOut(BaseModel):
    stage: Literal[
        "orchestrator",
        "data_science",
        "domain_expert",
        "reflective_companion",
        "reflection",
    ]
    mode: Literal["deterministic", "llm"]
    summary: str
    duration_ms: int = 0


class ResearchPreviewPayload(BaseModel):
    observed_summary: str
    observed_evidence_ids: list[str] = Field(default_factory=list)
    hypotheses: list[HypothesisCardOut] = Field(default_factory=list)
    literature_cards: list[LiteratureCardOut] = Field(default_factory=list)
    reflective_notes: list[str] = Field(default_factory=list)
    data_quality_notes: list[str] = Field(default_factory=list)
    questions_for_professional: list[str] = Field(default_factory=list)
    stage_traces: list[PhaStageTraceOut] = Field(default_factory=list)
    preview_notice: str
    reliability_warning: str
    medical_disclaimer: str
    language: Literal["en", "es"] = "en"


class ComplianceAuditOut(BaseModel):
    checked_numbers: int = 0
    citations_verified: int = 0
    causal_violations: int = 0
    clinical_violations: int = 0
    retries: int = 0
    loopback_only: bool = True


class AssistantChatRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    history: list[ChatTurn] = Field(default_factory=list, max_length=8)
    window_days: int = Field(default=90, ge=14, le=365)
    language: Literal["en", "es"] = "en"
    research_preview: bool = False


class AssistantChartSeries(BaseModel):
    name: str
    unit: str = ""
    data: list[float | None] = Field(default_factory=list)


class AssistantChart(BaseModel):
    title: str
    chart_type: Literal["line", "bar"] = "line"
    x_labels: list[str] = Field(default_factory=list)
    series: list[AssistantChartSeries] = Field(default_factory=list)
    subtitle: str | None = None


class AssistantChatResponse(BaseModel):
    answer: str
    epistemic_label: str
    evidence_ids: list[str] = Field(default_factory=list)
    reference_topics: list[str] = Field(default_factory=list)
    references: list[dict[str, Any]] = Field(default_factory=list)
    tool_traces: list[dict[str, Any]] = Field(default_factory=list)
    stage_traces: list[PhaStageTraceOut] = Field(default_factory=list)
    charts: list[AssistantChart] = Field(default_factory=list)
    reliability_warning: str
    medical_disclaimer: str
    language: Literal["en", "es"]
    mode: Literal[
        "llm",
        "deterministic",
        "refusal",
        "experimental_unavailable",
        "experimental_blocked",
        "research_preview",
    ]
    model_id: str
    research_preview: bool = False
    preview_notice: str | None = None
    research_preview_payload: ResearchPreviewPayload | None = None
    compliance_audit: ComplianceAuditOut | None = None


class LLMConfigResponse(BaseModel):
    base_url: str
    model: str
    available_models: list[str] = Field(default_factory=list)
    reachable: bool = False
    temperature: float = 0.15
    top_p: float = 0.9
    top_k: int = 40
    max_tokens: int = 1536
    auto_fallback_to_first_loaded: bool = True


class LLMConfigUpdateRequest(BaseModel):
    base_url: str = Field(min_length=7, max_length=256)
    model: str = Field(min_length=1, max_length=200)
    temperature: float = Field(default=0.15, ge=0.0, le=2.0)
    top_p: float = Field(default=0.9, ge=0.05, le=1.0)
    top_k: int = Field(default=40, ge=0, le=200)
    max_tokens: int = Field(default=1536, ge=128, le=8192)
    auto_fallback_to_first_loaded: bool = True


class LLMTestRequest(BaseModel):
    base_url: str | None = None


class LLMTestResponse(BaseModel):
    reachable: bool
    base_url: str
    models: list[str] = Field(default_factory=list)
    error: str | None = None


class PurgeRequest(BaseModel):
    confirm: Literal["DELETE ALL DATA"]


class PurgeResponse(BaseModel):
    status: Literal["ok"] = "ok"
    deleted: dict[str, int] = Field(default_factory=dict)


class DemoLoadRequest(BaseModel):
    reset: bool = False
    confirm: Literal["DELETE ALL DATA"] | None = None


class TwinInputsOut(BaseModel):
    height_cm: float
    weight_kg: float
    body_fat_pct: float | None = None
    fat_mass_kg: float
    muscle_kg: float
    bmi: float | None = None
    visceral_fat: float | None = None
    waist_cm: float | None = None
    chest_cm: float | None = None
    sex: Literal["masculine", "feminine"] | None = None
    age_years: float | None = None
    hip_cm: float | None = None
    source_system: str
    mixed_source: bool = False


class TwinPointRow(BaseModel):
    date: date
    inputs: TwinInputsOut
    morphs: dict[str, float]
    estimated: list[str] = Field(default_factory=list)
    model_approximate: bool = False


class TwinCoverage(BaseModel):
    dates: int
    weight: float
    body_fat: float


class TwinReferenceOut(BaseModel):
    height_cm: float
    weight_kg: float
    fat_mass_kg: float
    lean_mass_kg: float
    muscle_kg: float
    waist_cm: float


class BodyModelResponse(BaseModel):
    window_days: int
    preset: Literal["study", "studio"] = "study"
    presentation: Literal["masculine", "feminine"] = "masculine"
    preset_default: Literal["study", "studio"] = "study"
    fixture: bool = False
    reference: TwinReferenceOut
    coverage: TwinCoverage
    points: list[TwinPointRow] = Field(default_factory=list)


class TwinSolveRequest(BaseModel):
    date_from: date | None = None
    date_to: date | None = None
    presentation: Literal["masculine", "feminine"] = "masculine"
    sex: Literal["masculine", "feminine"] | None = None
    window_days: int = Field(default=3650, ge=14, le=3650)
    max_points: int = Field(default=200, ge=2, le=2000)
    engine: Literal["auto", "anny", "studio_morph"] = "auto"
    use_filtered: bool = True
    height_cm: float | None = Field(default=None, ge=80, le=250)
    age_years: float | None = Field(default=None, ge=1, le=120)
    waist_cm: float | None = Field(default=None, ge=40, le=220)
    hip_cm: float | None = Field(default=None, ge=40, le=220)
    chest_cm: float | None = Field(default=None, ge=40, le=220)
    calibration_date: date | None = None
    idempotency_key: str | None = Field(default=None, max_length=128)


class TwinProvenanceFieldOut(BaseModel):
    value: float
    sd: float
    source_system: str
    quality: Literal["measured", "device_estimate", "derived", "imputed"]


class TwinBodyStateOut(BaseModel):
    day: date
    presentation_selected: Literal["masculine", "feminine"]
    sex_physiology: Literal["masculine", "feminine"]
    age_years: TwinProvenanceFieldOut
    height_cm: TwinProvenanceFieldOut
    mass_kg: TwinProvenanceFieldOut
    fat_mass_kg: TwinProvenanceFieldOut
    ffm_kg: TwinProvenanceFieldOut
    total_muscle_kg: TwinProvenanceFieldOut
    skeletal_muscle_kg: TwinProvenanceFieldOut
    water_kg: TwinProvenanceFieldOut | None = None
    bone_kg: TwinProvenanceFieldOut | None = None
    visceral_rating: TwinProvenanceFieldOut | None = None
    subcutaneous_pct: TwinProvenanceFieldOut | None = None
    circumferences: dict[str, TwinProvenanceFieldOut] = Field(default_factory=dict)
    athletic_index: float | None = None
    vo2max_est: float | None = None
    weekly_activity_minutes: float | None = None
    composition_tier: Literal["C0", "C1", "C2", "C3"]
    geometry_tier: Literal["G0", "G1", "G2"]
    flags: list[str] = Field(default_factory=list)
    raw_mass_kg: float | None = None
    raw_fat_mass_kg: float | None = None
    raw_ffm_kg: float | None = None


class TwinDeltaPointOut(BaseModel):
    date: date
    inputs_hash: str
    state: TwinBodyStateOut
    theta: dict[str, float]
    achieved: dict[str, float]
    uncertainty_sd: dict[str, float]
    delta_key: str
    delta_scale: float
    delta_bytes: int
    out_of_envelope: bool = False


class TwinTimelineResponse(BaseModel):
    engine: str
    model_version: str
    solver_version: str
    presentation: Literal["masculine", "feminine"]
    vertex_count: int
    triangle_count: int
    etag: str
    points: list[TwinDeltaPointOut] = Field(default_factory=list)
