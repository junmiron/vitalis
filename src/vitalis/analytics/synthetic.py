"""Synthetic dataset generator & zero-PHI multi-source export pack builder.

Produces realistic synthetic data across Apple Health ZIP, Google Takeout ZIP, Renpho CSV, and
Lab PDF so any reviewer can test the entire offline ingestion + analytics pipeline in <60 seconds.
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np

from vitalis.canonical import Catalog, LabObservation, Observation, load_catalog
from vitalis.runtime_paths import bundle_root

BODY_COMPOSITION_IDS = (
    "height.cm",
    "waist.circumference",
    "bmi",
    "body.fat_mass.kg",
    "body.lean.kg",
    "body.water.pct",
    "body.water_mass.kg",
    "body.visceral.fat",
    "bone.mass.kg",
    "body.total_muscle.kg",
    "body.protein_mass.kg",
    "body.protein.pct",
    "body.subcutaneous_fat.pct",
    "metabolic.age.years",
    "body.muscle.pct",
    "body.skeletal_muscle.pct",
    "body.bone.pct",
    "bmr",
)

TZ = UTC


@dataclass(frozen=True, slots=True)
class InjectedPattern:
    kind: str
    metric_id: str
    day: date
    effect: float
    detail: str = ""


@dataclass(slots=True)
class SyntheticDataset:
    start_day: date
    n_days: int
    series: dict[str, list[tuple[datetime, float]]] = field(default_factory=dict)
    labs: list[LabObservation] = field(default_factory=list)
    truth: list[InjectedPattern] = field(default_factory=list)

    def days(self) -> list[date]:
        return [self.start_day + timedelta(days=i) for i in range(self.n_days)]

    def observations(
        self, *, source_system: str = "synthetic", catalog: Catalog | None = None
    ) -> list[Observation]:
        catalog = catalog or load_catalog(bundle_root() / "data" / "metrics-catalog.csv")
        out: list[Observation] = []
        for metric_id, points in self.series.items():
            for ts, value in points:
                out.append(
                    Observation(
                        metric_id=metric_id,
                        ts=ts,
                        value=float(value),
                        unit=catalog.get(metric_id).ucum_unit if metric_id in catalog else "score",
                        granularity="day",
                        source_system=source_system,
                    )
                )
        return out


def generate_synthetic_dataset(
    *, n_days: int = 240, start_day: date | None = None, seed: int = 7, dropout: float = 0.08
) -> SyntheticDataset:
    rng = np.random.default_rng(seed)
    start = start_day or (date(2026, 11, 20) - timedelta(days=n_days))
    ds = SyntheticDataset(start_day=start, n_days=n_days)
    days = ds.days()

    def stamp(d: date, hour: int = 7) -> datetime:
        return datetime(d.year, d.month, d.day, hour, tzinfo=TZ)

    def keep(i: int) -> bool:
        return rng.random() >= dropout

    cp_index = int(n_days * 0.62)
    # Resting heart rate (+7 bpm shift)
    noise = np.zeros(n_days)
    rhr_pts = []
    for i in range(n_days):
        noise[i] = 0.65 * noise[i - 1] + rng.normal(0, 1.5) if i else rng.normal(0, 1.5)
        level = 58.0 + (7.0 if i >= cp_index else 0.0)
        if keep(i):
            rhr_pts.append((stamp(days[i]), round(float(level + noise[i]), 1)))
    ds.series["hr.resting"] = rhr_pts
    ds.truth.append(InjectedPattern("level_shift_up", "hr.resting", days[cp_index], 7.0))

    # Sleep duration (weekday/weekend rhythm + 16-day lower block) -> drives lagged HRV association
    debt_from, debt_to = int(n_days * 0.50), int(n_days * 0.50) + 16
    sleep_raw = np.zeros(n_days)
    sleep_pts = []
    for i in range(n_days):
        weekend = 0.5 if days[i].weekday() >= 5 else 0.0
        base = 7.3 + weekend - (1.2 if debt_from <= i < debt_to else 0.0)
        sleep_raw[i] = base + rng.normal(0, 0.35)
        if keep(i):
            sleep_pts.append((stamp(days[i], 23), round(float(sleep_raw[i]), 2)))
    ds.series["sleep.duration_total"] = sleep_pts

    # HRV RMSSD (correlated with prior night's sleep + regime shift)
    hrv_pts = []
    for i in range(n_days):
        prior_sleep = sleep_raw[i - 1] if i > 0 else sleep_raw[0]
        base = 56.0 + 4.5 * (prior_sleep - 7.3) - (11.0 if i >= cp_index else 0.0)
        val = max(12.0, base + rng.normal(0, 2.8))
        if keep(i):
            hrv_pts.append((stamp(days[i], 6), round(float(val), 1)))
    ds.series["hrv.rmssd"] = hrv_pts
    ds.truth.append(InjectedPattern("level_shift_down", "hrv.rmssd", days[cp_index], -11.0))

    # VO2max gradual upward trend
    start_trend = int(n_days * 0.25)
    vo2_pts = []
    for i in range(n_days):
        level = 39.0 + (0.015 * (i - start_trend) if i >= start_trend else 0.0)
        if keep(i):
            vo2_pts.append((stamp(days[i], 8), round(float(level + rng.normal(0, 0.3)), 2)))
    ds.series["vo2max.est"] = vo2_pts
    ds.truth.append(InjectedPattern("trend_up", "vo2max.est", days[start_trend], 0.45))

    # Steps & active calories
    steps_pts, kcal_pts = [], []
    for i in range(n_days):
        factor = 1.0 if days[i].weekday() < 5 else 0.78
        s_val = max(900.0, 8600.0 * factor + rng.normal(0, 1100.0))
        k_val = max(120.0, s_val * 0.045 + rng.normal(0, 35.0))
        if keep(i):
            steps_pts.append((stamp(days[i], 20), round(s_val)))
            kcal_pts.append((stamp(days[i], 20), round(k_val, 1)))
    ds.series["steps.total"] = steps_pts
    ds.series["energy.active.kcal"] = kcal_pts

    # Body weight & composition
    w_pts, fat_pts, muscle_pts, progress_pts = [], [], [], []
    denom = float(max(n_days - 1, 1))
    for i in range(n_days):
        progress = i / denom
        w = 86.5 - 11.0 * progress + rng.normal(0, 0.25)
        f = 27.8 - 10.2 * progress + rng.normal(0, 0.2)
        m = 34.5 + 1.3 * progress + rng.normal(0, 0.15)
        if keep(i):
            ts = stamp(days[i], 7)
            w_pts.append((ts, round(float(w), 2)))
            fat_pts.append((ts, round(float(f), 2)))
            muscle_pts.append((ts, round(float(m), 2)))
            progress_pts.append(progress)
    ds.series["weight.kg"] = w_pts
    ds.series["body.fat.pct"] = fat_pts
    ds.series["body.muscle.kg"] = muscle_pts

    # Coherent derived body-composition series for the remaining mapped scale metrics.
    composition: dict[str, list[tuple[datetime, float]]] = {mid: [] for mid in BODY_COMPOSITION_IDS}
    for (ts, weight), (_, fat_pct), (_, skeletal), progress in zip(
        w_pts, fat_pts, muscle_pts, progress_pts, strict=True
    ):
        fat_mass = weight * fat_pct / 100.0
        lean = weight - fat_mass
        water_pct = 52.5 + 5.5 * progress + 0.3 * rng.normal()
        water_mass = weight * water_pct / 100.0
        bone_mass = weight * 0.041
        total_muscle = min(lean * 0.92, skeletal * 1.48)
        protein_mass = lean * 0.27
        values = {
            "height.cm": 175.0,
            "waist.circumference": 98.5 - 14.0 * progress + 0.4 * rng.normal(),
            "bmi": weight / (1.75**2),
            "body.fat_mass.kg": fat_mass,
            "body.lean.kg": lean,
            "body.water.pct": water_pct,
            "body.water_mass.kg": water_mass,
            "body.visceral.fat": 10.5 - 3.8 * progress + 0.2 * rng.normal(),
            "bone.mass.kg": bone_mass,
            "body.total_muscle.kg": total_muscle,
            "body.protein_mass.kg": protein_mass,
            "body.protein.pct": protein_mass / weight * 100.0,
            "body.subcutaneous_fat.pct": fat_pct * 0.8,
            "metabolic.age.years": 39.0 - 4.0 * progress + 0.2 * rng.normal(),
            "body.muscle.pct": total_muscle / weight * 100.0,
            "body.skeletal_muscle.pct": skeletal / weight * 100.0,
            "body.bone.pct": bone_mass / weight * 100.0,
            "bmr": 1600.0 + 4.0 * weight,
        }
        for metric_id, value in values.items():
            composition[metric_id].append((ts, round(float(value), 3)))
    ds.series.update(composition)

    # SpO2 with one synthetic outlier point
    spo2_idx = int(n_days * 0.38)
    spo2_pts = []
    for i in range(n_days):
        v = 89.0 if i == spo2_idx else 96.2 + rng.normal(0, 0.6)
        if keep(i) or i == spo2_idx:
            spo2_pts.append((stamp(days[i], 3), round(float(np.clip(v, 70, 100)), 1)))
    ds.series["spo2.night_min"] = spo2_pts

    # Three synthetic lab panels
    panel_days = [days[int(n_days * 0.05)], days[int(n_days * 0.50)], days[n_days - 3]]
    ldl_vals = [2.8, 3.1, 3.4]
    for p_day, ldl_val in zip(panel_days, ldl_vals, strict=True):
        rep_id = f"SYN-{p_day.isoformat()}"
        rep_dt = datetime(p_day.year, p_day.month, p_day.day, 10, tzinfo=TZ)
        ds.labs.extend(
            [
                LabObservation(
                    "lab.ldl",
                    "lipids",
                    rep_id,
                    ldl_val,
                    "mmol/L",
                    0.0,
                    3.0,
                    "0.0-3.0",
                    "synthetic",
                    reported_at=rep_dt,
                ),
                LabObservation(
                    "lab.hdl",
                    "lipids",
                    rep_id,
                    1.45,
                    "mmol/L",
                    1.0,
                    2.0,
                    "1.0-2.0",
                    "synthetic",
                    reported_at=rep_dt,
                ),
                LabObservation(
                    "lab.tg",
                    "lipids",
                    rep_id,
                    1.1,
                    "mmol/L",
                    0.0,
                    1.7,
                    "<1.7",
                    "synthetic",
                    reported_at=rep_dt,
                ),
                LabObservation(
                    "lab.hba1c",
                    "metabolic",
                    rep_id,
                    5.4,
                    "%",
                    4.0,
                    5.7,
                    "4.0-5.7",
                    "synthetic",
                    reported_at=rep_dt,
                ),
                LabObservation(
                    "lab.tc",
                    "lipids",
                    rep_id,
                    round(ldl_val + 1.45 + 0.5, 2),
                    "mmol/L",
                    0.0,
                    5.2,
                    "<5.2",
                    "synthetic",
                    reported_at=rep_dt,
                ),
            ]
        )

    return ds


RENPHO_HEADERS = {
    "weight.kg": "Weight(kg)",
    "bmi": "BMI",
    "body.fat.pct": "Body Fat(%)",
    "body.fat_mass.kg": "Fat Mass(kg)",
    "body.muscle.pct": "Muscle Percentage(%)",
    "body.muscle.kg": "Skeletal Muscle Mass(kg)",
    "body.skeletal_muscle.pct": "Skeletal Muscle(%)",
    "body.total_muscle.kg": "Muscle Mass(kg)",
    "body.bone.pct": "Bone Mass(%)",
    "bone.mass.kg": "Bone Mass(kg)",
    "body.protein.pct": "Protein(%)",
    "body.protein_mass.kg": "Protein Mass(kg)",
    "body.water.pct": "Body Water(%)",
    "body.water_mass.kg": "Body Water Mass(kg)",
    "body.lean.kg": "Fat-Free Body Weight(kg)",
    "body.subcutaneous_fat.pct": "Subcutaneous Fat(%)",
    "body.visceral.fat": "Visceral Fat",
    "bmr": "BMR(kcal)",
    "metabolic.age.years": "Metabolic Age",
}


def build_synthetic_export_pack(
    output_dir: str | Path, *, n_days: int = 120, catalog: Catalog | None = None
) -> dict[str, Path]:
    """Write a zero-PHI synthetic export pack using catalog-derived units."""
    catalog = catalog or load_catalog(bundle_root() / "data" / "metrics-catalog.csv")
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    ds = generate_synthetic_dataset(n_days=n_days, start_day=date(2026, 7, 25), seed=42)

    # 1. Apple Health export ZIP (HR, HRV, VO2max, SpO2, Sleep)
    apple_path = out / "apple_health_export.zip"
    apple_lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<HealthData>"]
    hk_map = {
        "hr.resting": ("HKQuantityTypeIdentifierRestingHeartRate", "count/min"),
        "hrv.rmssd": ("HKQuantityTypeIdentifierHeartRateVariabilitySDNN", "ms"),
        "vo2max.est": ("HKQuantityTypeIdentifierVO2Max", "mL/min/kg"),
        "spo2.night_min": ("HKQuantityTypeIdentifierOxygenSaturation", "%"),
    }
    for mid, hk_type in (
        ("height.cm", "HKQuantityTypeIdentifierHeight"),
        ("waist.circumference", "HKQuantityTypeIdentifierWaistCircumference"),
    ):
        for ts, val in ds.series.get(mid, []):
            stamp = ts.strftime("%Y-%m-%d %H:%M:%S +0000")
            apple_lines.append(
                f'  <Record type="{hk_type}" startDate="{stamp}" endDate="{stamp}" '
                f'value="{val}" unit="{catalog.get(mid).ucum_unit}" sourceName="Synthetic Watch"/>'
            )
    for mid, (hk_type, unit) in hk_map.items():
        for ts, val in ds.series.get(mid, []):
            stamp = ts.strftime("%Y-%m-%d %H:%M:%S +0000")
            apple_lines.append(
                f'  <Record type="{escape(hk_type)}" startDate="{stamp}" endDate="{stamp}" '
                f'value="{val}" unit="{escape(unit)}" sourceName="Synthetic Watch"/>'
            )
    for ts, hours in ds.series.get("sleep.duration_total", []):
        end_dt = ts + timedelta(hours=float(hours))
        s_str = ts.strftime("%Y-%m-%d %H:%M:%S +0000")
        e_str = end_dt.strftime("%Y-%m-%d %H:%M:%S +0000")
        apple_lines.append(
            f'  <Record type="HKCategoryTypeIdentifierSleepAnalysis" startDate="{s_str}" '
            f'endDate="{e_str}" value="HKCategoryValueSleepAnalysisAsleepCore" sourceName="Synthetic Watch"/>'
        )
    apple_lines.append("</HealthData>")
    with zipfile.ZipFile(apple_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("apple_health_export/export.xml", "\n".join(apple_lines))

    # 2. Google Takeout / Health Connect export ZIP (Steps + Active Calories)
    google_path = out / "google_takeout_health.zip"
    records = []
    for ts, val in ds.series.get("steps.total", []):
        records.append(
            {"metric": "steps", "timestamp": ts.isoformat(), "value": val, "unit": "steps"}
        )
    for ts, val in ds.series.get("energy.active.kcal", []):
        records.append(
            {"metric": "active_calories", "timestamp": ts.isoformat(), "value": val, "unit": "kcal"}
        )
    with zipfile.ZipFile(google_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("Takeout/Fit/daily_metrics.json", json.dumps({"records": records}, indent=2))

    # 3. Renpho CSV with every importer-mapped body-composition column.
    renpho_path = out / "renpho_scale.csv"
    buf = io.StringIO()
    writer = csv.writer(buf)
    headers = ["Date", "Time", *RENPHO_HEADERS.values()]
    writer.writerow(headers)
    values_by_day: dict[date, dict[str, float]] = {}
    for metric_id in RENPHO_HEADERS:
        for ts, value in ds.series.get(metric_id, []):
            values_by_day.setdefault(ts.date(), {})[metric_id] = value
    for day in sorted(values_by_day):
        values = values_by_day[day]
        writer.writerow(
            [day.strftime("%Y-%m-%d"), "07:30:00", *(values.get(mid, "") for mid in RENPHO_HEADERS)]
        )
    renpho_path.write_text(buf.getvalue(), encoding="utf-8")

    # 4. Synthetic Lab Panel PDF (PyMuPDF)
    lab_path = out / "sample_lab_panel.pdf"
    _write_synthetic_lab_pdf(lab_path)

    return {
        "apple_export": apple_path,
        "google_export": google_path,
        "renpho_csv": renpho_path,
        "lab_pdf": lab_path,
    }


def _write_synthetic_lab_pdf(dest: Path) -> None:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text(
        (48, 56), "SYNTHETIC SAMPLE LABORATORY REPORT (DEMO ONLY)", fontsize=13, fontname="hebo"
    )
    page.insert_text((48, 76), "Report Date: 2026-11-10", fontsize=10, fontname="helv")

    # Header columns matched by lab_pdf._detect_columns()
    y = 116
    page.insert_text((48, y), "Marker", fontsize=10, fontname="hebo")
    page.insert_text((260, y), "Result", fontsize=10, fontname="hebo")
    page.insert_text((350, y), "Unit", fontsize=10, fontname="hebo")
    page.insert_text((440, y), "Reference", fontsize=10, fontname="hebo")

    rows = [
        ("LIPID PANEL", "", "", ""),
        ("Total cholesterol", "4.85", "mmol/L", "[ < 5.20 ]"),
        ("LDL cholesterol", "2.95", "mmol/L", "[ 0.0 - 3.0 ]"),
        ("HDL cholesterol", "1.48", "mmol/L", "[ 1.0 - 2.0 ]"),
        ("Triglycerides", "1.12", "mmol/L", "[ < 1.70 ]"),
        ("METABOLIC PANEL", "", "", ""),
        ("HbA1c", "5.3", "%", "[ 4.0 - 5.7 ]"),
        ("Fasting glucose", "4.9", "mmol/L", "[ 3.9 - 5.6 ]"),
    ]
    for marker, res, unit, ref in rows:
        y += 22
        font = "hebo" if not res else "helv"
        page.insert_text((48, y), marker, fontsize=10, fontname=font)
        if res:
            page.insert_text((260, y), res, fontsize=10, fontname="helv")
            page.insert_text((350, y), unit, fontsize=10, fontname="helv")
            page.insert_text((440, y), ref, fontsize=10, fontname="helv")

    doc.save(dest)
    doc.close()


__all__ = [
    "InjectedPattern",
    "SyntheticDataset",
    "build_synthetic_export_pack",
    "generate_synthetic_dataset",
]
