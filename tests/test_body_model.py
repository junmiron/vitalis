"""Digital Twin morph solve: deterministic, mass-conserving, non-medical visualisation."""

from __future__ import annotations

import json
from dataclasses import FrozenInstanceError
from datetime import date
from pathlib import Path

import pytest

from vitalis.analytics.body_model import (
    ALL_MORPH_NAMES,
    TwinCalibration,
    TwinInput,
    build_point,
    downsample_points,
    load_twin_calibration,
    load_twin_shape_regression,
    solve_morphs,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "data" / "twin-calibration.json"
CALIBRATION = load_twin_calibration(FIXTURE)
REFERENCE = CALIBRATION.reference
REGRESSION = load_twin_shape_regression(REPO_ROOT / "data" / "twin-shape-regression.json")


def subject(**overrides: object) -> TwinInput:
    values: dict[str, object] = {
        "day": date(2026, 8, 10),
        "height_cm": REFERENCE.height_cm,
        "weight_kg": REFERENCE.weight_kg,
        "fat_mass_kg": REFERENCE.fat_mass_kg,
        "muscle_kg": REFERENCE.muscle_kg,
        "bmi": 22.9,
        "body_fat_pct": 18.0,
        "visceral_fat": 6.0,
        "waist_cm": None,
        "source_system": "renpho_csv",
        "mixed_source": False,
        "estimated": (),
    }
    values.update(overrides)
    return TwinInput(**values)  # type: ignore[arg-type]


def test_calibration_fixture_is_complete() -> None:
    calibration = load_twin_calibration(FIXTURE)
    assert set(calibration.shape_keys) == set(ALL_MORPH_NAMES)
    assert sum(calibration.fat_fractions.values()) == pytest.approx(1.0)
    assert sum(calibration.muscle_fractions.values()) == pytest.approx(1.0)
    assert all(
        key.kg_per_unit > 0
        for name, key in calibration.shape_keys.items()
        if name not in ("waist_taper", "hip_taper")
    )
    assert calibration.shape_keys["waist_taper"].kg_per_unit == 0.0
    assert calibration.shape_keys["waist_taper"].waist_cm_per_unit < 0
    assert calibration.waist_per_unit != 0


def test_fat_influences_conserve_recorded_fat_mass_at_reference_height() -> None:
    calibration = load_twin_calibration(FIXTURE)
    delta_kg = 0.4 * min(
        calibration.shape_keys[name].kg_per_unit / fraction
        for name, fraction in calibration.fat_fractions.items()
    )
    result = solve_morphs(subject(fat_mass_kg=REFERENCE.fat_mass_kg + delta_kg), calibration)
    added = sum(
        result.morphs[name] * calibration.shape_keys[name].kg_per_unit
        for name in calibration.fat_fractions
    )
    assert added == pytest.approx(delta_kg, abs=0.01)


def test_muscle_influences_conserve_recorded_muscle_mass() -> None:
    calibration = load_twin_calibration(FIXTURE)
    delta_kg = 0.4 * min(
        calibration.shape_keys[name].kg_per_unit / fraction
        for name, fraction in calibration.muscle_fractions.items()
    )
    result = solve_morphs(subject(muscle_kg=REFERENCE.muscle_kg + delta_kg), calibration)
    added = sum(
        result.morphs[name] * calibration.shape_keys[name].kg_per_unit
        for name in calibration.muscle_fractions
    )
    assert added == pytest.approx(delta_kg, abs=0.01)


def test_abdominal_influence_rises_with_body_fat_without_waist() -> None:
    calibration = load_twin_calibration(FIXTURE)
    low = solve_morphs(subject(fat_mass_kg=10.0), calibration)
    high = solve_morphs(subject(fat_mass_kg=18.0), calibration)
    assert high.morphs["fat_abdomen"] > low.morphs["fat_abdomen"]


def test_recorded_waist_moves_only_waist_taper() -> None:
    calibration = load_twin_calibration(FIXTURE)
    no_waist = solve_morphs(subject(), calibration)
    with_waist = solve_morphs(subject(waist_cm=70.0), calibration)
    assert with_waist.morphs["fat_abdomen"] == no_waist.morphs["fat_abdomen"]
    assert with_waist.morphs["waist_taper"] != no_waist.morphs["waist_taper"]


def test_absent_waist_is_not_fabricated() -> None:
    calibration = load_twin_calibration(FIXTURE)
    point = build_point(subject(), calibration)
    assert point.inputs["waist_cm"] is None
    assert point.morphs["waist_taper"] == 0.0
    assert "waist_cm" not in point.estimated


def test_height_normalisation_prevents_taller_body_reading_as_fatter() -> None:
    calibration = load_twin_calibration(FIXTURE)
    short = solve_morphs(subject(height_cm=150.0, fat_mass_kg=18.0), calibration)
    tall = solve_morphs(subject(height_cm=200.0, fat_mass_kg=18.0), calibration)
    assert short.morphs["fat_abdomen"] > tall.morphs["fat_abdomen"]


def test_clamped_model_is_flagged_as_approximate() -> None:
    calibration = load_twin_calibration(FIXTURE)
    assert not solve_morphs(subject(), calibration).model_approximate
    extreme = solve_morphs(subject(fat_mass_kg=120.0), calibration)
    assert extreme.model_approximate
    assert all(-1.0 <= value <= 1.0 for value in extreme.morphs.values())


def test_solve_is_deterministic() -> None:
    calibration = load_twin_calibration(FIXTURE)
    assert solve_morphs(subject(), calibration) == solve_morphs(subject(), calibration)


def test_regression_is_mass_conserving_and_sex_specific() -> None:
    calibration = load_twin_calibration(FIXTURE)
    different = {"fat_mass_kg": REFERENCE.fat_mass_kg + 2.0, "muscle_kg": REFERENCE.muscle_kg + 2.0}
    base = solve_morphs(subject(**different), calibration)
    masculine = solve_morphs(subject(sex="masculine", **different), calibration, REGRESSION)
    feminine = solve_morphs(subject(sex="feminine", **different), calibration, REGRESSION)
    assert sum(REGRESSION.by_sex["masculine"].fat_base.values()) > 0
    assert masculine.morphs != feminine.morphs
    assert set(masculine.morphs) == set(ALL_MORPH_NAMES)
    assert all(-1.0 <= value <= 1.0 for value in masculine.morphs.values())
    assert base.morphs != masculine.morphs


def test_regression_responds_to_age_and_hip() -> None:
    calibration = load_twin_calibration(FIXTURE)
    different = {"fat_mass_kg": REFERENCE.fat_mass_kg + 2.0, "muscle_kg": REFERENCE.muscle_kg + 2.0}
    young = solve_morphs(
        subject(sex="feminine", age_years=20, **different), calibration, REGRESSION
    )
    old = solve_morphs(subject(sex="feminine", age_years=70, **different), calibration, REGRESSION)
    assert young.morphs != old.morphs
    narrow = solve_morphs(
        subject(sex="feminine", waist_cm=80.0, hip_cm=84.0, **different), calibration, REGRESSION
    )
    wide = solve_morphs(
        subject(sex="feminine", waist_cm=80.0, hip_cm=112.0, **different), calibration, REGRESSION
    )
    assert narrow.morphs["fat_trunk"] != wide.morphs["fat_trunk"]


def test_regression_requires_hip_fields(tmp_path: Path) -> None:
    raw = json.loads((REPO_ROOT / "data" / "twin-shape-regression.json").read_text())
    for field in ("hip_reference_cm", "hip_cm_per_unit"):
        broken = json.loads(json.dumps(raw))
        del broken["by_sex"]["masculine"][field]
        path = tmp_path / f"missing-{field}.json"
        path.write_text(json.dumps(broken), encoding="utf-8")
        with pytest.raises(ValueError, match=f"invalid masculine.{field}.*fields"):
            load_twin_shape_regression(path)


def test_regression_responds_to_hip_without_breaking_invariants() -> None:
    calibration = load_twin_calibration(FIXTURE)
    different = {"fat_mass_kg": REFERENCE.fat_mass_kg + 2.0, "muscle_kg": REFERENCE.muscle_kg + 2.0}
    narrow = solve_morphs(
        subject(sex="masculine", waist_cm=85.0, hip_cm=84.0, **different),
        calibration,
        REGRESSION,
    )
    broad = solve_morphs(
        subject(sex="masculine", waist_cm=85.0, hip_cm=112.0, **different),
        calibration,
        REGRESSION,
    )
    assert narrow.morphs != broad.morphs
    assert set(narrow.morphs) == set(ALL_MORPH_NAMES)
    assert all(-1.0 <= value <= 1.0 for value in broad.morphs.values())


def test_tape_measures_produce_visible_morph_change() -> None:
    calibration = load_twin_calibration(FIXTURE)
    values = {
        "sex": "masculine",
        "height_cm": 173.0,
        "weight_kg": 83.0,
        "fat_mass_kg": 21.7,
        "muscle_kg": 57.3,
        "age_years": 46.0,
        "waist_cm": 78.0,
        "chest_cm": 94.0,
    }
    normal = solve_morphs(subject(hip_cm=104.0, **values), calibration, REGRESSION)
    extreme = solve_morphs(subject(hip_cm=220.0, **values), calibration, REGRESSION)
    largest = max(abs(normal.morphs[name] - extreme.morphs[name]) for name in ALL_MORPH_NAMES)
    assert largest > 0.15


def test_regression_responds_to_muscle_and_body_fat() -> None:
    calibration = load_twin_calibration(FIXTURE)
    low_tone = solve_morphs(
        subject(
            sex="masculine",
            fat_mass_kg=REFERENCE.fat_mass_kg + 2.0,
            muscle_kg=REFERENCE.muscle_kg - 2.0,
            body_fat_pct=26.0,
        ),
        calibration,
        REGRESSION,
    )
    high_tone = solve_morphs(
        subject(
            sex="masculine",
            fat_mass_kg=REFERENCE.fat_mass_kg + 2.0,
            muscle_kg=REFERENCE.muscle_kg + 4.0,
            body_fat_pct=10.0,
        ),
        calibration,
        REGRESSION,
    )
    assert high_tone.morphs["fat_abdomen"] < low_tone.morphs["fat_abdomen"]
    assert high_tone.morphs["muscle_global"] > low_tone.morphs["muscle_global"]
    assert high_tone.morphs != low_tone.morphs


def test_missing_regression_uses_base_calibration() -> None:
    calibration = load_twin_calibration(FIXTURE)
    assert solve_morphs(subject(), calibration) == solve_morphs(subject(), calibration, None)


def test_downsample_keeps_first_last_and_respects_cap() -> None:
    calibration = load_twin_calibration(FIXTURE)
    from datetime import timedelta

    points = [
        build_point(
            subject(day=date(2026, 1, 1) + timedelta(days=index)),
            calibration,
        )
        for index in range(100)
    ]
    reduced = downsample_points(points, 7)
    assert len(reduced) == 7
    assert reduced[0] == points[0]
    assert reduced[-1] == points[-1]


def test_calibration_rejects_incomplete_shape_table(tmp_path: Path) -> None:
    raw = FIXTURE.read_text(encoding="utf-8")
    broken = raw.replace('"name": "waist_taper"', '"name": "removed"')
    path = tmp_path / "calibration.json"
    path.write_text(broken, encoding="utf-8")
    with pytest.raises(ValueError, match="shape keys"):
        load_twin_calibration(path)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("waist_per_unit", 0.0),
        ("waist_per_unit", float("nan")),
        ("waist_per_unit", 1.4),
        ("waist_ring_height_fraction", 0.0),
        ("waist_ring_height_fraction", float("inf")),
    ],
)
def test_calibration_rejects_invalid_numeric_values(
    tmp_path: Path, field: str, value: float
) -> None:
    import json

    raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
    raw[field] = value
    path = tmp_path / "calibration.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError):
        load_twin_calibration(path)


def test_calibration_rejects_zero_tissue_kg_per_unit(tmp_path: Path) -> None:
    import json

    raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
    for key in raw["shape_keys"]:
        if key["tissue"] in {"fat", "muscle"}:
            key["kg_per_unit"] = 0.0
    path = tmp_path / "calibration.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValueError):
        load_twin_calibration(path)


def test_calibration_dataclass_is_frozen() -> None:
    calibration = load_twin_calibration(FIXTURE)
    assert isinstance(calibration, TwinCalibration)
    with pytest.raises(FrozenInstanceError):
        calibration.waist_per_unit = 2.0  # type: ignore[misc]


def test_studio_feminine_calibration_avoids_arm_morph_clamping() -> None:
    studio_fem = load_twin_calibration(REPO_ROOT / "data" / "twin-calibration-studio-feminine.json")
    typical = TwinInput(
        day=date(2026, 8, 1),
        height_cm=165.0,
        weight_kg=62.0,
        fat_mass_kg=62.0 * 0.22,
        muscle_kg=25.5,
        body_fat_pct=22.0,
        waist_cm=74.0,
        sex="feminine",
        age_years=35.0,
    )
    solved = solve_morphs(typical, studio_fem, REGRESSION, presentation="feminine")
    for name in ("muscle_arm_l", "muscle_arm_r", "fat_arm_l", "fat_arm_r"):
        assert abs(solved.morphs[name]) < 0.99, (name, solved.morphs[name])
