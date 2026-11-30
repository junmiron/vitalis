"""Deterministic body-shape estimate for the non-medical Digital Twin visualisation.

Regional splits are a fixed visualisation heuristic. Output is an illustrative
shape, not a measurement, diagnosis or health classification.

Measurement anchor
------------------
Each ``TwinPoint`` is anchored to the readings taken on its own day. The recorded
weight and body-fat percentage anchor the composition the solver uses: when a
direct fat-mass reading is missing it is resolved from that anchor (see
``anchor_fat_mass``), and ``TwinPoint.inputs`` reports the raw measured values
verbatim. The solver never fabricates a missing circumference and never infers
presentation from health data.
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
    "muscle_arm_l",
    "muscle_arm_r",
    "muscle_thigh_l",
    "muscle_thigh_r",
)
# 14 morph names: 7 fat + 5 muscle + waist_taper + hip_taper
ALL_MORPH_NAMES = (*FAT_MORPHS, *MUSCLE_MORPHS, "waist_taper", "hip_taper")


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
class ShapeCoefficients:
    """Per-sex multipliers from synthetic Anny sweeps (see regression JSON)."""

    fat_base: dict[str, float]
    muscle_base: dict[str, float]
    fat_age: dict[str, float]
    muscle_age: dict[str, float]
    fat_hip: dict[str, float]
    muscle_hip: dict[str, float]
    fat_muscle: dict[str, float]
    muscle_muscle: dict[str, float]
    fat_tone: dict[str, float]
    muscle_tone: dict[str, float]
    hip_reference_cm: float
    hip_cm_per_unit: float
    chest_reference: float
    chest_cm_per_unit: float


@dataclass(frozen=True)
class TwinShapeRegression:
    schema_version: int
    fixture: bool
    provenance: str
    by_sex: dict[str, ShapeCoefficients]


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
    chest_cm: float | None = None
    sex: str | None = None
    age_years: float | None = None
    hip_cm: float | None = None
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


def load_twin_shape_regression(path: Path) -> TwinShapeRegression:
    """Load the offline shape regression table; never contains personal records."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    by_sex: dict[str, ShapeCoefficients] = {}
    for sex, entry in raw.get("by_sex", {}).items():
        groups: dict[str, dict[str, float]] = {}
        for name in (
            "fat_base",
            "muscle_base",
            "fat_age",
            "muscle_age",
            "fat_hip",
            "muscle_hip",
            "fat_muscle",
            "muscle_muscle",
            "fat_tone",
            "muscle_tone",
        ):
            expected = set(FAT_MORPHS if name.startswith("fat") else MUSCLE_MORPHS)
            values = entry.get(name, {})
            if set(values) != expected:
                raise ValueError(f"incomplete {sex}.{name} coefficients")
            numbers = [float(value) for value in values.values()]
            if not all(math.isfinite(value) for value in numbers):
                raise ValueError(f"non-finite {sex}.{name} coefficients")
            groups[name] = values
        # hip_reference_cm and hip_cm_per_unit are emitted by the tracked builder
        # from the hip-scale-horiz-incr sweep at the existing 0.52-height band.
        hip_ref_str = entry.get("hip_reference_cm")
        hip_per_unit_str = entry.get("hip_cm_per_unit")
        if hip_ref_str is None:
            raise ValueError("invalid masculine.hip_reference_cm fields")
        if hip_per_unit_str is None:
            raise ValueError("invalid masculine.hip_cm_per_unit fields")
        hip_ref = float(hip_ref_str)
        hip_per_unit = float(hip_per_unit_str)
        if not math.isfinite(hip_ref) or not math.isfinite(hip_per_unit):
            raise ValueError("invalid masculine.hip fields")
        # chest_reference / chest_cm_per_unit drive the bounded chest signal that
        # influences fat_trunk; defaults preserve the prior waist-scaled reference.
        chest_ref = float(entry.get("chest_reference", 0.0))
        chest_per_unit = float(entry.get("chest_cm_per_unit", 15.0))
        if not math.isfinite(chest_ref) or not math.isfinite(chest_per_unit):
            raise ValueError("invalid masculine.chest fields")
        by_sex[str(sex)] = ShapeCoefficients(
            hip_reference_cm=hip_ref,
            hip_cm_per_unit=hip_per_unit,
            chest_reference=chest_ref,
            chest_cm_per_unit=chest_per_unit,
            **groups,  # type: ignore[arg-type]
        )
    if not by_sex:
        raise ValueError("empty shape regression table")
    return TwinShapeRegression(
        schema_version=int(raw.get("schema_version", 1)),
        fixture=bool(raw.get("fixture", False)),
        provenance=str(raw.get("provenance", "")),
        by_sex=by_sex,
    )


def _normalise(fractions: dict[str, float]) -> dict[str, float]:
    total = sum(fractions.values())
    if total <= 0 or not math.isfinite(total):
        raise ValueError("invalid shape fractions")
    return {name: value / total for name, value in fractions.items()}


# Visualisation-only gain for tape-measure signals. The Anny coefficients stay
# raw; this scale makes one entered circumference produce a perceptible change.
TAPE_SIGNAL_GAIN = 4.0
TAPE_GAIN = TAPE_SIGNAL_GAIN
# Hips are partly hidden by fitted garments, so the visible torso regions carry
# more of the entered hip signal.
HIP_TORSO_GAIN = 6.0
TAPE_FACTOR_CEILING = 8.0

# Age coefficients were fitted on a +/-10 year band around the anchor age.
# Passing the raw linear offset to a 70-year-old would multiply the coefficient
# 4x, so the offset is squashed with tanh: near-linear inside the fitted band,
# flattening beyond it. Age stays a bounded redistribution of the recorded mass
# delta, never an independent mass source.
AGE_ANCHOR_YEARS = 30.0
AGE_BAND_YEARS = 10.0
AGE_DELTA_CEILING = 1.5


def age_offset(age_years: float | None) -> float:
    """Bounded, smooth age offset in fitted-band units (0 at the anchor age)."""
    if age_years is None:
        return 0.0
    raw = (age_years - AGE_ANCHOR_YEARS) / AGE_BAND_YEARS
    return AGE_DELTA_CEILING * math.tanh(raw / AGE_DELTA_CEILING)


def anchor_fat_mass(
    *,
    weight_kg: float,
    body_fat_pct: float | None,
    lean_mass_kg: float | None,
    fallback_kg: float,
) -> float:
    """Fat mass consistent with the measured weight/body-fat anchor.

    The measured weight and body-fat percentage anchor the composition used for
    shape solving; when a direct fat-mass reading is absent this resolves it in
    a fixed precedence: body-fat percentage of weight, then weight minus lean
    mass, then the calibration fallback. The result is bounded to (0, weight) so
    a mis-typed input can never invert the tissue split.
    """
    if weight_kg <= 0:
        raise ValueError("weight must be positive to anchor fat mass")
    if body_fat_pct is not None:
        fat_mass = body_fat_pct / 100.0 * weight_kg
    elif lean_mass_kg is not None:
        fat_mass = weight_kg - lean_mass_kg
    else:
        fat_mass = fallback_kg
    return max(0.0, min(weight_kg, fat_mass))


def tape_signals(
    subject: TwinInput,
    coefficients: ShapeCoefficients,
    *,
    scale: float,
    waist_reference_cm: float,
    chest_reference_factor: float,
) -> tuple[float, float, float]:
    """Arm C: bounded dimensionless hip, chest and waist signals from entered circumferences.

    Returns (hip_signal, chest_signal, waist_signal) all in [-1, 1].
    """
    hip_signal = 0.0
    if subject.hip_cm and subject.waist_cm and subject.waist_cm > 0:
        hip_signal = min(
            1.0,
            max(-1.0, (subject.hip_cm / scale - coefficients.hip_reference_cm) / 20.0),
        )
    chest_signal = 0.0
    waist_signal = 0.0
    if subject.chest_cm and subject.waist_cm and subject.waist_cm > 0:
        chest_base = (
            coefficients.chest_reference if coefficients.chest_reference > 0 else waist_reference_cm
        )
        chest_ref = chest_base * chest_reference_factor
        chest_per_unit = coefficients.chest_cm_per_unit or 15.0
        chest_signal = min(
            1.0,
            max(-1.0, (subject.chest_cm / scale - chest_ref) / chest_per_unit),
        )
    if subject.waist_cm and subject.waist_cm > 0:
        waist_signal = min(
            1.0,
            max(-1.0, (subject.waist_cm / scale - waist_reference_cm) / 15.0),
        )
    return hip_signal, chest_signal, waist_signal


def adjusted_fractions(
    subject: TwinInput,
    calibration: TwinCalibration,
    regression: TwinShapeRegression | None,
    *,
    chest_reference_factor: float = 1.12,
) -> tuple[dict[str, float], dict[str, float]]:
    """Apply Anny-derived sex/age/hip/tone coefficients as a mass-conserving partition.

    The chest_reference_factor defaults to 1.12 (masculine); callers passing
    feminine presentation should supply 1.10 explicitly.
    """
    if regression is None or subject.sex not in regression.by_sex:
        return dict(calibration.fat_fractions), dict(calibration.muscle_fractions)
    coefficients = regression.by_sex[subject.sex]
    scale = subject.height_cm / calibration.reference.height_cm
    waist_reference_cm = calibration.reference.waist_cm
    hip_signal, chest_signal, waist_signal = tape_signals(
        subject,
        coefficients,
        scale=scale,
        waist_reference_cm=waist_reference_cm,
        chest_reference_factor=chest_reference_factor,
    )
    age_delta = age_offset(subject.age_years)
    muscle_signal = 0.0
    if subject.weight_kg > 0:
        muscle_signal = min(1.0, max(-1.0, (subject.muscle_kg / subject.weight_kg - 0.42) / 0.08))
    leanness_signal = 0.0
    if subject.body_fat_pct is not None:
        leanness_signal = min(1.0, max(-1.0, (18.0 - subject.body_fat_pct) / 10.0))
    tone_signal = min(1.0, max(-1.0, 0.6 * muscle_signal + 0.4 * leanness_signal))

    def hip_factor(name: str, coefficient: float) -> float:
        gain = HIP_TORSO_GAIN if name in ("fat_abdomen", "fat_trunk") else 1.0
        return max(
            0.2,
            min(TAPE_FACTOR_CEILING, 1.0 + TAPE_SIGNAL_GAIN * gain * coefficient * hip_signal),
        )

    def chest_factor(name: str) -> float:
        if name != "fat_trunk":
            return 1.0
        return max(
            0.2,
            min(TAPE_FACTOR_CEILING, 1.0 + TAPE_SIGNAL_GAIN * chest_signal),
        )

    fat = {
        name: value
        * max(0.2, min(3.0, 1.0 + coefficients.fat_age[name] * age_delta))
        * hip_factor(name, coefficients.fat_hip[name])
        * max(0.2, min(3.0, 1.0 + coefficients.fat_muscle[name] * muscle_signal))
        * max(0.2, min(3.0, 1.0 + coefficients.fat_tone[name] * tone_signal))
        * max(0.2, min(TAPE_FACTOR_CEILING, 1.0 + TAPE_SIGNAL_GAIN * coefficients.fat_base[name]))
        * chest_factor(name)
        for name, value in calibration.fat_fractions.items()
    }
    muscle = {
        name: value
        * max(0.2, min(3.0, 1.0 + coefficients.muscle_age[name] * age_delta))
        * max(0.2, min(3.0, 1.0 + TAPE_SIGNAL_GAIN * coefficients.muscle_hip[name] * hip_signal))
        * max(0.2, min(3.0, 1.0 + coefficients.muscle_muscle[name] * muscle_signal))
        * max(0.2, min(3.0, 1.0 + coefficients.muscle_tone[name] * tone_signal))
        * max(0.2, min(3.0, coefficients.muscle_base[name]))
        for name, value in calibration.muscle_fractions.items()
    }
    return _normalise(fat), _normalise(muscle)


def _clamp(value: float) -> float:
    return max(-1.0, min(1.0, value))


def solve_morphs(
    subject: TwinInput,
    calibration: TwinCalibration,
    regression: TwinShapeRegression | None = None,
    *,
    presentation: str = "masculine",
) -> TwinMorphs:
    """Solve 14 influences from one consistent per-day input vector.

    Arm C solver: direct waist signal, hip signal drives thigh/abdomen/trunk,
    chest signal drives trunk (fat_trunk), waist_taper and hip_taper are direct
    clamps of requested vs predicted dimensions.
    """
    reference = calibration.reference
    scale = subject.height_cm / reference.height_cm
    normalised_volume = scale**3
    fat_delta = subject.fat_mass_kg / normalised_volume - reference.fat_mass_kg
    muscle_delta = subject.muscle_kg / normalised_volume - reference.muscle_kg
    chest_ref = 1.12 if presentation == "masculine" else 1.10
    fat_fractions, muscle_fractions = adjusted_fractions(
        subject, calibration, regression, chest_reference_factor=chest_ref
    )
    coefficients = regression.by_sex.get(subject.sex) if regression else None
    hip_signal, chest_signal, waist_signal = (
        tape_signals(
            subject,
            coefficients,
            scale=scale,
            waist_reference_cm=reference.waist_cm,
            chest_reference_factor=chest_ref,
        )
        if coefficients is not None
        else (0.0, 0.0, 0.0)
    )

    morphs: dict[str, float] = {}
    for name, fraction in fat_fractions.items():
        raw = fat_delta * fraction / calibration.shape_keys[name].kg_per_unit
        if name in ("fat_thigh_l", "fat_thigh_r"):
            raw += 0.5 * TAPE_GAIN * hip_signal
        morphs[name] = _clamp(raw)
    for name, fraction in muscle_fractions.items():
        raw = muscle_delta * fraction / calibration.shape_keys[name].kg_per_unit
        if name in ("muscle_thigh_l", "muscle_thigh_r"):
            raw += 0.3 * TAPE_GAIN * hip_signal
        morphs[name] = _clamp(raw)

    # hip_taper: direct clamp of entered hip against reference
    if subject.hip_cm is not None and subject.hip_cm > 0 and coefficients is not None:
        hip_taper_raw = (
            subject.hip_cm / scale - coefficients.hip_reference_cm
        ) / coefficients.hip_cm_per_unit
        morphs["hip_taper"] = _clamp(hip_taper_raw)
    else:
        morphs["hip_taper"] = 0.0

    # waist_taper: direct clamp of entered waist against predicted waist
    predicted_waist = reference.waist_cm + sum(
        calibration.shape_keys[name].waist_cm_per_unit * morphs[name] for name in fat_fractions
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


def build_point(
    subject: TwinInput,
    calibration: TwinCalibration,
    regression: TwinShapeRegression | None = None,
    *,
    presentation: str = "masculine",
) -> TwinPoint:
    result = solve_morphs(subject, calibration, regression, presentation=presentation)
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
            "chest_cm": subject.chest_cm,
            "sex": subject.sex,
            "age_years": subject.age_years,
            "hip_cm": subject.hip_cm,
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
