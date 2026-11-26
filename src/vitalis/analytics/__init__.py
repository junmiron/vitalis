"""Exploratory non-medical longitudinal analytics engine."""

from .changepoints import ChangePoint, detect_change_points
from .comparisons import (
    PeriodComparison,
    SegmentComparison,
    compare_periods,
    segment_comparisons,
    weekday_profile,
)
from .correlations import (
    DEFAULT_PAIRS,
    CorrelationFinding,
    screen_matrix,
    screen_pair,
)
from .outliers import (
    OutlierEvent,
    detect_multivariate_shifts,
    detect_outliers,
    mahalanobis_scores,
)
from .packet import (
    PACKET_SCHEMA_VERSION,
    EvidencePacket,
    Finding,
    MetricStatSummary,
    build_packet,
    narrative_input,
)
from .pipeline import AnalysisResult, run_analysis
from .quality import MetricQuality, compute_quality_summary
from .synthetic import (
    InjectedPattern,
    SyntheticDataset,
    build_synthetic_export_pack,
    generate_synthetic_dataset,
)
from .trends import TrendResult, compute_trend

__all__ = [
    "AnalysisResult",
    "ChangePoint",
    "CorrelationFinding",
    "DEFAULT_PAIRS",
    "EvidencePacket",
    "Finding",
    "InjectedPattern",
    "MetricQuality",
    "MetricStatSummary",
    "OutlierEvent",
    "PACKET_SCHEMA_VERSION",
    "PeriodComparison",
    "SegmentComparison",
    "SyntheticDataset",
    "TrendResult",
    "build_packet",
    "build_synthetic_export_pack",
    "compare_periods",
    "compute_quality_summary",
    "compute_trend",
    "detect_change_points",
    "detect_multivariate_shifts",
    "detect_outliers",
    "generate_synthetic_dataset",
    "mahalanobis_scores",
    "narrative_input",
    "run_analysis",
    "screen_matrix",
    "screen_pair",
    "segment_comparisons",
    "weekday_profile",
]
