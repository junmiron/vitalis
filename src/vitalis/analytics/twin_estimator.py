"""Non-circular BodyState estimator, continuous-time Kalman/RTS filter, and Target Builder."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

import numpy as np

from .twin_state import (
    BodyState,
    CompositionTier,
    GeometryTier,
    PhysicalTargets,
    ProvenanceField,
    TargetScalar,
)

EQUATION_VERSION = "twin-est-v2.0"

DEFAULT_HEIGHT_CM = {"masculine": 175.0, "feminine": 162.5}
DEFAULT_AGE_YEARS = 35.0

# Per-device measurement SDs (kg) used by the continuous-time Kalman filter.
DEVICE_NOISE_SD: dict[str, dict[str, float]] = {
    "renpho_csv": {"mass": 0.35, "fat": 1.15, "ffm": 1.05, "water": 0.90},
    "garmin_export": {"mass": 0.30, "fat": 1.05, "ffm": 0.95, "water": 0.85},
    "apple_export": {"mass": 0.30, "fat": 1.00, "ffm": 0.95, "water": 0.90},
    "google_export": {"mass": 0.35, "fat": 1.15, "ffm": 1.05, "water": 0.95},
    "manual": {"mass": 0.40, "fat": 1.40, "ffm": 1.30, "water": 1.10},
    "synthetic": {"mass": 0.30, "fat": 0.90, "ffm": 0.85, "water": 0.80},
}
_DEFAULT_NOISE = {"mass": 0.40, "fat": 1.40, "ffm": 1.30, "water": 1.10}


@dataclass(frozen=True, slots=True)
class DailyRawMetrics:
    """Canonical daily observation bundle assembled before estimation."""

    day: date
    source_system: str = "manual"
    device_id: str | None = None
    mixed_source: bool = False
    weight_kg: float | None = None
    height_cm: float | None = None
    bmi: float | None = None
    body_fat_pct: float | None = None
    fat_mass_kg: float | None = None
    ffm_kg: float | None = None
    total_muscle_kg: float | None = None
    skeletal_muscle_kg: float | None = None
    skeletal_muscle_pct: float | None = None
    muscle_pct: float | None = None
    water_kg: float | None = None
    water_pct: float | None = None
    bone_kg: float | None = None
    visceral_rating: float | None = None
    subcutaneous_pct: float | None = None
    circumferences_cm: dict[str, float] = field(default_factory=dict)
    segmental: dict[str, float] = field(default_factory=dict)
    vo2max_est: float | None = None
    weekly_activity_minutes: float | None = None
    outside_protocol: bool = False


def rfm_body_fat_pct(height_cm: float, waist_cm: float, sex: str) -> float:
    """Woolcott & Bergman Relative Fat Mass (RFM) equation, bounded to [4, 60]%."""
    if waist_cm <= 0 or height_cm <= 0:
        raise ValueError("height_cm and waist_cm must be positive for RFM")
    sex_offset = 12.0 if sex == "feminine" else 0.0
    rfm = 64.0 - 20.0 * (height_cm / waist_cm) + sex_offset
    return max(4.0, min(60.0, float(rfm)))


def bmi_prior_body_fat_pct(bmi: float, age_years: float, sex: str) -> float:
    """Deurenberg-style population BMI prior for body fat %, bounded to [5, 58]%."""
    sex_flag = 0.0 if sex == "feminine" else 1.0
    pct = 1.20 * bmi + 0.23 * age_years - 10.8 * sex_flag - 5.4
    return max(5.0, min(58.0, float(pct)))


def boer_ffm_kg(weight_kg: float, height_cm: float, sex: str) -> float:
    """Boer (1984) lean / fat-free body mass prediction."""
    if sex == "feminine":
        val = 0.252 * weight_kg + 0.473 * height_cm - 48.3
    else:
        val = 0.407 * weight_kg + 0.267 * height_cm - 19.2
    return max(0.40 * weight_kg, min(0.95 * weight_kg, float(val)))


def lee_smm_kg(weight_kg: float, height_cm: float, age_years: float, sex: str) -> float:
    """Lee et al. (2000) anthropometric skeletal muscle mass prediction (simplified non-ethnic)."""
    sex_flag = 0.0 if sex == "feminine" else 1.0
    height_m = height_cm / 100.0
    smm = 0.244 * weight_kg + 7.8 * height_m + 6.6 * sex_flag - 0.098 * age_years - 3.3
    return max(0.20 * weight_kg, min(0.60 * weight_kg, float(smm)))


def predicted_gas_volume_l(height_cm: float, sex: str) -> float:
    """Stature/sex-scaled lung FRC + gastrointestinal gas offset in liters (~1.5–3.2 L)."""
    h_m = max(1.2, min(2.3, height_cm / 100.0))
    frc = 2.24 * h_m - 1.5 if sex == "feminine" else 2.34 * h_m - 1.3
    gi_gas = 0.25
    return max(1.4, min(3.4, float(frc + gi_gas)))


def target_body_volume_l(
    fat_mass_kg: float,
    ffm_kg: float,
    height_cm: float,
    sex: str,
    *,
    water_kg: float | None = None,
    bone_kg: float | None = None,
) -> tuple[float, float]:
    """Compute target body volume (L) and SD using 2C or 3/4C FFM density + scaled gas."""
    rho_fat = 0.900
    rho_ffm = 1.100
    sd = 1.6

    if water_kg is not None and ffm_kg > 1.0 and 0.35 * ffm_kg <= water_kg <= 0.88 * ffm_kg:
        water_frac = water_kg / ffm_kg
        bone_frac = (
            bone_kg / ffm_kg
            if (bone_kg is not None and 0.02 * ffm_kg <= bone_kg <= 0.14 * ffm_kg)
            else 0.068
        )
        protein_frac = max(0.05, 1.0 - water_frac - bone_frac)
        inv_rho_ffm = water_frac / 0.9937 + bone_frac / 2.982 + protein_frac / 1.340
        rho_ffm = max(1.06, min(1.13, 1.0 / max(inv_rho_ffm, 1e-6)))
        sd = 1.1

    gas_l = predicted_gas_volume_l(height_cm, sex)
    vol_l = max(10.0, fat_mass_kg / rho_fat + ffm_kg / rho_ffm + gas_l)
    return float(vol_l), float(sd)


def compute_athletic_index(
    vo2max_est: float | None,
    weekly_activity_minutes: float | None,
    *,
    age_years: float,
    sex: str,
) -> float | None:
    """Internal prior-conditioning index in [0, 1]; never exposed as a health/fitness score."""
    if vo2max_est is None and weekly_activity_minutes is None:
        return None
    parts: list[float] = []
    if vo2max_est is not None and vo2max_est > 10.0:
        # Age/sex norm midpoint around 38-44 mL/kg/min decaying slowly with age.
        base_norm = (37.0 if sex == "feminine" else 42.0) - 0.22 * max(0.0, age_years - 25.0)
        vo2_score = max(0.0, min(1.0, (vo2max_est - (base_norm - 12.0)) / 24.0))
        parts.append(vo2_score)
    if weekly_activity_minutes is not None and weekly_activity_minutes >= 0.0:
        act_score = max(0.0, min(1.0, weekly_activity_minutes / 300.0))
        parts.append(act_score)
    if not parts:
        return None
    return float(sum(parts) / len(parts))


def _device_noise(source_system: str, device_id: str | None) -> dict[str, float]:
    base = dict(DEVICE_NOISE_SD.get(source_system, _DEFAULT_NOISE))
    if device_id and "dxa" in device_id.lower():
        return {"mass": 0.20, "fat": 0.45, "ffm": 0.45, "water": 0.50}
    return base


def _kalman_rts_smooth(
    days: Sequence[date],
    raw_mass: Sequence[float],
    raw_fat: Sequence[float | None],
    raw_ffm: Sequence[float | None],
    raw_water: Sequence[float | None],
    noises: Sequence[dict[str, float]],
    outside_flags: Sequence[bool],
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Continuous-time 3-state Kalman + RTS smoother over `[fat_mass, dry_ffm, hydration]`.

    Returns `(filtered_or_smoothed_states, state_sds, forward_latest_state)` where
    historical indices `0..T-2` use RTS smoothing and the latest point `T-1` uses the
    causal forward-filtered estimate.
    """
    n = len(days)
    init_fat = next((v for v in raw_fat if v is not None), 0.22 * raw_mass[0])
    init_ffm = next((v for v in raw_ffm if v is not None), raw_mass[0] - init_fat)
    x = np.array([float(init_fat), float(max(10.0, init_ffm)), 0.0], dtype=np.float64)
    p = np.diag([9.0, 9.0, 1.5])

    tau_h = 2.0  # hydration mean reversion time constant (days)
    sigma_h2 = 1.25  # stationary hydration variance (kg^2)
    q_fat_day = 0.015  # kg^2 / day
    q_ffm_day = 0.010  # kg^2 / day

    x_filt = np.zeros((n, 3), dtype=np.float64)
    p_filt = np.zeros((n, 3, 3), dtype=np.float64)
    x_pred_hist = np.zeros((n, 3), dtype=np.float64)
    p_pred_hist = np.zeros((n, 3, 3), dtype=np.float64)
    f_hist = np.zeros((n, 3, 3), dtype=np.float64)

    for i in range(n):
        if i == 0:
            x_pred = x.copy()
            p_pred = p.copy()
            f_mat = np.eye(3, dtype=np.float64)
        else:
            dt = max(1.0, float((days[i] - days[i - 1]).days))
            phi_h = math.exp(-dt / tau_h)
            f_mat = np.diag([1.0, 1.0, phi_h])
            q_mat = np.diag(
                [
                    q_fat_day * dt,
                    q_ffm_day * dt,
                    sigma_h2 * (1.0 - math.exp(-2.0 * dt / tau_h)),
                ]
            )
            x_pred = f_mat @ x
            p_pred = f_mat @ p @ f_mat.T + q_mat

        x_pred_hist[i] = x_pred
        p_pred_hist[i] = p_pred
        f_hist[i] = f_mat

        noise = noises[i]
        mult = 2.0 if outside_flags[i] else 1.0
        h_rows: list[list[float]] = [[1.0, 1.0, 1.0]]
        z_vals: list[float] = [float(raw_mass[i])]
        r_vals: list[float] = [(noise["mass"] * mult) ** 2]

        if raw_fat[i] is not None:
            h_rows.append([1.0, 0.0, 0.0])
            z_vals.append(float(raw_fat[i]))  # type: ignore[arg-type]
            r_vals.append((noise["fat"] * mult) ** 2)
        if raw_ffm[i] is not None:
            h_rows.append([0.0, 1.0, 1.0])
            z_vals.append(float(raw_ffm[i]))  # type: ignore[arg-type]
            r_vals.append((noise["ffm"] * mult) ** 2)
        if raw_water[i] is not None and x_pred[1] > 10.0:
            # Hydration deviation relative to expected 73% hydration of dry FFM.
            h_obs = float(raw_water[i]) - 0.73 * float(x_pred[1])  # type: ignore[arg-type]
            h_rows.append([0.0, 0.0, 1.0])
            z_vals.append(h_obs)
            r_vals.append((noise["water"] * mult) ** 2)

        h_mat = np.asarray(h_rows, dtype=np.float64)
        z_vec = np.asarray(z_vals, dtype=np.float64)
        r_mat = np.diag(r_vals)

        y_innov = z_vec - h_mat @ x_pred
        s_mat = h_mat @ p_pred @ h_mat.T + r_mat
        k_gain = np.linalg.solve(s_mat, h_mat @ p_pred).T
        x = x_pred + k_gain @ y_innov
        x[0] = max(1.0, x[0])
        x[1] = max(10.0, x[1])
        i_kh = np.eye(3, dtype=np.float64) - k_gain @ h_mat
        p = i_kh @ p_pred @ i_kh.T + k_gain @ r_mat @ k_gain.T

        x_filt[i] = x
        p_filt[i] = p

    # RTS backward smoother for historical timeline points (0..n-2); keep latest point causal.
    x_smooth = x_filt.copy()
    p_smooth = p_filt.copy()
    for i in range(n - 2, -1, -1):
        f_next = f_hist[i + 1]
        c_gain = np.linalg.solve(p_pred_hist[i + 1] + 1e-9 * np.eye(3), f_next @ p_filt[i]).T
        x_smooth[i] = x_filt[i] + c_gain @ (x_smooth[i + 1] - x_pred_hist[i + 1])
        x_smooth[i, 0] = max(1.0, x_smooth[i, 0])
        x_smooth[i, 1] = max(10.0, x_smooth[i, 1])
        p_smooth[i] = p_filt[i] + c_gain @ (p_smooth[i + 1] - p_pred_hist[i + 1]) @ c_gain.T

    # Preserve forward-filtered state for the latest date (`n - 1`)
    x_smooth[-1] = x_filt[-1]
    p_smooth[-1] = p_filt[-1]

    sds = np.sqrt(np.maximum(1e-6, np.diagonal(p_smooth, axis1=1, axis2=2)))
    return x_smooth, sds, x_filt[-1]


def select_calibration_anchor_index(days: Sequence[date], calibration_date: date | None) -> int:
    """Return index of the closest day to `calibration_date` (latest day when None)."""
    if not days:
        raise ValueError("days must be non-empty")
    if calibration_date is None:
        return len(days) - 1
    return min(range(len(days)), key=lambda i: abs((days[i] - calibration_date).days))


def propagate_calibrated_circumferences(
    *,
    profile_circs: dict[str, float],
    anchor_weight_kg: float,
    anchor_fat_kg: float,
    anchor_imported_waist_cm: float | None,
    day_weight_kg: float,
    day_fat_kg: float,
    day_height_cm: float,
    day_imported_waist_cm: float | None,
    is_anchor: bool,
) -> tuple[dict[str, float | None], list[str]]:
    """Return per-day circumferences anchored on one calibration date and scaled elsewhere."""
    if is_anchor or not profile_circs:
        return (
            {
                "waist": profile_circs.get("waist", day_imported_waist_cm),
                "hip": profile_circs.get("hip"),
                "chest": profile_circs.get("chest"),
            },
            [],
        )

    lean_0 = max(10.0, anchor_weight_kg - anchor_fat_kg)
    lean_t = max(10.0, day_weight_kg - day_fat_kg)
    df = day_fat_kg - anchor_fat_kg
    dl = lean_t - lean_0
    h_scale = max(0.75, min(1.35, (day_height_cm / 175.0) ** 1.5))

    propagated: list[str] = []
    if "waist" in profile_circs:
        if anchor_imported_waist_cm is not None and day_imported_waist_cm is not None:
            waist_val = profile_circs["waist"] + (day_imported_waist_cm - anchor_imported_waist_cm)
        else:
            waist_val = profile_circs["waist"] + (0.95 * df + 0.15 * dl) / h_scale
        waist_out: float | None = max(40.0, min(220.0, float(waist_val)))
        propagated.append("waist_cm")
    else:
        waist_out = day_imported_waist_cm

    hip_out: float | None = None
    if "hip" in profile_circs:
        hip_val = profile_circs["hip"] + (0.58 * df + 0.22 * dl) / h_scale
        hip_out = max(40.0, min(220.0, float(hip_val)))
        propagated.append("hip_cm")

    chest_out: float | None = None
    if "chest" in profile_circs:
        chest_val = profile_circs["chest"] + (0.50 * df + 0.35 * dl) / h_scale
        chest_out = max(40.0, min(220.0, float(chest_val)))
        propagated.append("chest_cm")

    return {"waist": waist_out, "hip": hip_out, "chest": chest_out}, propagated


def estimate_body_states(
    days: Sequence[DailyRawMetrics],
    *,
    presentation: Literal["masculine", "feminine"] = "masculine",
    sex_physiology: Literal["masculine", "feminine"] | None = None,
    age_years: float | None = None,
    height_cm_override: float | None = None,
    profile_circumferences_cm: dict[str, float] | None = None,
    calibration_date: date | None = None,
    use_filtered: bool = True,
) -> list[BodyState]:
    """Estimate complete `BodyState` objects with provenance, tiers, and Kalman/RTS smoothing."""
    if not days:
        return []

    ordered = sorted(days, key=lambda d: d.day)
    valid_rows = [
        r
        for r in ordered
        if r.weight_kg is not None and math.isfinite(r.weight_kg) and r.weight_kg > 0
    ]
    if not valid_rows:
        return []

    resolved_sex: Literal["masculine", "feminine"] = sex_physiology or presentation
    profile_circs = {
        k: float(v)
        for k, v in (profile_circumferences_cm or {}).items()
        if v is not None and math.isfinite(v) and v > 0
    }
    anchor_idx: int | None = None
    anchor_imported_waist: float | None = None
    if profile_circs:
        anchor_idx = select_calibration_anchor_index([r.day for r in valid_rows], calibration_date)
        anchor_imported_waist = valid_rows[anchor_idx].circumferences_cm.get("waist")

    # Stage 1: resolve per-day height, age, raw composition, sanity checks, and tiers
    prelim: list[dict[str, object]] = []
    for idx, row in enumerate(valid_rows):
        flags: list[str] = []
        if row.mixed_source:
            flags.append("mixed_source")
        if row.outside_protocol:
            flags.append("outside_protocol")

        mass_kg = float(row.weight_kg)  # type: ignore[arg-type]

        # Height resolution (never fabricate from unrelated signals)
        if height_cm_override is not None:
            height_field = ProvenanceField(height_cm_override, 0.5, "profile", "measured")
        elif row.height_cm is not None and row.height_cm > 50.0:
            height_field = ProvenanceField(float(row.height_cm), 0.7, row.source_system, "measured")
        elif row.bmi is not None and row.bmi > 5.0:
            est_h = 100.0 * math.sqrt(mass_kg / float(row.bmi))
            height_field = ProvenanceField(est_h, 2.5, row.source_system, "derived")
        else:
            height_field = ProvenanceField(DEFAULT_HEIGHT_CM[resolved_sex], 7.0, "prior", "imputed")

        # Chronological age ONLY (never metabolic.age.years)
        if age_years is not None:
            age_field = ProvenanceField(float(age_years), 0.5, "profile", "measured")
        else:
            age_field = ProvenanceField(DEFAULT_AGE_YEARS, 10.0, "prior", "imputed")

        # Circumferences: single-date profile calibration anchors Date X cleanly without overriding other dates.
        circs: dict[str, ProvenanceField] = {}
        for name, val in row.circumferences_cm.items():
            if math.isfinite(val) and val > 0:
                circs[name] = ProvenanceField(float(val), 1.2, row.source_system, "measured")
        if profile_circs and anchor_idx is not None:
            if idx == anchor_idx:
                for name, val in profile_circs.items():
                    circs[name] = ProvenanceField(val, 1.2, "profile", "measured")
            elif (
                "waist" in profile_circs
                and anchor_imported_waist is not None
                and "waist" in row.circumferences_cm
            ):
                shifted = max(
                    40.0,
                    min(
                        220.0,
                        profile_circs["waist"]
                        + (float(row.circumferences_cm["waist"]) - float(anchor_imported_waist)),
                    ),
                )
                circs["waist"] = ProvenanceField(shifted, 1.8, row.source_system, "derived")
        if "waist" in circs:
            w_ratio = circs["waist"].value / height_field.value
            if w_ratio < 0.34 or w_ratio > 0.85:
                flags.append("circumference_implausible")

        bmi_val = mass_kg / ((height_field.value / 100.0) ** 2)
        athletic = compute_athletic_index(
            row.vo2max_est,
            row.weekly_activity_minutes,
            age_years=age_field.value,
            sex=resolved_sex,
        )

        # Resolve fat_mass and ffm with strict mass balance & sanity checks
        bf_pct = row.body_fat_pct
        if bf_pct is not None and 0.0 < bf_pct < 1.0:
            bf_pct *= 100.0

        raw_fat: float | None = None
        raw_ffm: float | None = None
        fat_quality: Literal["measured", "device_estimate", "derived", "imputed"] = "imputed"
        ffm_quality: Literal["measured", "device_estimate", "derived", "imputed"] = "imputed"

        if row.fat_mass_kg is not None and 0.0 < row.fat_mass_kg < mass_kg:
            raw_fat = float(row.fat_mass_kg)
            fat_quality = "device_estimate"
        elif bf_pct is not None and 2.0 <= bf_pct <= 70.0:
            raw_fat = mass_kg * bf_pct / 100.0
            fat_quality = "derived"

        if row.ffm_kg is not None and 5.0 < row.ffm_kg < mass_kg:
            raw_ffm = float(row.ffm_kg)
            ffm_quality = "device_estimate"
        elif raw_fat is not None:
            raw_ffm = mass_kg - raw_fat
            ffm_quality = "derived"

        if raw_fat is None and raw_ffm is not None:
            raw_fat = mass_kg - raw_ffm
            fat_quality = "derived"

        if raw_fat is not None and raw_ffm is not None and abs((raw_fat + raw_ffm) - mass_kg) > 1.5:
            flags.append("mass_balance_mismatch")
            raw_ffm = mass_kg - raw_fat

        if raw_fat is None or raw_ffm is None:
            # C0 fallback: RFM if waist is measured, otherwise BMI/age/sex prior (+ athletic shift)
            if "waist" in circs:
                est_bf = rfm_body_fat_pct(height_field.value, circs["waist"].value, resolved_sex)
            else:
                est_bf = bmi_prior_body_fat_pct(bmi_val, age_field.value, resolved_sex)
                if athletic is not None:
                    # Capped, explicitly flagged sport-prior leanness shift
                    est_bf = max(6.0, est_bf - 4.0 * max(0.0, athletic - 0.5))
                    flags.append("sport_prior_applied")
            raw_fat = max(1.0, min(0.65 * mass_kg, mass_kg * est_bf / 100.0))
            raw_ffm = mass_kg - raw_fat
            fat_quality = "imputed"
            ffm_quality = "imputed"

        if raw_fat <= 0.0 or raw_fat >= mass_kg:
            flags.append("fat_mass_out_of_range")
            raw_fat = max(1.0, min(0.75 * mass_kg, raw_fat))
            raw_ffm = mass_kg - raw_fat

        # Water & Bone
        water_kg = row.water_kg
        if water_kg is None and row.water_pct is not None and row.water_pct > 0:
            wp = row.water_pct * 100.0 if row.water_pct < 1.0 else row.water_pct
            water_kg = mass_kg * wp / 100.0
        water_field: ProvenanceField | None = None
        if water_kg is not None and water_kg > 0:
            if water_kg > raw_ffm:
                flags.append("water_gt_ffm")
            else:
                water_field = ProvenanceField(
                    float(water_kg), 0.9, row.source_system, "device_estimate"
                )

        bone_field: ProvenanceField | None = None
        if row.bone_kg is not None and 0.3 <= row.bone_kg <= 12.0:
            bone_field = ProvenanceField(
                float(row.bone_kg), 0.25, row.source_system, "device_estimate"
            )

        # Separate skeletal_muscle_kg vs total_muscle_kg vs ffm_kg
        smm_val: float | None = None
        smm_qual: Literal["measured", "device_estimate", "derived", "imputed"] = "imputed"
        if row.skeletal_muscle_kg is not None and row.skeletal_muscle_kg > 0:
            smm_val = float(row.skeletal_muscle_kg)
            smm_qual = "device_estimate"
        elif row.skeletal_muscle_pct is not None and row.skeletal_muscle_pct > 0:
            sp = (
                row.skeletal_muscle_pct * 100.0
                if row.skeletal_muscle_pct < 1.0
                else row.skeletal_muscle_pct
            )
            smm_val = mass_kg * sp / 100.0
            smm_qual = "derived"

        tmm_val: float | None = None
        tmm_qual: Literal["measured", "device_estimate", "derived", "imputed"] = "imputed"
        if row.total_muscle_kg is not None and row.total_muscle_kg > 0:
            tmm_val = float(row.total_muscle_kg)
            tmm_qual = "device_estimate"
        elif row.muscle_pct is not None and row.muscle_pct > 0:
            mp = row.muscle_pct * 100.0 if row.muscle_pct < 1.0 else row.muscle_pct
            tmm_val = mass_kg * mp / 100.0
            tmm_qual = "derived"

        if smm_val is None and tmm_val is not None:
            smm_val = 0.62 * tmm_val
            smm_qual = "derived"
        if tmm_val is None and smm_val is not None:
            tmm_val = min(raw_ffm * 0.92, smm_val / 0.62)
            tmm_qual = "derived"

        if smm_val is None:
            smm_val = lee_smm_kg(mass_kg, height_field.value, age_field.value, resolved_sex)
            if athletic is not None:
                smm_val = min(raw_ffm * 0.65, smm_val * (1.0 + 0.08 * max(0.0, athletic - 0.5)))
            smm_qual = "imputed"
        if tmm_val is None:
            bone_est = bone_field.value if bone_field else 0.068 * raw_ffm
            tmm_val = max(smm_val, 0.86 * max(0.0, raw_ffm - bone_est))
            tmm_qual = "imputed"

        if smm_val > raw_ffm:
            flags.append("skeletal_muscle_gt_ffm")
            smm_val = 0.55 * raw_ffm
        elif smm_val > 0.78 * raw_ffm:
            flags.append("skeletal_muscle_looks_like_total")
            smm_val = min(0.60 * raw_ffm, 0.62 * smm_val)

        visceral_field = (
            ProvenanceField(float(row.visceral_rating), 1.5, row.source_system, "device_estimate")
            if row.visceral_rating is not None
            else None
        )
        subq_field = (
            ProvenanceField(float(row.subcutaneous_pct), 2.0, row.source_system, "device_estimate")
            if row.subcutaneous_pct is not None
            else None
        )

        # Decoupled Composition Tier (C0-C3) and Geometry Anchor Tier (G0-G2)
        has_bf_or_ffm = fat_quality != "imputed" or ffm_quality != "imputed"
        has_c2 = any(
            x is not None
            for x in (
                row.skeletal_muscle_kg,
                row.skeletal_muscle_pct,
                row.total_muscle_kg,
                row.muscle_pct,
                water_field,
                bone_field,
                visceral_field,
                subq_field,
            )
        )
        if row.segmental and has_bf_or_ffm:
            comp_tier: CompositionTier = "C3"
        elif has_bf_or_ffm and has_c2:
            comp_tier = "C2"
        elif has_bf_or_ffm:
            comp_tier = "C1"
        else:
            comp_tier = "C0"

        geom_tier: GeometryTier = (
            "G1" if any(k in circs for k in ("waist", "hip", "chest")) else "G0"
        )

        prelim.append(
            {
                "row": row,
                "height": height_field,
                "age": age_field,
                "mass_kg": mass_kg,
                "raw_fat": raw_fat,
                "raw_ffm": raw_ffm,
                "fat_quality": fat_quality,
                "ffm_quality": ffm_quality,
                "smm_val": smm_val,
                "smm_qual": smm_qual,
                "tmm_val": tmm_val,
                "tmm_qual": tmm_qual,
                "water": water_field,
                "bone": bone_field,
                "visceral": visceral_field,
                "subq": subq_field,
                "circs": circs,
                "athletic": athletic,
                "comp_tier": comp_tier,
                "geom_tier": geom_tier,
                "flags": tuple(dict.fromkeys(flags)),
            }
        )

    if not prelim:
        return []

    # Stage 2: Continuous-time Kalman + transient hydration state + RTS backward smoother
    smooth_states, sds, _ = _kalman_rts_smooth(
        days=[p["row"].day for p in prelim],  # type: ignore[union-attr]
        raw_mass=[float(p["mass_kg"]) for p in prelim],
        raw_fat=[float(p["raw_fat"]) if p["fat_quality"] != "imputed" else None for p in prelim],
        raw_ffm=[float(p["raw_ffm"]) if p["ffm_quality"] != "imputed" else None for p in prelim],
        raw_water=[p["water"].value if p["water"] is not None else None for p in prelim],  # type: ignore[union-attr]
        noises=[
            _device_noise(p["row"].source_system, p["row"].device_id)  # type: ignore[union-attr]
            for p in prelim
        ],
        outside_flags=[p["row"].outside_protocol for p in prelim],  # type: ignore[union-attr]
    )

    states: list[BodyState] = []
    for i, p in enumerate(prelim):
        row: DailyRawMetrics = p["row"]  # type: ignore[assignment]
        raw_mass = float(p["mass_kg"])
        raw_fat = float(p["raw_fat"])
        raw_ffm = float(p["raw_ffm"])

        if use_filtered:
            filt_fat = float(smooth_states[i, 0])
            filt_ffm = float(smooth_states[i, 1] + smooth_states[i, 2])
            filt_mass = max(12.0, filt_fat + filt_ffm)
            mass_sd = float(math.sqrt(sds[i, 0] ** 2 + sds[i, 1] ** 2))
            fat_sd = float(sds[i, 0])
            ffm_sd = float(math.sqrt(sds[i, 1] ** 2 + sds[i, 2] ** 2))
        else:
            filt_fat = raw_fat
            filt_ffm = raw_ffm
            filt_mass = raw_mass
            noise = _device_noise(row.source_system, row.device_id)
            mass_sd = noise["mass"]
            fat_sd = noise["fat"] if p["fat_quality"] != "imputed" else 4.0
            ffm_sd = noise["ffm"] if p["ffm_quality"] != "imputed" else 3.5

        smm_sd = 1.4 if p["smm_qual"] != "imputed" else 3.2
        tmm_sd = 1.8 if p["tmm_qual"] != "imputed" else 3.8

        states.append(
            BodyState(
                day=row.day,
                presentation_selected=presentation,
                sex_physiology=resolved_sex,
                age_years=p["age"],  # type: ignore[arg-type]
                height_cm=p["height"],  # type: ignore[arg-type]
                mass_kg=ProvenanceField(
                    filt_mass,
                    mass_sd,
                    row.source_system,
                    "measured" if not use_filtered else "derived",
                ),
                fat_mass_kg=ProvenanceField(
                    filt_fat,
                    fat_sd,
                    row.source_system if p["fat_quality"] != "imputed" else "prior",
                    p["fat_quality"],  # type: ignore[arg-type]
                ),
                ffm_kg=ProvenanceField(
                    filt_ffm,
                    ffm_sd,
                    row.source_system if p["ffm_quality"] != "imputed" else "prior",
                    p["ffm_quality"],  # type: ignore[arg-type]
                ),
                total_muscle_kg=ProvenanceField(
                    float(p["tmm_val"]),
                    tmm_sd,
                    row.source_system if p["tmm_qual"] != "imputed" else "prior",
                    p["tmm_qual"],  # type: ignore[arg-type]
                ),
                skeletal_muscle_kg=ProvenanceField(
                    float(p["smm_val"]),
                    smm_sd,
                    row.source_system if p["smm_qual"] != "imputed" else "prior",
                    p["smm_qual"],  # type: ignore[arg-type]
                ),
                water_kg=p["water"],  # type: ignore[arg-type]
                bone_kg=p["bone"],  # type: ignore[arg-type]
                visceral_rating=p["visceral"],  # type: ignore[arg-type]
                subcutaneous_pct=p["subq"],  # type: ignore[arg-type]
                circumferences=p["circs"],  # type: ignore[arg-type]
                segmental=dict(row.segmental),
                athletic_index=p["athletic"],  # type: ignore[arg-type]
                vo2max_est=row.vo2max_est,
                weekly_activity_minutes=row.weekly_activity_minutes,
                composition_tier=p["comp_tier"],  # type: ignore[arg-type]
                geometry_tier=p["geom_tier"],  # type: ignore[arg-type]
                flags=p["flags"],  # type: ignore[arg-type]
                raw_mass_kg=raw_mass,
                raw_fat_mass_kg=raw_fat,
                raw_ffm_kg=raw_ffm,
            )
        )
    return states


def build_physical_targets(state: BodyState) -> PhysicalTargets:
    """Convert `BodyState` into non-circular `PhysicalTargets` for the Shape Solver."""
    vol_l, vol_sd_l = target_body_volume_l(
        state.fat_mass_kg.value,
        state.ffm_kg.value,
        state.height_cm.value,
        state.sex_physiology,
        water_kg=state.water_kg.value if state.water_kg else None,
        bone_kg=state.bone_kg.value if state.bone_kg else None,
    )
    if state.composition_tier == "C0":
        vol_sd_l = max(vol_sd_l, 2.5)

    # Strictly exclude any imputed circumference to prevent BMI/prior circularity!
    circ_targets = {
        name: TargetScalar(field.value, field.sd)
        for name, field in state.circumferences.items()
        if field.quality != "imputed" and field.value > 0
    }
    smm_ratio = (
        state.skeletal_muscle_kg.value / state.mass_kg.value if state.mass_kg.value > 0 else None
    )
    return PhysicalTargets(
        day=state.day,
        presentation_selected=state.presentation_selected,
        sex_physiology=state.sex_physiology,
        age_years=state.age_years.value,
        bmi=state.bmi(),
        height_cm=TargetScalar(state.height_cm.value, state.height_cm.sd),
        target_volume_l=vol_l,
        volume_sd_l=vol_sd_l,
        circumferences_cm=circ_targets,
        segmental_fractions=dict(state.segmental),
        athletic_index=state.athletic_index,
        visceral_rating=state.visceral_rating.value if state.visceral_rating else None,
        body_fat_pct=state.body_fat_pct(),
        skeletal_muscle_ratio=smm_ratio,
    )


__all__ = [
    "DEVICE_NOISE_SD",
    "EQUATION_VERSION",
    "DailyRawMetrics",
    "bmi_prior_body_fat_pct",
    "boer_ffm_kg",
    "build_physical_targets",
    "compute_athletic_index",
    "estimate_body_states",
    "lee_smm_kg",
    "predicted_gas_volume_l",
    "propagate_calibrated_circumferences",
    "rfm_body_fat_pct",
    "select_calibration_anchor_index",
    "target_body_volume_l",
]
