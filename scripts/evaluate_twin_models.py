"""Offline evaluation harness for build-time body-model adapters.

Requires a pre-provisioned Anny cache via ANNY_CACHE_DIR. No network access and
no licensed model files are downloaded or committed.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from twin_models.anny_adapter import AnnyAdapter  # noqa: E402
from twin_models.measurements import DEFAULT_SPECS  # noqa: E402
from twin_models.targets import BODY_DENSITY_KG_M3, BodyTargets  # noqa: E402

MAE_CM_LIMIT = 1.5
VOLUME_ERROR_LIMIT = 0.03
NON_MONOTONE_STEP_LIMIT_M = 0.002
TEMPORAL_JITTER_LIMIT_M = 0.005


def _targets_from_params(adapter: AnnyAdapter, params: dict[str, float], sex: str) -> BodyTargets:
    vertices, faces = adapter.generate(params)
    measured = adapter.measure(vertices, faces)
    volume = adapter.volume_m3(vertices, faces)
    return BodyTargets(
        height_cm=float(np.max(vertices[:, 2]) - np.min(vertices[:, 2])) * 100.0,
        weight_kg=volume * BODY_DENSITY_KG_M3,
        fat_mass_kg=0.0,
        muscle_kg=volume * BODY_DENSITY_KG_M3 * params.get("muscle", 0.5),
        body_fat_pct=None,
        sex=sex,
        age_years=30.0,
        waist_cm=measured["waist"] * 100.0,
        hip_cm=measured["hip"] * 100.0,
        volume_m3=volume,
        circumferences_cm={key: value * 100.0 for key, value in measured.items()},
    )


def _fit_errors(adapter: AnnyAdapter, targets: BodyTargets) -> dict[str, float]:
    params = adapter.fit(targets)
    vertices, faces = adapter.generate(params)
    measured = adapter.measure(vertices, faces)
    errors = {
        f"{spec.name}_cm": abs(measured[spec.name] * 100.0 - targets.circumferences_cm[spec.name])
        for spec in DEFAULT_SPECS
        if spec.name in targets.circumferences_cm
    }
    volume = adapter.volume_m3(vertices, faces)
    errors["volume_ratio"] = abs(volume - targets.volume_m3) / targets.volume_m3
    return errors


def _sweeps(adapter: AnnyAdapter, sex: str) -> tuple[float, float]:
    base = {
        "gender": 1.0 if sex == "feminine" else 0.0,
        "age": 0.5,
        "muscle": 0.5,
        "height": 0.5,
        "proportions": 0.5,
        "stomach-tone-incr": 0.5,
    }
    series: list[dict[str, float]] = []
    for weight in (0.3, 0.4, 0.5, 0.6, 0.7):
        vertices, faces = adapter.generate({**base, "weight": weight})
        series.append(adapter.measure(vertices, faces))
    worst = 0.0
    for spec in DEFAULT_SPECS:
        values = [item[spec.name] for item in series]
        steps = np.diff(values)
        worst = max(worst, float(max(0.0, -steps.min(initial=0.0))))
    jitter_series = []
    for weight in (0.500, 0.501, 0.502):
        vertices, faces = adapter.generate({**base, "weight": weight})
        jitter_series.append(adapter.measure(vertices, faces))
    jitter = 0.0
    for spec in DEFAULT_SPECS:
        values = [item[spec.name] for item in jitter_series]
        jitter = max(jitter, float(np.abs(np.diff(values)).max(initial=0.0)))
    return worst, jitter


def _save_views(vertices: np.ndarray, path: Path) -> None:
    from PIL import Image, ImageDraw

    lo_z, hi_z = float(vertices[:, 2].min()), float(vertices[:, 2].max())
    for title, axis in (("front", 0), ("side", 1), ("rear", 0)):
        panel = Image.new("RGB", (400, 600), (12, 16, 24))
        pen = ImageDraw.Draw(panel)
        for x, y, z in vertices[::3]:
            horiz = float(x if axis == 0 else y)
            px = int(200 + horiz * 320)
            py = int(580 - (float(z) - lo_z) / max(hi_z - lo_z, 1e-6) * 540)
            pen.point((px, py), fill=(200, 210, 225))
        pen.text((12, 12), title, fill=(140, 190, 240))
        panel.save(path / f"view-{title}.png")


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=REPO_ROOT / "var" / "twin-model-eval")
    args = parser.parse_args()
    if not os.environ.get("ANNY_CACHE_DIR"):
        raise RuntimeError("ANNY_CACHE_DIR must point to a pre-provisioned local cache")
    args.output.mkdir(parents=True, exist_ok=True)
    adapter = AnnyAdapter()
    report: dict[str, object] = {"model": adapter.name, "samples": [], "gate": {}}
    manifest: list[dict[str, object]] = []
    for index, (sex, params) in enumerate(
        (
            (
                "masculine",
                {
                    "gender": 0.0,
                    "age": 0.4,
                    "muscle": 0.7,
                    "weight": 0.55,
                    "height": 0.6,
                    "proportions": 0.5,
                    "stomach-tone-incr": 0.6,
                },
            ),
            (
                "feminine",
                {
                    "gender": 1.0,
                    "age": 0.5,
                    "muscle": 0.4,
                    "weight": 0.45,
                    "height": 0.5,
                    "proportions": 0.5,
                    "stomach-tone-incr": 0.5,
                },
            ),
        ),
        start=1,
    ):
        targets = _targets_from_params(adapter, params, sex)
        errors = _fit_errors(adapter, targets)
        sample_dir = args.output / f"sample-{index:02d}"
        sample_dir.mkdir(parents=True, exist_ok=True)
        vertices, faces = adapter.generate(adapter.fit(targets))
        _save_views(vertices, sample_dir)
        report["samples"].append({"sex": sex, "errors": errors})
        manifest.append(
            {
                "sample": f"sample-{index:02d}",
                "sex": sex,
                "views": [
                    f"sample-{index:02d}/view-front.png",
                    f"sample-{index:02d}/view-side.png",
                    f"sample-{index:02d}/view-rear.png",
                ],
            }
        )
    worst_nonmonotone = max(_sweeps(adapter, sex)[0] for sex in ("masculine", "feminine"))
    worst_jitter = max(_sweeps(adapter, sex)[1] for sex in ("masculine", "feminine"))
    errors = [item["errors"] for item in report["samples"]]
    circumference_mae_cm = float(
        np.mean([value for item in errors for key, value in item.items() if key.endswith("_cm")])
    )
    volume_error = max(float(item["volume_ratio"]) for item in errors)
    gate = {
        "circumference_mae_cm": round(circumference_mae_cm, 4),
        "circumference_mae_cm_pass": circumference_mae_cm <= MAE_CM_LIMIT,
        "volume_error_ratio": round(volume_error, 4),
        "volume_error_pass": volume_error <= VOLUME_ERROR_LIMIT,
        "max_nonmonotone_step_m": round(worst_nonmonotone, 5),
        "nonmonotone_pass": worst_nonmonotone <= NON_MONOTONE_STEP_LIMIT_M,
        "max_temporal_jitter_m": round(worst_jitter, 5),
        "temporal_pass": worst_jitter <= TEMPORAL_JITTER_LIMIT_M,
    }
    gate["pass"] = all(value for key, value in gate.items() if key.endswith("_pass"))
    report["gate"] = gate
    (args.output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (args.output / "blind-manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    print(json.dumps(gate, indent=2))
    if not gate["pass"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
