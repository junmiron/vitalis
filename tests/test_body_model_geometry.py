"""Geometry acceptance tests for the Digital Twin Arm C solver.

These lock the user-visible shape invariants: the hip slider drives hips and
thighs without moving the waist taper, the waist slider drives only the waist
taper, age is a bounded redistribution of the recorded mass delta, and every
morph stays inside its unit range. Synthetic data only; no clinical claims.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from vitalis.analytics.body_model import (
    AGE_DELTA_CEILING,
    ALL_MORPH_NAMES,
    TwinInput,
    age_offset,
    anchor_fat_mass,
    load_twin_calibration,
    load_twin_shape_regression,
    solve_morphs,
    tape_signals,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
CALIBRATION = load_twin_calibration(REPO_ROOT / "data" / "twin-calibration.json")
REGRESSION = load_twin_shape_regression(REPO_ROOT / "data" / "twin-shape-regression.json")
REFERENCE = CALIBRATION.reference


def _subject(**overrides: object) -> TwinInput:
    values: dict[str, object] = {
        "day": date(2026, 8, 10),
        "height_cm": REFERENCE.height_cm,
        "weight_kg": REFERENCE.weight_kg,
        "fat_mass_kg": REFERENCE.fat_mass_kg,
        "muscle_kg": REFERENCE.muscle_kg,
        "body_fat_pct": 18.0,
        "waist_cm": REFERENCE.waist_cm,
        "chest_cm": None,
        "sex": "masculine",
        "age_years": 30.0,
    }
    values.update(overrides)
    return TwinInput(**values)  # type: ignore[arg-type]


def test_every_morph_stays_in_unit_range() -> None:
    for overrides in (
        {},
        {"fat_mass_kg": 120.0, "muscle_kg": 90.0},
        {"fat_mass_kg": 0.5, "muscle_kg": 1.0},
        {"hip_cm": 220.0, "waist_cm": 220.0, "chest_cm": 220.0},
    ):
        result = solve_morphs(_subject(**overrides), CALIBRATION, REGRESSION)
        assert set(result.morphs) == set(ALL_MORPH_NAMES)
        assert all(-1.0 <= value <= 1.0 for value in result.morphs.values())


def test_clamping_is_flagged_as_approximate() -> None:
    assert not solve_morphs(_subject(), CALIBRATION, REGRESSION).model_approximate
    extreme = solve_morphs(_subject(fat_mass_kg=120.0), CALIBRATION, REGRESSION)
    assert extreme.model_approximate


def test_hip_slider_drives_hips_without_moving_the_waist_taper() -> None:
    """The original failure: moving the hip slider must not move the waist taper."""
    narrow = solve_morphs(_subject(hip_cm=84.0), CALIBRATION, REGRESSION)
    broad = solve_morphs(_subject(hip_cm=112.0), CALIBRATION, REGRESSION)
    assert broad.morphs["hip_taper"] > narrow.morphs["hip_taper"]
    assert abs(broad.morphs["waist_taper"] - narrow.morphs["waist_taper"]) < 1e-9
    assert abs(narrow.morphs["waist_taper"]) < 1e-9


def test_hip_taper_is_monotonic_in_entered_hip() -> None:
    values = [
        solve_morphs(_subject(hip_cm=hip), CALIBRATION, REGRESSION).morphs["hip_taper"]
        for hip in (82.0, 88.0, 94.0, 100.0)
    ]
    assert values == sorted(values)
    assert values[0] < values[-1]


def test_waist_slider_drives_only_the_waist_taper() -> None:
    narrow = solve_morphs(_subject(waist_cm=REFERENCE.waist_cm - 6.0), CALIBRATION, REGRESSION)
    broad = solve_morphs(_subject(waist_cm=REFERENCE.waist_cm + 6.0), CALIBRATION, REGRESSION)
    assert broad.morphs["waist_taper"] < narrow.morphs["waist_taper"]
    for name in ALL_MORPH_NAMES:
        if name == "waist_taper":
            continue
        assert broad.morphs[name] == narrow.morphs[name], name


def test_chest_signal_is_bounded() -> None:
    coefficients = REGRESSION.by_sex["masculine"]
    assert coefficients.chest_reference > 0
    for chest_cm in (60.0, 120.0, 240.0):
        subject = _subject(chest_cm=chest_cm, waist_cm=REFERENCE.waist_cm)
        _, chest_signal = tape_signals(
            subject,
            coefficients,
            scale=1.0,
            waist_reference_cm=REFERENCE.waist_cm,
        )
        assert -1.0 <= chest_signal <= 1.0
    # chest reference is `coefficients.chest_reference`; no per-presentation factor.
    subject = _subject(chest_cm=120.0, waist_cm=REFERENCE.waist_cm)
    _, at_ref = tape_signals(
        subject, coefficients, scale=1.0, waist_reference_cm=REFERENCE.waist_cm
    )
    _, higher = tape_signals(
        _subject(chest_cm=120.0, waist_cm=REFERENCE.waist_cm + 5.0),
        coefficients,
        scale=1.0,
        waist_reference_cm=REFERENCE.waist_cm,
    )
    assert higher == at_ref  # waist no longer shifts chest reference


def test_chest_cm_drives_fat_trunk() -> None:
    # non-reference body fat so fat_trunk is non-zero for the chest factor to scale
    common = {"fat_mass_kg": REFERENCE.fat_mass_kg + 3.0, "body_fat_pct": None}
    base = solve_morphs(_subject(chest_cm=None, **common), CALIBRATION, REGRESSION).morphs
    wide_chest = solve_morphs(
        _subject(chest_cm=REFERENCE.waist_cm + 12.0, **common), CALIBRATION, REGRESSION
    ).morphs
    assert base["fat_trunk"] != wide_chest["fat_trunk"]
    assert base["hip_taper"] == wide_chest["hip_taper"]
    coefficients = REGRESSION.by_sex["masculine"]
    assert coefficients.chest_cm_per_unit > 0
    assert coefficients.chest_reference > 0


def test_fat_trunk_chest_signal_regression() -> None:
    """Numeric regression guard for the chest signal driving fat_trunk.

    Locks the Arm C behaviour: at chest == chest_reference the chest factor is
    1.0; widening the chest by 12 cm (chest_cm_per_unit == 15.0, tape gain 4.0)
    raises fat_trunk. With no hip entered, hip_taper stays idle.
    """
    coefficients = REGRESSION.by_sex["masculine"]
    chest_ref = coefficients.chest_reference
    common = {
        "fat_mass_kg": REFERENCE.fat_mass_kg + 3.0,
        "body_fat_pct": None,
        "waist_cm": REFERENCE.waist_cm,
        "hip_cm": None,
    }
    at_ref = solve_morphs(_subject(chest_cm=chest_ref, **common), CALIBRATION, REGRESSION)
    wide = solve_morphs(_subject(chest_cm=chest_ref + 12.0, **common), CALIBRATION, REGRESSION)
    assert at_ref.morphs["fat_trunk"] == pytest.approx(0.1576, abs=1e-4)
    assert wide.morphs["fat_trunk"] == pytest.approx(0.3226, abs=1e-4)
    assert wide.morphs["fat_trunk"] > at_ref.morphs["fat_trunk"]
    assert at_ref.morphs["hip_taper"] == 0.0
    assert wide.morphs["hip_taper"] == 0.0


def test_hip_and_chest_signals_do_not_require_waist() -> None:
    coefficients = REGRESSION.by_sex["masculine"]
    no_waist = _subject(waist_cm=None, hip_cm=110.0, chest_cm=110.0)
    without_waist = tape_signals(
        no_waist,
        coefficients,
        scale=1.0,
        waist_reference_cm=REFERENCE.waist_cm,
    )
    assert without_waist[0] != 0.0  # hip_signal
    assert without_waist[1] != 0.0  # chest_signal
    assert len(without_waist) == 2  # no waist_signal; waist applies via waist_taper


def test_age_offset_is_bounded_monotonic_and_anchored() -> None:
    assert age_offset(None) == 0.0
    assert age_offset(30.0) == 0.0
    offsets = [age_offset(age) for age in range(10, 121, 5)]
    assert offsets == sorted(offsets)
    assert all(abs(value) <= AGE_DELTA_CEILING + 1e-9 for value in offsets)
    # Dampening must beat the raw linear extrapolation at the extremes.
    assert abs(age_offset(70.0)) < (70.0 - 30.0) / 10.0
    assert abs(age_offset(10.0)) < (30.0 - 10.0) / 10.0


def test_age_does_not_move_taper_morphs() -> None:
    mass = {"fat_mass_kg": REFERENCE.fat_mass_kg + 4.0, "muscle_kg": REFERENCE.muscle_kg + 2.0}
    young = solve_morphs(_subject(age_years=20.0, **mass), CALIBRATION, REGRESSION)
    old = solve_morphs(_subject(age_years=80.0, **mass), CALIBRATION, REGRESSION)
    assert young.morphs["waist_taper"] == old.morphs["waist_taper"]
    assert young.morphs["hip_taper"] == old.morphs["hip_taper"]


def test_anchor_fat_mass_precedence_and_bounds() -> None:
    assert anchor_fat_mass(
        weight_kg=80.0, body_fat_pct=25.0, lean_mass_kg=50.0, fallback_kg=10.0
    ) == pytest.approx(20.0)
    assert anchor_fat_mass(
        weight_kg=80.0, body_fat_pct=None, lean_mass_kg=60.0, fallback_kg=10.0
    ) == pytest.approx(20.0)
    assert anchor_fat_mass(
        weight_kg=80.0, body_fat_pct=None, lean_mass_kg=None, fallback_kg=10.0
    ) == pytest.approx(10.0)
    # Mis-typed inputs are clamped, never allowed to invert the tissue split.
    assert anchor_fat_mass(
        weight_kg=80.0, body_fat_pct=140.0, lean_mass_kg=None, fallback_kg=10.0
    ) == pytest.approx(80.0)
    assert anchor_fat_mass(
        weight_kg=80.0, body_fat_pct=None, lean_mass_kg=95.0, fallback_kg=10.0
    ) == pytest.approx(0.0)


def test_anchor_fat_mass_rejects_nonpositive_weight() -> None:
    with pytest.raises(ValueError):
        anchor_fat_mass(weight_kg=0.0, body_fat_pct=20.0, lean_mass_kg=None, fallback_kg=10.0)


def test_anchor_inputs_are_reported_verbatim() -> None:
    """The solver anchors to measured values; TwinPoint.inputs keeps them byte-for-byte."""
    from vitalis.analytics.body_model import build_point

    subject = _subject(hip_cm=101.0, waist_cm=88.0, chest_cm=97.0, age_years=52.0)
    point = build_point(subject, CALIBRATION, REGRESSION)
    assert point.inputs["hip_cm"] == 101.0
    assert point.inputs["waist_cm"] == 88.0
    assert point.inputs["chest_cm"] == 97.0
    assert point.inputs["age_years"] == 52.0
