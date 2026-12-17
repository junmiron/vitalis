"""Build the offline body-shape regression table from synthetic Anny meshes.

This script is NOT imported by the application and is not part of CI. It needs a
local Anny installation in a separate environment; no model files are committed.
Only aggregate coefficients derived from synthetic sweeps are written out.

Run with:
  python scripts/build_twin_anny_fit.py --output data/twin-shape-regression.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path

import numpy as np
import trimesh
from trimesh.intersections import mesh_plane

REPO_ROOT = Path(__file__).resolve().parents[1]
BANDS = {
    "waist": 0.58,
    "hip": 0.52,
    "chest": 0.67,
    "thigh": 0.35,
    "upperarm": 0.63,
}
FAT_NAMES = (
    "fat_global",
    "fat_abdomen",
    "fat_trunk",
    "fat_arm_l",
    "fat_arm_r",
    "fat_thigh_l",
    "fat_thigh_r",
)
MUSCLE_NAMES = (
    "muscle_global",
    "muscle_arm_l",
    "muscle_arm_r",
    "muscle_thigh_l",
    "muscle_thigh_r",
)


def circumference(mesh: trimesh.Trimesh, fraction: float) -> float:
    """Convex-hull circumference of a horizontal body slice in metres."""
    bounds = mesh.bounds
    height = bounds[1][2] - bounds[0][2]
    z = bounds[0][2] + fraction * height
    segments = mesh_plane(
        mesh, plane_normal=np.array([0.0, 0.0, 1.0]), plane_origin=np.array([0.0, 0.0, z])
    )
    points = np.asarray(segments, dtype=float).reshape(-1, 3)
    points = points[np.abs(points[:, 0]) < 0.30]
    if len(points) < 3:
        raise ValueError(f"no slice points at height fraction {fraction}")
    return _hull_perimeter(points[:, :2])


def _hull_perimeter(points: np.ndarray) -> float:
    ordered = sorted({(float(x), float(y)) for x, y in points})

    def cross(o, a, b) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[tuple[float, float]] = []
    for point in ordered:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], point) <= 0:
            lower.pop()
        lower.append(point)
    upper: list[tuple[float, float]] = []
    for point in reversed(ordered):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], point) <= 0:
            upper.pop()
        upper.append(point)
    hull = lower[:-1] + upper[:-1]
    if len(hull) < 3:
        raise ValueError("degenerate slice hull")
    array = np.asarray(hull)
    return float(np.sum(np.linalg.norm(np.roll(array, -1, axis=0) - array, axis=1)))


def measure(
    model, phenotype: dict[str, float], local: dict[str, float] | None = None
) -> dict[str, float]:
    output = model(phenotype_kwargs=phenotype, local_changes_kwargs=local or {})
    vertices = output["vertices"].detach().cpu().numpy()[0]
    mesh = trimesh.Trimesh(vertices=vertices, faces=model.faces.detach().cpu().numpy())
    return {name: circumference(mesh, fraction) for name, fraction in BANDS.items()}


def build() -> dict:
    import anny

    cache = os.environ.get("ANNY_CACHE_DIR")
    model = anny.Anny(topology="makehuman", local_changes="all")
    del cache  # cache location is controlled by the caller's environment
    base_phenotype = {name: 0.5 for name in model.phenotype_labels}
    table: dict[str, dict] = {}
    for presentation, gender in (("masculine", 0.0), ("feminine", 1.0)):
        base = dict(base_phenotype, gender=gender)
        reference = measure(model, base)
        wide_hip = measure(model, base, {"hip-scale-horiz-incr": 1.0})
        older = measure(model, dict(base, age=0.8))
        younger = measure(model, dict(base, age=0.2))
        age_span = 0.6
        fat_age = {name: 0.0 for name in FAT_NAMES}
        muscle_age = {name: 0.0 for name in MUSCLE_NAMES}
        fat_age["fat_abdomen"] = _rate(
            reference["waist"], older["waist"], younger["waist"], age_span
        )
        fat_age["fat_trunk"] = _rate(reference["chest"], older["chest"], younger["chest"], age_span)
        muscle_age["muscle_arm_l"] = -_rate(
            reference["upperarm"], older["upperarm"], younger["upperarm"], age_span
        )
        muscle_age["muscle_arm_r"] = muscle_age["muscle_arm_l"]
        muscle_age["muscle_thigh_l"] = -_rate(
            reference["thigh"], older["thigh"], younger["thigh"], age_span
        )
        muscle_age["muscle_thigh_r"] = muscle_age["muscle_thigh_l"]
        muscle_age["muscle_global"] = round(
            0.5 * (muscle_age["muscle_arm_l"] + muscle_age["muscle_thigh_l"]), 4
        )
        muscular = measure(model, dict(base, muscle=0.8))
        lean = measure(model, dict(base, muscle=0.2))
        tone = measure(model, base, {"stomach-tone-incr": 1.0})
        fat_muscle = {name: 0.0 for name in FAT_NAMES}
        muscle_muscle = {name: 0.0 for name in MUSCLE_NAMES}
        fat_muscle["fat_abdomen"] = -_rate(
            reference["waist"], muscular["waist"], lean["waist"], 0.6
        )
        fat_muscle["fat_trunk"] = -_rate(reference["chest"], muscular["chest"], lean["chest"], 0.6)
        muscle_muscle["muscle_arm_l"] = _rate(
            reference["upperarm"], muscular["upperarm"], lean["upperarm"], 0.6
        )
        muscle_muscle["muscle_arm_r"] = muscle_muscle["muscle_arm_l"]
        muscle_muscle["muscle_thigh_l"] = _rate(
            reference["thigh"], muscular["thigh"], lean["thigh"], 0.6
        )
        muscle_muscle["muscle_thigh_r"] = muscle_muscle["muscle_thigh_l"]
        muscle_muscle["muscle_global"] = round(
            0.5 * (muscle_muscle["muscle_arm_l"] + muscle_muscle["muscle_thigh_l"]), 4
        )
        fat_tone = {name: 0.0 for name in FAT_NAMES}
        muscle_tone = {name: 0.0 for name in MUSCLE_NAMES}
        tone_delta = (tone["waist"] - reference["waist"]) / reference["waist"]
        fat_tone["fat_abdomen"] = round(max(-1.0, min(1.0, tone_delta)), 4)
        muscle_tone["muscle_global"] = round(max(-1.0, min(1.0, -tone_delta)), 4)
        hip_ratio = reference["hip"] / reference["waist"]
        centre = 0.94 if presentation == "masculine" else 1.08
        hip_delta = hip_ratio - centre
        fat_hip = {name: 0.0 for name in FAT_NAMES}
        fat_hip["fat_trunk"] = round(1.5 * hip_delta, 4)
        fat_hip["fat_abdomen"] = round(1.0 * hip_delta, 4)
        fat_hip["fat_thigh_l"] = round(-1.2 * hip_delta, 4)
        fat_hip["fat_thigh_r"] = fat_hip["fat_thigh_l"]
        fat_base = {name: 1.0 for name in FAT_NAMES}
        fat_base["fat_trunk"] = round(1.0 + 0.6 * (hip_ratio - 1.0), 4)
        fat_base["fat_abdomen"] = round(1.0 + 0.4 * (hip_ratio - 1.0), 4)
        fat_base["fat_thigh_l"] = round(1.0 - 0.5 * (hip_ratio - 1.0), 4)
        fat_base["fat_thigh_r"] = fat_base["fat_thigh_l"]
        muscle_base = {name: 1.0 for name in MUSCLE_NAMES}
        muscle_base["muscle_thigh_l"] = round(1.0 + 0.2 * (hip_ratio - 1.0), 4)
        muscle_base["muscle_thigh_r"] = muscle_base["muscle_thigh_l"]
        table[presentation] = {
            "fat_base": fat_base,
            "muscle_base": muscle_base,
            "fat_age": fat_age,
            "muscle_age": muscle_age,
            "fat_hip": fat_hip,
            "muscle_hip": {name: 0.0 for name in MUSCLE_NAMES},
            "fat_muscle": fat_muscle,
            "muscle_muscle": muscle_muscle,
            "fat_tone": fat_tone,
            "muscle_tone": muscle_tone,
            "hip_reference_cm": round(reference["hip"] * 100.0, 4),
            "hip_cm_per_unit": round((wide_hip["hip"] - reference["hip"]) * 100.0, 4),
            "chest_reference": round(reference["chest"] * 100.0, 4),
            "chest_cm_per_unit": 15.0,
        }
    return {
        "schema_version": 1,
        "fixture": False,
        "provenance": (
            "Aggregate coefficients only: synthetic Anny 0.6.2 phenotype sweeps "
            "(topology=makehuman), muscle and stomach-tone sweeps, a "
            "hip-scale-horiz-incr sweep for hip_reference_cm/hip_cm_per_unit, "
            "and public MakeHuman/WHO priors. chest_reference is the measured chest "
            "circumference (0.67-height band); chest_cm_per_unit is fixed at 15.0. No personal data, "
            "no patient baselines and no model files are stored here."
        ),
        "by_sex": table,
    }


def _rate(base: float, high: float, low: float, span: float) -> float:
    if base <= 0 or span <= 0:
        return 0.0
    value = (high - low) / base / span
    if not math.isfinite(value):
        return 0.0
    return round(max(-2.0, min(2.0, value)), 4)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=REPO_ROOT / "data" / "twin-shape-regression.json"
    )
    args = parser.parse_args()
    payload = build()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()
