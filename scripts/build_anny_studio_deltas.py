"""Build Anny-derived morph deltas on the committed Studio body topology.

Offline and build-time only. Requires a pre-provisioned Anny cache via
``ANNY_CACHE_DIR``. Output is written under ``var/`` and is never committed;
it is consumed by ``scripts/build_anny_studio_candidate.py`` inside Blender.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from pathlib import Path

import numpy as np
import trimesh
from scipy.spatial import cKDTree

REPO_ROOT = Path(__file__).resolve().parents[1]
STUDIO_BODY = REPO_ROOT / "apps" / "web" / "src" / "assets" / "body-studio-masculine.glb"
_BODY_MODEL_PATH = REPO_ROOT / "src" / "vitalis" / "analytics" / "body_model.py"
_SPEC = importlib.util.spec_from_file_location("vitalis_body_model", _BODY_MODEL_PATH)
if _SPEC is None or _SPEC.loader is None:
    raise RuntimeError(f"Cannot load morph names from {_BODY_MODEL_PATH}")
_BODY_MODEL = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _BODY_MODEL
_SPEC.loader.exec_module(_BODY_MODEL)
ALL_MORPH_NAMES = _BODY_MODEL.ALL_MORPH_NAMES

# Each entry maps a shared morph name to Anny semantic overrides. Values of 1.0
# mean the local change or phenotype slider is pushed to its high end.
MORPH_CONTROLS: dict[str, dict[str, float | str]] = {
    "fat_global": {"phenotype:weight": 1.0, "phenotype:muscle": 0.2},
    "muscle_global": {"phenotype:muscle": 1.0},
    "muscle_chest": {"torso-muscle-pectoral-incr": 1.0},
    "muscle_arm_l": {"l-upperarm-muscle-incr": 1.0, "l-upperarm-shoulder-muscle-incr": 1.0},
    "muscle_arm_r": {"r-upperarm-muscle-incr": 1.0, "r-upperarm-shoulder-muscle-incr": 1.0},
    "muscle_thigh_l": {"l-upperleg-muscle-incr": 1.0},
    "muscle_thigh_r": {"r-upperleg-muscle-incr": 1.0},
    "waist_taper": {"stomach-tone-incr": 1.0},
}


def _to_studio_frame(vertices: np.ndarray) -> np.ndarray:
    """Anny is Z-up; the committed Studio GLB is Y-up."""
    return np.column_stack((vertices[:, 0], vertices[:, 2], -vertices[:, 1]))


def _normalise(vertices: np.ndarray) -> np.ndarray:
    height = float(vertices[:, 1].max() - vertices[:, 1].min())
    return (vertices - vertices.mean(axis=0)) / height


def _phenotype(model, gender: float, overrides: dict[str, float | str]) -> dict[str, float]:
    values = {name: 0.5 for name in model.phenotype_labels}
    values["gender"] = gender
    for name, value in overrides.items():
        if name.startswith("phenotype:"):
            values[name.split(":", 1)[1]] = float(value)
    return values


def _local_changes(overrides: dict[str, float | str]) -> dict[str, float]:
    return {
        name: float(value)
        for name, value in overrides.items()
        if not name.startswith("phenotype:") and name in set(_LOCAL_NAMES)
    }


_LOCAL_NAMES: set[str] = set()
MASKED_FAT = frozenset(
    {
        "fat_abdomen",
        "fat_trunk",
        "fat_arm_l",
        "fat_arm_r",
        "fat_thigh_l",
        "fat_thigh_r",
    }
)


def _smoothstep(low: float, high: float, values: np.ndarray) -> np.ndarray:
    scaled = np.clip((values - low) / (high - low), 0.0, 1.0)
    return scaled * scaled * (3.0 - 2.0 * scaled)


def _region_mask(name: str, vertices: np.ndarray) -> np.ndarray:
    """Smooth anatomical mask in the glTF Y-up frame, used on the global fat response."""
    height = (vertices[:, 1] - vertices[:, 1].min()) / np.ptp(vertices[:, 1])
    width = np.abs(vertices[:, 0]) / max(float(np.abs(vertices[:, 0]).max()), 1e-6)
    left = _smoothstep(0.10, 0.30, -vertices[:, 0])
    right = _smoothstep(0.10, 0.30, vertices[:, 0])
    limb = _smoothstep(0.30, 0.55, width)
    front = _smoothstep(-0.04, 0.06, vertices[:, 2])
    if name == "fat_abdomen":
        band = np.exp(-0.5 * ((height - 0.55) / 0.11) ** 2)
        return band * (1.0 - limb) * front
    if name == "fat_trunk":
        band = np.exp(-0.5 * ((height - 0.68) / 0.19) ** 2)
        return band * (1.0 - 0.8 * limb)
    if name in ("fat_arm_l", "fat_arm_r"):
        band = np.exp(-0.5 * ((height - 0.72) / 0.20) ** 2)
        return band * limb * (left if name.endswith("_l") else right)
    band = np.exp(-0.5 * ((height - 0.28) / 0.14) ** 2)
    return band * (left if name.endswith("_l") else right)


def main() -> None:
    import anny

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=REPO_ROOT / "var" / "anny-studio-deltas")
    args = parser.parse_args()
    if not os.environ.get("ANNY_CACHE_DIR"):
        raise RuntimeError("ANNY_CACHE_DIR must point to a pre-provisioned local cache")
    args.output.mkdir(parents=True, exist_ok=True)

    studio = trimesh.load(STUDIO_BODY).geometry["body"].vertices
    model = anny.Anny(topology="makehuman", local_changes="all")
    _LOCAL_NAMES.update(model.local_change_labels)

    def generate(gender: float, overrides: dict[str, float | str]) -> np.ndarray:
        output = model(
            phenotype_kwargs=_phenotype(model, gender, overrides),
            local_changes_kwargs=_local_changes(overrides),
        )
        return _to_studio_frame(output["vertices"].detach().cpu().numpy()[0])

    metadata: dict[str, object] = {
        "studio_vertices": int(len(studio)),
        "morph_names": list(ALL_MORPH_NAMES),
        "presentations": {},
    }
    for presentation, gender in (("masculine", 0.0), ("feminine", 1.0)):
        neutral = generate(gender, {})
        height_ratio = float(
            (studio[:, 1].max() - studio[:, 1].min()) / (neutral[:, 1].max() - neutral[:, 1].min())
        )
        tree = cKDTree(_normalise(neutral))
        distances, indices = tree.query(_normalise(studio), k=3)
        weights = 1.0 / np.maximum(distances, 1e-5)
        weights /= weights.sum(axis=1, keepdims=True)
        target_dir = args.output / presentation
        target_dir.mkdir(parents=True, exist_ok=True)
        fat_delta = generate(gender, {"phenotype:weight": 1.0, "phenotype:muscle": 0.2}) - neutral
        for name in ALL_MORPH_NAMES:
            if name in MASKED_FAT:
                delta = fat_delta * _region_mask(name, neutral)[:, None]
            else:
                delta = generate(gender, MORPH_CONTROLS[name]) - neutral
            mapped = np.einsum("ij,ijk->ik", weights, delta[indices]) * height_ratio
            np.save(target_dir / f"{name}.npy", mapped.astype(np.float32))
        metadata["presentations"][presentation] = {
            "height_ratio": round(height_ratio, 5),
            "mapping_mean_height_fraction": round(float(distances[:, 0].mean()), 5),
            "mapping_max_height_fraction": round(float(distances[:, 0].max()), 5),
        }

    (args.output / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(json.dumps(metadata, indent=2))


if __name__ == "__main__":
    main()
