"""Unit tests for the Digital Twin v2 non-circular estimator and Kalman/RTS smoother."""

from __future__ import annotations

from datetime import date, timedelta

from vitalis.analytics.twin_estimator import (
    DailyRawMetrics,
    build_physical_targets,
    estimate_body_states,
    predicted_gas_volume_l,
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
