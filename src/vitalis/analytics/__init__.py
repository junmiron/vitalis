"""Exploratory non-medical longitudinal analytics engine."""

from .body_model import (
    ALL_MORPH_NAMES,
    TwinCalibration,
    TwinInput,
    TwinPoint,
    TwinShapeRegression,
    anchor_fat_mass,
    build_point,
    downsample_points,
    load_twin_calibration,
    load_twin_shape_regression,
    solve_morphs,
)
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
    "ALL_MORPH_NAMES",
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
    "TwinCalibration",
    "TwinInput",
    "TwinPoint",
    "TwinShapeRegression",
    "anchor_fat_mass",
    "build_packet",
    "build_synthetic_export_pack",
    "build_point",
    "compare_periods",
    "compute_quality_summary",
    "compute_trend",
    "detect_change_points",
    "detect_multivariate_shifts",
    "detect_outliers",
    "downsample_points",
    "generate_synthetic_dataset",
    "mahalanobis_scores",
    "load_twin_calibration",
    "load_twin_shape_regression",
    "narrative_input",
    "run_analysis",
    "screen_matrix",
    "screen_pair",
    "segment_comparisons",
    "solve_morphs",
    "weekday_profile",
]
