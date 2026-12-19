"""Unit tests for the Digital Twin v2 non-circular estimator and Kalman/RTS smoother."""

from __future__ import annotations

from datetime import date, timedelta

from vitalis.analytics.twin_estimator import (
    DailyRawMetrics,
    build_physical_targets,
    estimate_body_states,
    predicted_gas_volume_l,
    propagate_calibrated_circumferences,
    select_calibration_anchor_index,
    target_body_volume_l,
)


def test_decoupled_tiers_smart_scale_without_tape() -> None:
    """Smart-scale user with no tape measurements gets C2 · G0 (not Tier 0)."""
    day = DailyRawMetrics(
        day=date(2026, 6, 1),
        source_system="renpho_csv",
        weight_kg=82.0,
        height_cm=178.0,
        body_fat_pct=19.5,
        skeletal_muscle_kg=36.0,
        total_muscle_kg=56.0,
        water_kg=45.0,
        bone_kg=3.1,
        visceral_rating=8.0,
    )
    states = estimate_body_states([day], presentation="masculine", age_years=35.0)
    assert len(states) == 1
    st = states[0]
    assert st.composition_tier == "C2"
    assert st.geometry_tier == "G0"
    assert st.skeletal_muscle_kg.value == 36.0
    assert st.total_muscle_kg.value == 56.0
    assert abs(st.ffm_kg.value - (82.0 * (1.0 - 0.195))) < 1.0


def test_non_circular_imputation_and_age_exclusion() -> None:
    """Imputed fields never enter circumference targets; missing age stays prior-based."""
    day = DailyRawMetrics(
        day=date(2026, 6, 1),
        source_system="manual",
        weight_kg=80.0,
        height_cm=175.0,
        vo2max_est=52.0,
        weekly_activity_minutes=260.0,
    )
    st = estimate_body_states([day], presentation="masculine")[0]
    assert st.composition_tier == "C0"
    assert st.geometry_tier == "G0"
    assert st.age_years.quality == "imputed"
    assert st.athletic_index is not None and 0.0 < st.athletic_index <= 1.0
    assert "sport_prior_applied" in st.flags

    targets = build_physical_targets(st)
    assert targets.circumferences_cm == {}


def test_sanity_flags_implausible_ratios() -> None:
    day = DailyRawMetrics(
        day=date(2026, 6, 1),
        source_system="renpho_csv",
        weight_kg=70.0,
        height_cm=175.0,
        fat_mass_kg=25.0,
        ffm_kg=45.0,
        skeletal_muscle_kg=50.0,  # impossible > ffm
        water_kg=48.0,  # impossible > ffm
    )
    st = estimate_body_states([day], presentation="masculine")[0]
    assert "skeletal_muscle_gt_ffm" in st.flags
    assert "water_gt_ffm" in st.flags
    assert st.skeletal_muscle_kg.value < st.ffm_kg.value


def test_scaled_frc_gas_and_3c_volume() -> None:
    gas_short_f = predicted_gas_volume_l(155.0, "feminine")
    gas_tall_m = predicted_gas_volume_l(192.0, "masculine")
    assert gas_tall_m > gas_short_f
    v_2c, sd_2c = target_body_volume_l(16.0, 64.0, 178.0, "masculine")
    v_3c, sd_3c = target_body_volume_l(16.0, 64.0, 178.0, "masculine", water_kg=46.5, bone_kg=3.2)
    assert sd_3c < sd_2c
    assert 70.0 < v_2c < 85.0 and 70.0 < v_3c < 85.0


def test_kalman_hydration_and_rts_smoothing() -> None:
    """Transient water spike is absorbed into hydration state without spiking fat mass."""
    base = date(2026, 5, 1)
    days = []
    for i in range(10):
        spike = 2.4 if i == 5 else 0.0
        days.append(
            DailyRawMetrics(
                day=base + timedelta(days=i),
                source_system="renpho_csv",
                weight_kg=80.0 + spike,
                height_cm=178.0,
                fat_mass_kg=16.0,
                ffm_kg=64.0 + spike,
                water_kg=0.73 * 64.0 + spike,
            )
        )
    filtered = estimate_body_states(
        days, presentation="masculine", age_years=35.0, use_filtered=True
    )
    raw = estimate_body_states(days, presentation="masculine", age_years=35.0, use_filtered=False)
    # Filtered fat mass at spike day 5 stays tight around 16.0 kg
    assert abs(filtered[5].fat_mass_kg.value - 16.0) < 0.35
    # Filtered mass variance is smoother than raw spike
    raw_jump = abs(raw[5].mass_kg.value - raw[4].mass_kg.value)
    filt_jump = abs(filtered[5].mass_kg.value - filtered[4].mass_kg.value)
    assert filt_jump < raw_jump
    assert filtered[5].raw_mass_kg == 82.4


def test_total_muscle_mistaken_as_smm_and_implausible_waist_guards() -> None:
    """SMM > 0.78 * FFM scales down as total muscle; waist/height < 0.34 is flagged."""
    day = DailyRawMetrics(
        day=date(2026, 10, 12),
        source_system="renpho_csv",
        weight_kg=81.0,
        height_cm=173.0,
        body_fat_pct=24.4,
        skeletal_muscle_kg=57.3,
        circumferences_cm={"waist": 54.0},
    )
    st = estimate_body_states([day], presentation="masculine", age_years=35.0, use_filtered=False)[
        0
    ]
    ffm = st.ffm_kg.value
    assert "skeletal_muscle_looks_like_total" in st.flags
    assert "circumference_implausible" in st.flags
    assert 0.45 * ffm <= st.skeletal_muscle_kg.value <= 0.60 * ffm


def test_single_date_calibration_anchor_and_propagation() -> None:
    """Manual tape measurements anchor one reference date without overriding other dates."""
    days = [date(2026, 7, 25), date(2026, 9, 20), date(2026, 11, 21)]
    assert select_calibration_anchor_index(days, None) == 2
    assert select_calibration_anchor_index(days, date(2026, 9, 18)) == 1

    # Propagation helper keeps anchor exact and scales heavier/lighter days smoothly
    exact, exact_est = propagate_calibrated_circumferences(
        profile_circs={"waist": 85.0, "hip": 98.0, "chest": 102.0},
        anchor_weight_kg=78.0,
        anchor_fat_kg=15.6,
        anchor_imported_waist_cm=None,
        day_weight_kg=78.0,
        day_fat_kg=15.6,
        day_height_cm=175.0,
        day_imported_waist_cm=None,
        is_anchor=True,
    )
    assert exact == {"waist": 85.0, "hip": 98.0, "chest": 102.0}
    assert exact_est == []

    heavier, heavier_est = propagate_calibrated_circumferences(
        profile_circs={"waist": 85.0, "hip": 98.0, "chest": 102.0},
        anchor_weight_kg=78.0,
        anchor_fat_kg=15.6,
        anchor_imported_waist_cm=None,
        day_weight_kg=88.0,
        day_fat_kg=25.5,
        day_height_cm=175.0,
        day_imported_waist_cm=None,
        is_anchor=False,
    )
    assert heavier["waist"] is not None and heavier["waist"] > 90.0
    assert heavier["hip"] is not None and heavier["hip"] > 101.0
    assert heavier["chest"] is not None and heavier["chest"] > 105.0
    assert set(heavier_est) == {"waist_cm", "hip_cm", "chest_cm"}

    # BodyState estimator places profile tape only on anchor date
    raw = [
        DailyRawMetrics(
            day=date(2026, 7, 25),
            source_system="renpho_csv",
            weight_kg=86.5,
            height_cm=175.0,
            body_fat_pct=27.8,
            circumferences_cm={"waist": 98.0},
        ),
        DailyRawMetrics(
            day=date(2026, 9, 20),
            source_system="renpho_csv",
            weight_kg=81.0,
            height_cm=175.0,
            body_fat_pct=22.7,
            circumferences_cm={"waist": 91.0},
        ),
        DailyRawMetrics(
            day=date(2026, 11, 21),
            source_system="renpho_csv",
            weight_kg=75.5,
            height_cm=175.0,
            body_fat_pct=17.6,
        ),
    ]
    states = estimate_body_states(
        raw,
        presentation="masculine",
        age_years=36.0,
        profile_circumferences_cm={"waist": 88.0, "hip": 99.0, "chest": 103.0},
        calibration_date=date(2026, 9, 20),
        use_filtered=False,
    )
    # Earlier day shifts imported waist by anchor offset (-3.0 cm) and does NOT fabricate hip/chest
    assert states[0].circumferences["waist"].value == 95.0
    assert states[0].circumferences["waist"].quality == "derived"
    assert "hip" not in states[0].circumferences
    assert "chest" not in states[0].circumferences
    # Anchor day has exact profile tape
    assert states[1].geometry_tier == "G1"
    assert states[1].circumferences["waist"].value == 88.0
    assert states[1].circumferences["hip"].value == 99.0
    assert states[1].circumferences["chest"].value == 103.0
    # Future day without imported tape remains G0 (no static override)
    assert states[2].geometry_tier == "G0"
    assert states[2].circumferences == {}
