"""Zero-PyTorch pure-NumPy StudioMorphAdapter wrapping committed Studio GLBs."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from vitalis.analytics.twin_state import PhysicalTargets

from .adapter import BaseMeshManifest, MeshData, ParamSpec
from .deltas import (
    compute_smooth_normals,
    read_glb_mesh,
    verify_vertex_alignment,
    write_minimal_glb,
)
from .measurements import extract_boundary_loops, measure_body_yup

# Active macro/regional basis exposed to the TRF inverse solver on Studio topology.
_PARAM_DEFS: tuple[tuple[str, float, float, float, str], ...] = (
    ("height_scale", 0.78, 1.25, 1.0, "phenotype"),
    ("fat_global", -1.0, 1.0, 0.0, "phenotype"),
    ("fat_torso", -1.0, 1.0, 0.0, "phenotype"),
    ("fat_limbs", -1.0, 1.0, 0.0, "local"),
    ("muscle_global", -1.0, 1.0, 0.0, "phenotype"),
    ("muscle_limbs", -1.0, 1.0, 0.0, "local"),
    ("waist_taper", -1.0, 1.0, 0.0, "local"),
    ("hip_taper", -1.0, 1.0, 0.0, "local"),
)


class StudioMorphAdapter:
    """Pure-NumPy inverse-solvable adapter over committed `body-studio-<presentation>.glb`."""

    name = "studio_morph"
    version = "studio-morph-v2.1"

    def __init__(self, assets_dir: Path) -> None:
        self.assets_dir = Path(assets_dir)
        self._cache: dict[
            str,
            tuple[np.ndarray, np.ndarray, dict[str, np.ndarray], tuple[np.ndarray, ...]],
        ] = {}

    def _load_presentation(
        self, presentation: str
    ) -> tuple[np.ndarray, np.ndarray, dict[str, np.ndarray], tuple[np.ndarray, ...]]:
        if presentation in self._cache:
            return self._cache[presentation]
        studio_path = self.assets_dir / f"body-studio-{presentation}.glb"
        study_path = self.assets_dir / f"body-study-{presentation}.glb"
        target_path = studio_path if studio_path.is_file() else study_path
        if not target_path.is_file():
            raise FileNotFoundError(f"missing twin base asset for {presentation}: {target_path}")
        verts, faces, morphs = read_glb_mesh(target_path, mesh_name="body")
        verts = verts.astype(np.float64)
        verts[:, 1] -= verts[:, 1].min()
        loops = extract_boundary_loops(faces)
        self._cache[presentation] = (verts, faces, morphs, loops)
        return self._cache[presentation]

    def param_specs(self, presentation: str) -> list[ParamSpec]:
        return [
            ParamSpec(name=n, low=lo, high=hi, default=d, group=grp)  # type: ignore[arg-type]
            for n, lo, hi, d, grp in _PARAM_DEFS
        ]

    def prior_mean_and_cov(self, targets: PhysicalTargets) -> tuple[np.ndarray, np.ndarray]:
        base_verts, _, _, _ = self._load_presentation(targets.presentation_selected)
        base_h_cm = max(100.0, float(base_verts[:, 1].max() - base_verts[:, 1].min()) * 100.0)
        h_scale = max(0.80, min(1.20, targets.height_cm.value / base_h_cm))
        is_fem = targets.presentation_selected == "feminine"
        if targets.body_fat_pct is not None:
            ref_bf = 23.0 if is_fem else 17.0
            fat_shift = max(-0.85, min(0.85, (targets.body_fat_pct - ref_bf) / 14.0))
        else:
            fat_shift = max(-0.8, min(0.8, (targets.bmi - 23.0) / 10.0))

        m_ratio = targets.skeletal_muscle_ratio or (0.34 if is_fem else 0.40)
        ref_m = 0.34 if is_fem else 0.40
        m_shift = max(-0.5, min(0.85, (m_ratio - ref_m) / 0.12))

        mu = np.array(
            [
                h_scale,
                fat_shift * 0.65,
                fat_shift * 0.65,
                fat_shift * 0.55,
                m_shift,
                m_shift * 0.75,
                0.0,
                0.0,
            ],
            dtype=np.float64,
        )
        cov = np.diag([0.04, 0.14, 0.14, 0.05, 0.002, 0.004, 0.35, 0.30])
        cov[1, 2] = cov[2, 1] = 0.137
        cov[1, 3] = cov[3, 1] = 0.075
        cov[2, 3] = cov[3, 2] = 0.075
        cov[4, 5] = cov[5, 4] = 0.0022
        return mu, cov

    def generate(self, theta: np.ndarray, presentation: str) -> MeshData:
        base_verts, faces, morphs, _ = self._load_presentation(presentation)
        h_scale, fg, ft, fl, mg, ml, wt, ht = [float(x) for x in theta]

        weights: dict[str, float] = {
            "fat_global": fg,
            "fat_abdomen": ft,
            "fat_trunk": ft,
            "fat_arm_l": fl,
            "fat_arm_r": fl,
            "fat_thigh_l": fl,
            "fat_thigh_r": fl,
            "muscle_global": mg,
            "muscle_arm_l": ml,
            "muscle_arm_r": ml,
            "muscle_thigh_l": ml,
            "muscle_thigh_r": ml,
            "waist_taper": wt,
            "hip_taper": ht,
        }
        verts = base_verts.copy()
        for name, weight in weights.items():
            if abs(weight) > 1e-7 and name in morphs:
                verts += weight * morphs[name]
        verts *= h_scale
        verts[:, 1] -= verts[:, 1].min()
        return MeshData(vertices=verts.astype(np.float32), faces=faces)

    def measure(self, mesh: MeshData, *, keys: set[str] | None = None) -> dict[str, float]:
        loops = next((entry[3] for entry in self._cache.values() if entry[1] is mesh.faces), None)
        return measure_body_yup(mesh.vertices, mesh.faces, only_keys=keys, boundary_loops=loops)

    def export_base_glb(self, presentation: str, out_path: Path) -> BaseMeshManifest:
        base_verts, faces, _, _ = self._load_presentation(presentation)
        normals = compute_smooth_normals(base_verts, faces)
        write_minimal_glb(base_verts, faces, out_path, normals=normals, mesh_name="body")
        reloaded_v, _, _ = read_glb_mesh(out_path, mesh_name="body")
        _, max_err = verify_vertex_alignment(base_verts, reloaded_v, max_err_m=1e-4)
        return BaseMeshManifest(
            presentation=presentation,
            model_version=self.version,
            vertex_count=int(len(reloaded_v)),
            triangle_count=int(len(faces)),
            alignment_max_err_m=float(max_err),
            glb_path=out_path,
        )


__all__ = ["StudioMorphAdapter"]
