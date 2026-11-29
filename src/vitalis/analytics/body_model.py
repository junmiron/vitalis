"""Deterministic body-shape estimate for the non-medical Digital Twin visualisation.

Regional splits are a fixed visualisation heuristic. Output is an illustrative
shape, not a measurement, diagnosis or health classification.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

FAT_MORPHS = (
    "fat_global",
    "fat_abdomen",
    "fat_trunk",
    "fat_arm_l",
    "fat_arm_r",
    "fat_thigh_l",
    "fat_thigh_r",
)
MUSCLE_MORPHS = (
    "muscle_global",
    "muscle_chest",
    "muscle_arm_l",
    "muscle_arm_r",
    "muscle_thigh_l",
    "muscle_thigh_r",
)
ALL_MORPH_NAMES = (*FAT_MORPHS, *MUSCLE_MORPHS, "waist_taper")


@dataclass(frozen=True)
class ShapeKey:
    name: str
    region: str
    tissue: str
    kg_per_unit: float
    waist_cm_per_unit: float


@dataclass(frozen=True)
class TwinReference:
    height_cm: float
    weight_kg: float
    fat_mass_kg: float
    lean_mass_kg: float
    muscle_kg: float
    waist_cm: float


@dataclass(frozen=True)
class TwinCalibration:
    schema_version: int
    fixture: bool
    reference: TwinReference
    shape_keys: dict[str, ShapeKey]
    fat_fractions: dict[str, float]
    muscle_fractions: dict[str, float]
    waist_per_unit: float
    waist_ring_height_fraction: float


@dataclass(frozen=True)
class TwinInput:
    day: date
    height_cm: float
    weight_kg: float
    fat_mass_kg: float
    muscle_kg: float
    bmi: float | None = None
    body_fat_pct: float | None = None
    visceral_fat: float | None = None
    waist_cm: float | None = None
    source_system: str = ""
    mixed_source: bool = False
    estimated: tuple[str, ...] = ()


@dataclass(frozen=True)
class TwinMorphs:
    morphs: dict[str, float]
    model_approximate: bool


@dataclass(frozen=True)
class TwinPoint:
    day: date
    inputs: dict[str, Any]
    morphs: dict[str, float]
    estimated: list[str]
    mixed_source: bool
    model_approximate: bool


def load_twin_calibration(path: Path) -> TwinCalibration:
    """Read and validate the committed calibration file."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    entries = raw.get("shape_keys", [])
    shape_keys = {
        str(entry["name"]): ShapeKey(
            name=str(entry["name"]),
            region=str(entry["region"]),
            tissue=str(entry["tissue"]),
            kg_per_unit=float(entry["kg_per_unit"]),
            waist_cm_per_unit=float(entry["waist_cm_per_unit"]),
        )
        for entry in entries
    }
    missing = set(ALL_MORPH_NAMES) - set(shape_keys)
    if missing:
        raise ValueError(f"incomplete shape keys table: {sorted(missing)}")
    reference_raw = raw.get("reference", {})
    reference = TwinReference(
        height_cm=float(reference_raw["height_cm"]),
        weight_kg=float(reference_raw["weight_kg"]),
        fat_mass_kg=float(reference_raw["fat_mass_kg"]),
        lean_mass_kg=float(reference_raw["lean_mass_kg"]),
        muscle_kg=float(reference_raw["muscle_kg"]),
        waist_cm=float(reference_raw["waist_cm"]),
    )
    fat_fractions = {name: float(value) for name, value in raw.get("fat_fractions", {}).items()}
    muscle_fractions = {
        name: float(value) for name, value in raw.get("muscle_fractions", {}).items()
    }
    if set(fat_fractions) != set(FAT_MORPHS) or set(muscle_fractions) != set(MUSCLE_MORPHS):
        raise ValueError("incomplete region fractions table")
    if abs(sum(fat_fractions.values()) - 1.0) > 1e-9:
        raise ValueError("fat region fractions must sum to 1")
    if abs(sum(muscle_fractions.values()) - 1.0) > 1e-9:
        raise ValueError("muscle region fractions must sum to 1")
    waist_per_unit = float(raw["waist_per_unit"])
    ring_fraction = float(raw.get("waist_ring_height_fraction", 0.63))
    numbers = [
        reference.height_cm,
        reference.weight_kg,
        reference.fat_mass_kg,
        reference.lean_mass_kg,
        reference.muscle_kg,
        reference.waist_cm,
        waist_per_unit,
        ring_fraction,
        *fat_fractions.values(),
        *muscle_fractions.values(),
        *(
            value
            for key in shape_keys.values()
            for value in (key.kg_per_unit, key.waist_cm_per_unit)
        ),
    ]
    if not all(math.isfinite(value) for value in numbers):
        raise ValueError("calibration contains a non-finite value")
    if (
        min(
            reference.height_cm,
            reference.weight_kg,
            reference.fat_mass_kg,
            reference.lean_mass_kg,
            reference.muscle_kg,
            reference.waist_cm,
        )
        <= 0
    ):
        raise ValueError("invalid calibration reference")
    if not 0 < ring_fraction < 1:
        raise ValueError("invalid waist ring fraction")
    for key in shape_keys.values():
        if key.tissue in {"fat", "muscle"} and key.kg_per_unit <= 0:
            raise ValueError(f"non-positive kg_per_unit for {key.name}")
    taper = shape_keys["waist_taper"]
    if taper.kg_per_unit != 0 or waist_per_unit * taper.waist_cm_per_unit <= 0:
        raise ValueError("invalid waist taper calibration")
    return TwinCalibration(
        schema_version=int(raw.get("schema_version", 1)),
        fixture=bool(raw.get("fixture", False)),
        reference=reference,
        shape_keys=shape_keys,
        fat_fractions=fat_fractions,
        muscle_fractions=muscle_fractions,
        waist_per_unit=waist_per_unit,
        waist_ring_height_fraction=ring_fraction,
    )


def _clamp(value: float) -> float:
    return max(-1.0, min(1.0, value))


def solve_morphs(subject: TwinInput, calibration: TwinCalibration) -> TwinMorphs:
    """Solve 14 influences from one consistent per-day input vector."""
    reference = calibration.reference
    scale = subject.height_cm / reference.height_cm
    normalised_volume = scale**3
    fat_delta = subject.fat_mass_kg / normalised_volume - reference.fat_mass_kg
    muscle_delta = subject.muscle_kg / normalised_volume - reference.muscle_kg

    morphs: dict[str, float] = {}
    for name, fraction in calibration.fat_fractions.items():
        morphs[name] = _clamp(fat_delta * fraction / calibration.shape_keys[name].kg_per_unit)
    for name, fraction in calibration.muscle_fractions.items():
        morphs[name] = _clamp(muscle_delta * fraction / calibration.shape_keys[name].kg_per_unit)

    predicted_waist = reference.waist_cm + sum(
        calibration.shape_keys[name].waist_cm_per_unit * morphs[name]
        for name in calibration.fat_fractions
    )
    if subject.waist_cm is None:
        morphs["waist_taper"] = 0.0
    else:
        residual = subject.waist_cm / scale - predicted_waist
        morphs["waist_taper"] = _clamp(residual / calibration.waist_per_unit)

    return TwinMorphs(
        morphs={name: morphs[name] for name in ALL_MORPH_NAMES},
        model_approximate=any(abs(value) >= 1.0 for value in morphs.values()),
    )


def build_point(subject: TwinInput, calibration: TwinCalibration) -> TwinPoint:
    result = solve_morphs(subject, calibration)
    return TwinPoint(
        day=subject.day,
        inputs={
            "height_cm": subject.height_cm,
            "weight_kg": subject.weight_kg,
            "body_fat_pct": subject.body_fat_pct,
            "fat_mass_kg": subject.fat_mass_kg,
            "muscle_kg": subject.muscle_kg,
            "bmi": subject.bmi,
            "visceral_fat": subject.visceral_fat,
            "waist_cm": subject.waist_cm,
            "source_system": subject.source_system,
            "mixed_source": subject.mixed_source,
        },
        morphs=result.morphs,
        estimated=list(subject.estimated),
        mixed_source=subject.mixed_source,
        model_approximate=result.model_approximate,
    )


def downsample_points(points: list[TwinPoint], max_points: int) -> list[TwinPoint]:
    """Keep first, last and recorded extremes, then fill evenly; never exceed the cap."""
    if max_points < 2:
        raise ValueError("max_points must be at least 2")
    count = len(points)
    if count <= max_points:
        return list(points)
    keep = {0, count - 1}
    for key in ("weight_kg", "body_fat_pct"):
        pairs = [
            (index, value)
            for index, point in enumerate(points)
            if isinstance((value := point.inputs.get(key)), (int, float))
        ]
        if pairs:
            if len(keep) < max_points:
                keep.add(min(pairs, key=lambda pair: pair[1])[0])
            if len(keep) < max_points:
                keep.add(max(pairs, key=lambda pair: pair[1])[0])
    if len(keep) < max_points:
        for index in range(max_points):
            if len(keep) >= max_points:
                break
            keep.add(round(index * (count - 1) / (max_points - 1)))
    return [points[index] for index in sorted(keep)]
