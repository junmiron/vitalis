"""Offline evaluation harness for Digital Twin v2 adapters & inverse solver.

Requires a pre-provisioned Anny cache via ANNY_CACHE_DIR. No network access and
no licensed model files are downloaded or committed.
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import date
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from vitalis.analytics.twin_estimator import (  # noqa: E402
    DailyRawMetrics,
    build_physical_targets,
    estimate_body_states,
)
from vitalis.twin.anny_adapter import AnnyModelAdapter  # noqa: E402
from vitalis.twin.deltas import compute_smooth_normals  # noqa: E402
from vitalis.twin.measurements import measure_body_yup  # noqa: E402
from vitalis.twin.solver import InverseShapeSolver  # noqa: E402

MAE_CM_LIMIT = 2.0
VOLUME_ERROR_LIMIT = 0.03
NON_MONOTONE_STEP_LIMIT_CM = 0.25
TEMPORAL_JITTER_LIMIT_CM = 0.50
CPU_SOLVE_LIMIT_S = 3.0


def _save_views(vertices: np.ndarray, path: Path) -> None:
    from PIL import Image, ImageDraw

    lo_y, hi_y = float(vertices[:, 1].min()), float(vertices[:, 1].max())
    for title, axis in (("front", 0), ("side", 2), ("rear", 0)):
        panel = Image.new("RGB", (400, 600), (12, 16, 24))
        pen = ImageDraw.Draw(panel)
        for x, y, z in vertices[::3]:
            horiz = float(x if axis == 0 else z)
            px = int(200 + horiz * 320)
            py = int(580 - (float(y) - lo_y) / max(hi_y - lo_y, 1e-6) * 540)
            pen.point((px, py), fill=(200, 210, 225))
        pen.text((12, 12), title, fill=(140, 190, 240))
        panel.save(path / f"view-{title}.png")


def _check_ood_cases(solver: InverseShapeSolver, presentation: str) -> dict[str, object]:
    cases = [
        ("tall_lean", 196.0, 74.0, 11.0, 76.0, 92.0, 96.0),
        ("short_high_bmi", 156.0, 95.0, 38.0, 108.0, 114.0, 112.0),
        ("high_muscle_low_bf", 180.0, 92.0, 9.5, 81.0, 98.0, 114.0),
        ("older_central", 174.0, 88.0, 29.0, 104.0, 99.0, 106.0),
    ]
    results: list[dict[str, object]] = []
    for label, h, w, bf, waist, hip, chest in cases:
        raw = DailyRawMetrics(
            day=date(2026, 6, 1),
            source_system="synthetic",
            weight_kg=w,
            height_cm=h,
            body_fat_pct=bf,
            circumferences_cm={"waist": waist, "hip": hip, "chest": chest},
        )
        state = estimate_body_states([raw], presentation=presentation, age_years=45.0)[0]
        targets = build_physical_targets(state)
        t0 = time.perf_counter()
        sol, mesh = solver.solve(targets, max_nfev=30)
        elapsed = time.perf_counter() - t0
        norms = compute_smooth_normals(mesh.vertices, mesh.faces)
        valid_normals = bool(np.all(np.isfinite(norms)))
        measured = measure_body_yup(mesh.vertices, mesh.faces)
        results.append(
            {
                "case": label,
                "converged": sol.converged,
                "out_of_envelope": sol.out_of_envelope,
                "solve_s": round(elapsed, 3),
                "waist_err_cm": round(abs(measured["waist_cm"] - waist), 2),
                "hip_err_cm": round(abs(measured["hip_cm"] - hip), 2),
                "chest_err_cm": round(abs(measured["chest_cm"] - chest), 2),
                "valid_normals": valid_normals,
            }
        )
    return {
        "cases": results,
        "all_converged": all(bool(r["converged"]) and bool(r["valid_normals"]) for r in results),
        "max_solve_s": max(float(r["solve_s"]) for r in results),
    }


def _monotonic_and_jitter(adapter: AnnyModelAdapter, presentation: str) -> tuple[float, float]:
    base = np.array([0.5, 0.5, 0.5, 0.5, 0.0, 0.0], dtype=np.float64)
    if presentation == "feminine":
        base = np.append(base, 0.45)

    waists: list[float] = []
    for w in (0.3, 0.4, 0.5, 0.6, 0.7):
        th = base.copy()
        th[0] = w
        mesh = adapter.generate(th, presentation)
        waists.append(measure_body_yup(mesh.vertices, mesh.faces)["waist_cm"])
    worst_nonmonotone = float(max(0.0, -np.diff(waists).min(initial=0.0)))

    jitter_waists: list[float] = []
    for w in (0.500, 0.501, 0.502):
        th = base.copy()
        th[0] = w
        mesh = adapter.generate(th, presentation)
        jitter_waists.append(measure_body_yup(mesh.vertices, mesh.faces)["waist_cm"])
    worst_jitter = float(np.abs(np.diff(jitter_waists)).max(initial=0.0))
    return worst_nonmonotone, worst_jitter


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=REPO_ROOT / "var" / "twin-model-eval")
    args = parser.parse_args()
    if not os.environ.get("ANNY_CACHE_DIR"):
        raise RuntimeError("ANNY_CACHE_DIR must point to a pre-provisioned local cache")
    args.output.mkdir(parents=True, exist_ok=True)

    adapter = AnnyModelAdapter()
    solver = InverseShapeSolver(adapter)
    report: dict[str, object] = {"model": adapter.version, "samples": [], "ood": {}, "gate": {}}
    manifest: list[dict[str, object]] = []

    sample_specs = (
        ("masculine", 178.0, 82.0, 18.0, 86.0, 98.0, 102.0),
        ("feminine", 165.0, 64.0, 26.0, 74.0, 97.0, 91.0),
    )
    latencies: list[float] = []
    errs_cm: list[float] = []
    vol_ratios: list[float] = []

    for index, (sex, h, w, bf, waist, hip, chest) in enumerate(sample_specs, start=1):
        raw = DailyRawMetrics(
            day=date(2026, 6, 1),
            source_system="synthetic",
            weight_kg=w,
            height_cm=h,
            body_fat_pct=bf,
            circumferences_cm={"waist": waist, "hip": hip, "chest": chest},
        )
        state = estimate_body_states([raw], presentation=sex, age_years=34.0)[0]
        targets = build_physical_targets(state)
        t0 = time.perf_counter()
        sol, mesh = solver.solve(targets, max_nfev=35)
        elapsed = time.perf_counter() - t0
        latencies.append(elapsed)

        measured = measure_body_yup(mesh.vertices, mesh.faces)
        sample_errs = {
            "waist_cm": abs(measured["waist_cm"] - waist),
            "hip_cm": abs(measured["hip_cm"] - hip),
            "chest_cm": abs(measured["chest_cm"] - chest),
            "volume_ratio": abs(measured["volume_l"] - targets.target_volume_l)
            / targets.target_volume_l,
        }
        errs_cm.extend([sample_errs["waist_cm"], sample_errs["hip_cm"], sample_errs["chest_cm"]])
        vol_ratios.append(sample_errs["volume_ratio"])

        sample_dir = args.output / f"sample-{index:02d}"
        sample_dir.mkdir(parents=True, exist_ok=True)
        _save_views(mesh.vertices, sample_dir)
        report["samples"].append(
            {"sex": sex, "solve_s": round(elapsed, 3), "errors": sample_errs, "theta": sol.theta}
        )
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

    ood = _check_ood_cases(solver, "masculine")
    report["ood"] = ood

    worst_nonmonotone = max(
        _monotonic_and_jitter(adapter, sex)[0] for sex in ("masculine", "feminine")
    )
    worst_jitter = max(_monotonic_and_jitter(adapter, sex)[1] for sex in ("masculine", "feminine"))
    circumference_mae_cm = float(np.mean(errs_cm))
    volume_error = float(max(vol_ratios))
    p95_solve_s = float(max(latencies))

    gate = {
        "circumference_mae_cm": round(circumference_mae_cm, 4),
        "circumference_mae_cm_pass": circumference_mae_cm <= MAE_CM_LIMIT,
        "volume_error_ratio": round(volume_error, 4),
        "volume_error_pass": volume_error <= VOLUME_ERROR_LIMIT,
        "max_nonmonotone_step_cm": round(worst_nonmonotone, 5),
        "nonmonotone_pass": worst_nonmonotone <= NON_MONOTONE_STEP_LIMIT_CM,
        "max_temporal_jitter_cm": round(worst_jitter, 5),
        "temporal_pass": worst_jitter <= TEMPORAL_JITTER_LIMIT_CM,
        "ood_all_converged": bool(ood["all_converged"]),
        "max_cpu_solve_s": round(p95_solve_s, 3),
        "latency_pass": p95_solve_s <= CPU_SOLVE_LIMIT_S,
    }
    gate["pass"] = all(
        bool(v) for k, v in gate.items() if k.endswith("_pass") or k == "ood_all_converged"
    )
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
