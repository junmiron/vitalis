"""Model-neutral BodyState and PhysicalTargets schemas for the Digital Twin v2 engine."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any, Literal

QualityKind = Literal["measured", "device_estimate", "derived", "imputed"]
CompositionTier = Literal["C0", "C1", "C2", "C3"]
GeometryTier = Literal["G0", "G1", "G2"]

CIRCUMFERENCE_NAMES: tuple[str, ...] = (
    "waist",
    "hip",
    "chest",
    "neck",
    "thigh",
    "upper_arm",
    "bust",
    "underbust",
)


@dataclass(frozen=True, slots=True)
class ProvenanceField:
    """Single scalar estimate with uncertainty, source provenance, and quality tag."""

    value: float
    sd: float
    source_system: str
    quality: QualityKind

    def to_dict(self) -> dict[str, Any]:
        return {
            "value": round(float(self.value), 4),
            "sd": round(float(self.sd), 4),
            "source_system": self.source_system,
            "quality": self.quality,
        }


@dataclass(frozen=True, slots=True)
class BodyState:
    """Complete, consistent per-day physical body state with decoupled C/G tiers."""

    day: date
    presentation_selected: Literal["masculine", "feminine"]
    sex_physiology: Literal["masculine", "feminine"]
    age_years: ProvenanceField
    height_cm: ProvenanceField
    mass_kg: ProvenanceField
    fat_mass_kg: ProvenanceField
    ffm_kg: ProvenanceField
    total_muscle_kg: ProvenanceField
    skeletal_muscle_kg: ProvenanceField
    water_kg: ProvenanceField | None
    bone_kg: ProvenanceField | None
    visceral_rating: ProvenanceField | None
    subcutaneous_pct: ProvenanceField | None
    circumferences: dict[str, ProvenanceField] = field(default_factory=dict)
    segmental: dict[str, float] = field(default_factory=dict)
    athletic_index: float | None = None
    vo2max_est: float | None = None
    weekly_activity_minutes: float | None = None
    composition_tier: CompositionTier = "C0"
    geometry_tier: GeometryTier = "G0"
    flags: tuple[str, ...] = ()
    raw_mass_kg: float | None = None
    raw_fat_mass_kg: float | None = None
    raw_ffm_kg: float | None = None

    def body_fat_pct(self) -> float:
        if self.mass_kg.value <= 0:
            return 0.0
        return max(0.0, min(100.0, 100.0 * self.fat_mass_kg.value / self.mass_kg.value))

    def bmi(self) -> float:
        h_m = self.height_cm.value / 100.0
        if h_m <= 0:
            return 0.0
        return self.mass_kg.value / (h_m * h_m)

    def to_dict(self) -> dict[str, Any]:
        return {
            "day": self.day.isoformat(),
            "presentation_selected": self.presentation_selected,
            "sex_physiology": self.sex_physiology,
            "age_years": self.age_years.to_dict(),
            "height_cm": self.height_cm.to_dict(),
            "mass_kg": self.mass_kg.to_dict(),
            "fat_mass_kg": self.fat_mass_kg.to_dict(),
            "ffm_kg": self.ffm_kg.to_dict(),
            "total_muscle_kg": self.total_muscle_kg.to_dict(),
            "skeletal_muscle_kg": self.skeletal_muscle_kg.to_dict(),
            "water_kg": self.water_kg.to_dict() if self.water_kg else None,
            "bone_kg": self.bone_kg.to_dict() if self.bone_kg else None,
            "visceral_rating": self.visceral_rating.to_dict() if self.visceral_rating else None,
            "subcutaneous_pct": self.subcutaneous_pct.to_dict() if self.subcutaneous_pct else None,
            "circumferences": {k: v.to_dict() for k, v in sorted(self.circumferences.items())},
            "segmental": {k: round(float(v), 4) for k, v in sorted(self.segmental.items())},
            "athletic_index": round(float(self.athletic_index), 4)
            if self.athletic_index is not None
            else None,
            "vo2max_est": round(float(self.vo2max_est), 3) if self.vo2max_est is not None else None,
            "weekly_activity_minutes": round(float(self.weekly_activity_minutes), 2)
            if self.weekly_activity_minutes is not None
            else None,
            "composition_tier": self.composition_tier,
            "geometry_tier": self.geometry_tier,
            "flags": list(self.flags),
            "raw_mass_kg": round(float(self.raw_mass_kg), 4)
            if self.raw_mass_kg is not None
            else None,
            "raw_fat_mass_kg": round(float(self.raw_fat_mass_kg), 4)
            if self.raw_fat_mass_kg is not None
            else None,
            "raw_ffm_kg": round(float(self.raw_ffm_kg), 4) if self.raw_ffm_kg is not None else None,
        }

    def inputs_hash(self) -> str:
        payload = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


@dataclass(frozen=True, slots=True)
class TargetScalar:
    value: float
    sd: float


@dataclass(frozen=True, slots=True)
class PhysicalTargets:
    """Numeric physical targets emitted by Target Builder (strictly non-circular)."""

    day: date
    presentation_selected: Literal["masculine", "feminine"]
    sex_physiology: Literal["masculine", "feminine"]
    age_years: float
    bmi: float
    height_cm: TargetScalar
    target_volume_l: float
    volume_sd_l: float
    circumferences_cm: dict[str, TargetScalar] = field(default_factory=dict)
    segmental_fractions: dict[str, float] = field(default_factory=dict)
    athletic_index: float | None = None
    visceral_rating: float | None = None
    body_fat_pct: float | None = None
    skeletal_muscle_ratio: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


__all__ = [
    "CIRCUMFERENCE_NAMES",
    "BodyState",
    "CompositionTier",
    "GeometryTier",
    "PhysicalTargets",
    "ProvenanceField",
    "QualityKind",
    "TargetScalar",
]
