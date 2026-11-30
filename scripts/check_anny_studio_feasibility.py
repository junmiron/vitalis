"""Decide the offline Anny-to-Studio asset route without changing committed assets.

Writes a decision artifact under ``var/`` (never committed). Two routes are possible:

* ``direct`` — Anny's MakeHuman topology matches the committed Studio body, so
  existing MPFB garments, eyes, hair and skin can be reused unchanged.
* ``transfer_morphs`` — topologies differ, so the committed MPFB shell is kept and
  Anny-computed deltas are mapped onto it via ``transfer_morphs()`` in
  ``scripts/build_twin_asset_blender.py``.

Requires a pre-provisioned Anny cache via ``ANNY_CACHE_DIR``; no network access.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import numpy as np
import trimesh
from scipy.spatial import cKDTree

REPO_ROOT = Path(__file__).resolve().parents[1]
STUDIO_BODY = REPO_ROOT / "apps" / "web" / "src" / "assets" / "body-studio-masculine.glb"


def _anny_to_studio(vertices: np.ndarray) -> np.ndarray:
    """Rotate Anny's Z-up coordinates into the Studio GLB's Y-up frame."""
    points = np.asarray(vertices, dtype=float)
    return np.column_stack((points[:, 0], points[:, 2], -points[:, 1]))


def _normalise(vertices: np.ndarray) -> np.ndarray:
    points = np.asarray(vertices, dtype=float)
    height = float(points[:, 1].max() - points[:, 1].min())
    if height <= 0:
        raise RuntimeError("Mesh has no height extent")
    return (points - points.mean(axis=0)) / height


def main() -> None:
    import anny

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=REPO_ROOT / "var" / "twin-studio-feasibility"
    )
    args = parser.parse_args()
    if not os.environ.get("ANNY_CACHE_DIR"):
        raise RuntimeError("ANNY_CACHE_DIR must point to a pre-provisioned local cache")
    args.output.mkdir(parents=True, exist_ok=True)

    studio = trimesh.load(STUDIO_BODY).geometry["body"]
    model = anny.Anny(topology="makehuman", local_changes="all")
    output = model(
        phenotype_kwargs={name: 0.5 for name in model.phenotype_labels},
        local_changes_kwargs={},
    )
    anny_vertices = _anny_to_studio(output["vertices"].detach().cpu().numpy()[0])
    anny_faces = model.faces.detach().cpu().numpy()

    direct = len(studio.vertices) == len(anny_vertices)
    report: dict[str, object] = {
        "studio_body": {"vertices": len(studio.vertices), "faces": len(studio.faces)},
        "anny_makehuman": {
            "vertices": len(anny_vertices),
            "faces": int(anny_faces.shape[0]),
        },
        "direct_correspondence": direct,
    }

    if direct:
        report["decision"] = "direct"
    else:
        tree = cKDTree(_normalise(anny_vertices))
        distances, _ = tree.query(_normalise(studio.vertices), k=1)
        mapping_error = {
            "mean_height_fraction": round(float(np.mean(distances)), 5),
            "max_height_fraction": round(float(np.max(distances)), 5),
        }
        report["transfer_mapping"] = mapping_error
        report["decision"] = "transfer_morphs"
        report["note"] = (
            "Keep MPFB-derived body, eyes, garments, hair and skin; map Anny morph "
            "deltas with transfer_morphs(). Candidate GLB needs local Blender and "
            "explicit visual approval before any asset replacement."
        )

    target = args.output / "feasibility.json"
    target.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
