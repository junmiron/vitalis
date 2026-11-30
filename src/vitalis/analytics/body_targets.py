"""Build-time body-shape fitting targets.

This module is not imported by the running app. It gives offline model adapters a
common target container so their parameter names stay outside the analytics layer.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .body_model import TwinInput


BODY_DENSITY_KG_M3 = 1000.0
DEFAULT_SEGMENTAL_FRACTIONS: dict[str, float] = {
    "arm_l": 0.06,
    "arm_r": 0.06,
    "thigh_l": 0.19,
    "thigh_r": 0.19,
    "trunk": 0.50,
}


@dataclass(frozen=True)
class BodyTargets:
    """Model-neutral fitting inputs derived from recorded composition values."""

    height_cm: float
    weight_kg: float
    fat_mass_kg: float
    muscle_kg: float
    body_fat_pct: float | None
    sex: str | None
    age_years: float | None
    waist_cm: float | None
    hip_cm: float | None = None
    volume_m3: float = 0.0
    circumferences_cm: dict[str, float] = field(default_factory=dict)
    segmental_fractions: dict[str, float] = field(
        default_factory=lambda: dict(DEFAULT_SEGMENTAL_FRACTIONS)
    )

    @classmethod
    def from_twin_input(cls, subject: TwinInput) -> BodyTargets:
        """Build targets; extra circumferences are build-time values only."""
        circumferences: dict[str, float] = {}
        if subject.waist_cm is not None:
            circumferences["waist"] = float(subject.waist_cm)
        return cls(
            height_cm=float(subject.height_cm),
            weight_kg=float(subject.weight_kg),
            fat_mass_kg=float(subject.fat_mass_kg),
            muscle_kg=float(subject.muscle_kg),
            body_fat_pct=subject.body_fat_pct,
            sex=subject.sex,
            age_years=subject.age_years,
            waist_cm=subject.waist_cm,
            volume_m3=float(subject.weight_kg) / BODY_DENSITY_KG_M3,
            circumferences_cm=circumferences,
        )
