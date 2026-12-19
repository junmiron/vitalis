"""Optional Anny 0.6.2 body-model adapter (`vitalis[twin]` local extra)."""

from __future__ import annotations

import importlib.util
import os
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
from .measurements import (
    extract_boundary_loops,
    measure_body_yup,
    signed_volume_l,
)


def anny_available(anny_cache_dir: Path | None = None) -> bool:
    """Return True only when `anny` and a pre-provisioned cache directory exist locally."""
    if importlib.util.find_spec("anny") is None or importlib.util.find_spec("torch") is None:
        return False
    cache = anny_cache_dir or (
        Path(os.environ["ANNY_CACHE_DIR"]) if os.environ.get("ANNY_CACHE_DIR") else None
    )
    return not (cache is None or not cache.is_dir())


class AnnyModelAdapter:
    """ModelAdapter wrapping locally cached Anny 0.6.2 (`topology='makehuman'`)."""

    name = "anny"
    version = "anny-0.6.2-mh"

    def __init__(
        self,
        *,
        anny_cache_dir: Path | None = None,
        warp_cache_dir: Path | None = None,
    ) -> None:
        if anny_cache_dir is not None:
            os.environ["ANNY_CACHE_DIR"] = str(anny_cache_dir)
        if not os.environ.get("ANNY_CACHE_DIR"):
            raise RuntimeError("ANNY_CACHE_DIR must point to a pre-provisioned local cache")

        if warp_cache_dir is not None:
            warp_cache_dir.mkdir(parents=True, exist_ok=True)
            os.environ.setdefault("WARP_CACHE_PATH", str(warp_cache_dir))
        elif not os.environ.get("WARP_CACHE_PATH"):
            default_warp = Path(os.environ["ANNY_CACHE_DIR"]).parent / "warp-cache"
            default_warp.mkdir(parents=True, exist_ok=True)
            os.environ["WARP_CACHE_PATH"] = str(default_warp)

        import anny
        import torch

        self._torch = torch
        self._model = anny.Anny(topology="makehuman", local_changes="all")
        quads = self._model.faces.detach().cpu().numpy()
        tris = np.concatenate([quads[:, [0, 1, 2]], quads[:, [0, 2, 3]]], axis=0)
        self._used_idx = np.unique(tris)
        self._faces = np.searchsorted(self._used_idx, tris).astype(np.int64)
        self._local_labels = set(self._model.local_change_labels)

        # Ensure consistent outward winding using neutral masculine reference
        neutral = self._eval_raw(
            {
                "gender": 0.0,
                "age": 0.5,
                "muscle": 0.5,
                "weight": 0.5,
                "height": 0.5,
                "proportions": 0.5,
            },
            {},
        )
        a = neutral[self._faces[:, 0]]
        b = neutral[self._faces[:, 1]]
        c = neutral[self._faces[:, 2]]
        signed = float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)
        if signed < 0.0:
            self._faces = self._faces[:, [0, 2, 1]]
        self._boundary_loops = extract_boundary_loops(self._faces)

    def _eval_raw(self, phenotype: dict[str, float], local_changes: dict[str, float]) -> np.ndarray:
        full_pheno = {name: 0.5 for name in self._model.phenotype_labels}
        full_pheno.update(phenotype)
        filtered_local = {k: float(v) for k, v in local_changes.items() if k in self._local_labels}
        with self._torch.inference_mode():
            out = self._model(phenotype_kwargs=full_pheno, local_changes_kwargs=filtered_local)
            v_raw = out["vertices"].detach().cpu().numpy()[0][self._used_idx]
        v_up = np.column_stack((v_raw[:, 0], v_raw[:, 2], -v_raw[:, 1])).astype(np.float64)
        v_up[:, 1] -= v_up[:, 1].min()
        return v_up

    def param_specs(self, presentation: str) -> list[ParamSpec]:
        # Ethnicity sliders are explicitly frozen (never exposed to optimization).
        specs = [
            ParamSpec("weight", 0.0, 1.0, 0.5, "phenotype"),
            ParamSpec("muscle", 0.0, 1.0, 0.5, "phenotype"),
            ParamSpec("height", 0.0, 1.0, 0.5, "phenotype"),
            ParamSpec("proportions", 0.0, 1.0, 0.5, "phenotype"),
            ParamSpec("stomach-tone-incr", -1.0, 1.0, 0.0, "local"),
            ParamSpec("hip-scale-horiz-incr", -1.0, 1.0, 0.0, "local"),
        ]
        if presentation == "feminine" and "cupsize" in self._model.phenotype_labels:
            specs.append(ParamSpec("cupsize", 0.0, 1.0, 0.5, "phenotype"))
        return specs

    def prior_mean_and_cov(self, targets: PhysicalTargets) -> tuple[np.ndarray, np.ndarray]:
        specs = self.param_specs(targets.presentation_selected)
        bmi_norm = max(0.05, min(0.95, (targets.bmi - 15.0) / 17.0))
        h_norm = max(0.05, min(0.95, (targets.height_cm.value - 145.0) / 55.0))
        is_fem = targets.presentation_selected == "feminine"
        ref_bf = 23.0 if is_fem else 16.0
        ref_m = 0.36 if is_fem else 0.43
        raw_m = (
            targets.skeletal_muscle_ratio if targets.skeletal_muscle_ratio is not None else ref_m
        )
        m_ratio = max(0.25, min(0.54, raw_m))
        bf = (
            targets.body_fat_pct if targets.body_fat_pct is not None else (26.0 if is_fem else 20.0)
        )
        bmi_soft = max(0.0, (targets.bmi - 23.5) / 10.0)
        # Keep muscle smooth and below Anny's 0.5 cusp unless genuinely lean and muscular.
        muscle_norm = max(
            0.05,
            min(0.52, 0.40 - 0.018 * (bf - ref_bf) + 0.60 * (m_ratio - ref_m) - 0.30 * bmi_soft),
        )
        if targets.athletic_index is not None and targets.body_fat_pct is None:
            muscle_norm = max(0.05, min(0.52, muscle_norm + 0.08 * (targets.athletic_index - 0.5)))

        defaults = {
            "weight": bmi_norm,
            "muscle": muscle_norm,
            "height": h_norm,
            "proportions": 0.5,
            "stomach-tone-incr": 0.0,
            "hip-scale-horiz-incr": 0.0,
            "cupsize": 0.45,
        }
        mu = np.asarray([defaults[s.name] for s in specs], dtype=np.float64)
        n = len(specs)
        diag = [
            0.03 if s.name == "muscle" else (0.16 if s.group == "phenotype" else 0.25)
            for s in specs
        ]
        cov = np.diag(diag)
        if n > 3:
            cov[0, 3] = cov[3, 0] = -0.02
        return mu, cov

    def param_bounds_for_targets(self, targets: PhysicalTargets) -> tuple[np.ndarray, np.ndarray]:
        """Constrain unmeasured shape degrees of freedom to avoid implausible distortion."""
        specs = self.param_specs(targets.presentation_selected)
        lower = np.asarray([s.low for s in specs], dtype=np.float64)
        upper = np.asarray([s.high for s in specs], dtype=np.float64)
        names = {s.name: i for i, s in enumerate(specs)}
        if "hip" not in targets.circumferences_cm and "hip-scale-horiz-incr" in names:
            idx = names["hip-scale-horiz-incr"]
            lower[idx], upper[idx] = -0.20, 0.20
        if "waist" not in targets.circumferences_cm and "stomach-tone-incr" in names:
            idx = names["stomach-tone-incr"]
            lower[idx], upper[idx] = -0.25, 0.25
        if (
            "hip" not in targets.circumferences_cm
            and "chest" not in targets.circumferences_cm
            and "proportions" in names
        ):
            idx = names["proportions"]
            lower[idx], upper[idx] = 0.20, 0.80
        if "muscle" in names:
            is_fem = targets.presentation_selected == "feminine"
            bf = (
                targets.body_fat_pct
                if targets.body_fat_pct is not None
                else (26.0 if is_fem else 20.0)
            )
            ref_m = 0.36 if is_fem else 0.43
            m_ratio = (
                targets.skeletal_muscle_ratio
                if targets.skeletal_muscle_ratio is not None
                else ref_m
            )
            lean_bf = 20.0 if is_fem else 15.0
            extra = 0.0
            if bf < lean_bf and m_ratio > ref_m + 0.03:
                extra = min(0.14, 0.015 * (lean_bf - bf) + 0.8 * (m_ratio - ref_m - 0.03))
            m_idx = names["muscle"]
            upper[m_idx] = min(upper[m_idx], 0.46 + extra)
        return lower, upper

    def alternate_starts(
        self, targets: PhysicalTargets, current_theta: np.ndarray
    ) -> list[np.ndarray]:
        """Generate an escape start on the soft side of Anny's muscle=0.5 valley."""
        specs = self.param_specs(targets.presentation_selected)
        names = {s.name: i for i, s in enumerate(specs)}
        mu, _ = self.prior_mean_and_cov(targets)
        cand = mu.copy()
        w_idx = names.get("weight", 0)
        m_idx = names.get("muscle", 1)
        cand[w_idx] = max(0.65, float(mu[w_idx]))
        cand[m_idx] = 0.15
        for local_name in ("stomach-tone-incr", "hip-scale-horiz-incr"):
            if local_name in names:
                cand[names[local_name]] = 0.0
        _ = current_theta
        return [cand]

    def should_try_alternate(
        self,
        targets: PhysicalTargets,
        current_theta: np.ndarray,
        achieved: dict[str, float],
    ) -> bool:
        """Return True only when trapped near/above muscle=0.42 with volume shortfall."""
        specs = self.param_specs(targets.presentation_selected)
        names = {s.name: i for i, s in enumerate(specs)}
        m_val = float(current_theta[names.get("muscle", 1)])
        vol = float(achieved.get("volume_l", targets.target_volume_l))
        return bool(m_val >= 0.42 and vol < targets.target_volume_l - 2.5)

    def generate(self, theta: np.ndarray, presentation: str) -> MeshData:
        specs = self.param_specs(presentation)
        pheno: dict[str, float] = {
            "gender": 1.0 if presentation == "feminine" else 0.0,
            "age": 0.45,
        }
        local: dict[str, float] = {}
        for spec, val in zip(specs, theta, strict=True):
            if spec.group == "phenotype":
                pheno[spec.name] = float(val)
            else:
                local[spec.name] = float(val)
        verts = self._eval_raw(pheno, local)
        return MeshData(vertices=verts.astype(np.float32), faces=self._faces)

    def generate_batch(self, thetas: np.ndarray, presentation: str) -> list[MeshData]:
        """Evaluate a `(K, D)` batch of parameter vectors in one forward pass."""
        arr = np.asarray(thetas, dtype=np.float64)
        k_count = len(arr)
        if k_count == 0:
            return []
        specs = self.param_specs(presentation)
        torch = self._torch
        device = self._model.faces.device
        dtype = torch.float32
        full_pheno: dict[str, object] = {
            name: torch.full((k_count,), 0.5, dtype=dtype, device=device)
            for name in self._model.phenotype_labels
        }
        full_pheno["gender"] = torch.full(
            (k_count,), 1.0 if presentation == "feminine" else 0.0, dtype=dtype, device=device
        )
        full_pheno["age"] = torch.full((k_count,), 0.45, dtype=dtype, device=device)
        filtered_local: dict[str, object] = {}
        for idx, spec in enumerate(specs):
            col = torch.as_tensor(arr[:, idx], dtype=dtype, device=device)
            if spec.group == "phenotype":
                full_pheno[spec.name] = col
            elif spec.name in self._local_labels:
                filtered_local[spec.name] = col
        with torch.inference_mode():
            out = self._model(phenotype_kwargs=full_pheno, local_changes_kwargs=filtered_local)
            v_raw = out["vertices"].detach().cpu().numpy()[:, self._used_idx, :]
        v_up = np.stack((v_raw[..., 0], v_raw[..., 2], -v_raw[..., 1]), axis=-1).astype(np.float64)
        v_up[..., 1] -= v_up[..., 1].min(axis=1, keepdims=True)
        return [
            MeshData(vertices=v_up[k].astype(np.float32), faces=self._faces) for k in range(k_count)
        ]

    def measure(self, mesh: MeshData, *, keys: set[str] | None = None) -> dict[str, float]:
        loops = self._boundary_loops if mesh.faces is self._faces else None
        return measure_body_yup(mesh.vertices, mesh.faces, only_keys=keys, boundary_loops=loops)

    def export_base_glb(self, presentation: str, out_path: Path) -> BaseMeshManifest:
        specs = self.param_specs(presentation)
        base_theta = np.asarray([s.default for s in specs], dtype=np.float64)
        mesh = self.generate(base_theta, presentation)
        normals = compute_smooth_normals(mesh.vertices, mesh.faces)
        write_minimal_glb(mesh.vertices, mesh.faces, out_path, normals=normals, mesh_name="body")
        reloaded_v, _, _ = read_glb_mesh(out_path, mesh_name="body")
        _, max_err = verify_vertex_alignment(mesh.vertices, reloaded_v, max_err_m=1e-4)
        return BaseMeshManifest(
            presentation=presentation,
            model_version=self.version,
            vertex_count=int(len(reloaded_v)),
            triangle_count=int(len(mesh.faces)),
            alignment_max_err_m=float(max_err),
            glb_path=out_path,
        )


__all__ = ["AnnyModelAdapter", "anny_available", "signed_volume_l"]
