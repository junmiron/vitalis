"""Pydantic v2 API schemas for Vitalis v2 (strictly non-medical, offline portfolio edition)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

API_VERSION = "2.0.0"


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    api_version: str = API_VERSION
    time_utc: datetime
    records_total: int = 0
    labs_total: int = 0
    metrics_catalog: int = 0
    llm_reachable: bool = False
    llm_models: list[str] = Field(default_factory=list)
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


class LabUploadResponse(BaseModel):
    report_id: str
    page_count: int
    reported_at: datetime | None = None
    queued: int
    warnings: list[str] = Field(default_factory=list)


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


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class AssistantChatRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    history: list[ChatTurn] = Field(default_factory=list)
    window_days: int = Field(default=90, ge=14, le=365)
    language: Literal["en", "es"] = "en"


class AssistantChatResponse(BaseModel):
    answer: str
    epistemic_label: str
    evidence_ids: list[str] = Field(default_factory=list)
    reference_topics: list[str] = Field(default_factory=list)
    references: list[dict[str, Any]] = Field(default_factory=list)
    tool_traces: list[dict[str, Any]] = Field(default_factory=list)
    reliability_warning: str
    medical_disclaimer: str
    language: Literal["en", "es"]
    mode: Literal["llm", "deterministic", "refusal"]
    model_id: str


class PurgeRequest(BaseModel):
    confirm: Literal["DELETE ALL DATA"]


class PurgeResponse(BaseModel):
    status: Literal["ok"] = "ok"
    deleted: dict[str, int] = Field(default_factory=dict)
