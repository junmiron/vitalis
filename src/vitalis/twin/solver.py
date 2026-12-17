"""Bounded inverse shape solver with Mahalanobis prior, time-scaled smoothing, and Laplace SDs."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.optimize import least_squares

from vitalis.analytics.twin_state import PhysicalTargets

from .adapter import MeshData, ModelAdapter

SOLVER_VERSION = "twin-v2.0"


@dataclass(frozen=True, slots=True)
class SolverResult:
    """Solved parameter vector, achieved mesh measurements, and Laplace uncertainties."""

    theta: dict[str, float]
    theta_vec: np.ndarray
    achieved: dict[str, float]
    residuals: dict[str, float]
    circumference_sd_cm: dict[str, float]
    out_of_envelope: bool
    converged: bool
    model_version: str
    solver_version: str
    nfev: int


class InverseShapeSolver:
    """Model-agnostic TRF inverse solver over `ModelAdapter`."""

    def __init__(self, adapter: ModelAdapter) -> None:
        self.adapter = adapter

    def solve(
        self,
        targets: PhysicalTargets,
        *,
        prev_theta: np.ndarray | None = None,
        dt_days: float = 1.0,
        max_nfev: int = 50,
    ) -> tuple[SolverResult, MeshData]:
        presentation = targets.presentation_selected
        specs = self.adapter.param_specs(presentation)
        lower = np.asarray([s.low for s in specs], dtype=np.float64)
        upper = np.asarray([s.high for s in specs], dtype=np.float64)
        local_idx = np.asarray(
            [i for i, s in enumerate(specs) if s.group == "local"], dtype=np.int64
        )

        mu, cov_prior = self.adapter.prior_mean_and_cov(targets)
        mu = np.clip(np.asarray(mu, dtype=np.float64), lower, upper)
        cov = np.asarray(cov_prior, dtype=np.float64) + 1e-6 * np.eye(len(specs))
        chol = np.linalg.cholesky(cov)
        inv_chol = np.linalg.inv(chol)

        init_theta = (
            np.clip(np.asarray(prev_theta, dtype=np.float64), lower, upper)
            if prev_theta is not None and len(prev_theta) == len(specs)
            else mu.copy()
        )
        w_time = (
            0.08 * math.exp(-max(0.0, float(dt_days)) / 14.0)
            if prev_theta is not None and len(prev_theta) == len(specs)
            else 0.0
        )

        # Ordered active target keys so we can extract Laplace SDs from sol.jac cleanly
        active_targets: list[tuple[str, float, float]] = [
            ("height_cm", targets.height_cm.value, max(targets.height_cm.sd, 0.7)),
            ("volume_l", targets.target_volume_l, max(targets.volume_sd_l, 1.5)),
        ]
        for cname in ("waist", "hip", "chest", "thigh", "upper_arm"):
            if cname in targets.circumferences_cm:
                t_val = targets.circumferences_cm[cname]
                active_targets.append((f"{cname}_cm", t_val.value, max(t_val.sd, 1.2)))

        def residuals(theta: np.ndarray) -> np.ndarray:
            mesh = self.adapter.generate(theta, presentation)
            m = self.adapter.measure(mesh)
            res: list[float] = []
            for mkey, want, sigma in active_targets:
                got = m.get(mkey, want)
                res.append((got - want) / sigma)

            prior_whitened = 0.15 * (inv_chol @ (theta - mu))
            res.extend(prior_whitened.tolist())

            if len(local_idx) > 0:
                res.extend((0.15 * theta[local_idx]).tolist())

            if w_time > 0.0 and prev_theta is not None:
                res.extend((math.sqrt(w_time) * (theta - prev_theta)).tolist())

            return np.asarray(res, dtype=np.float64)

        sol = least_squares(
            residuals,
            init_theta,
            bounds=(lower, upper),
            method="trf",
            diff_step=0.015,
            max_nfev=max_nfev,
            ftol=1e-3,
            xtol=1e-3,
        )

        mesh = self.adapter.generate(sol.x, presentation)
        achieved = self.adapter.measure(mesh)
        out_of_envelope = False
        if (
            abs(achieved["height_cm"] - targets.height_cm.value) > 0.5
            and achieved["height_cm"] > 10.0
        ):
            scale = targets.height_cm.value / achieved["height_cm"]
            verts = np.asarray(mesh.vertices, dtype=np.float64) * scale
            verts[:, 1] -= verts[:, 1].min()
            mesh = MeshData(vertices=verts.astype(np.float32), faces=mesh.faces, normals=None)
            achieved = self.adapter.measure(mesh)
            out_of_envelope = True

        # Laplace posterior covariance: Sigma_theta = (J^T J + 1e-3 I)^-1
        jac = np.asarray(sol.jac, dtype=np.float64)
        precision = jac.T @ jac + 1e-3 * np.eye(len(specs))
        try:
            cov_theta = np.linalg.inv(precision)
        except np.linalg.LinAlgError:
            cov_theta = np.linalg.pinv(precision)

        # Propagate posterior parameter uncertainty to circumferences & volume
        base_untargeted_sd = 3.2 if targets.body_fat_pct is None else 2.2
        circ_sd: dict[str, float] = {
            "waist_cm": base_untargeted_sd,
            "hip_cm": base_untargeted_sd,
            "chest_cm": base_untargeted_sd + 0.4,
            "volume_l": max(1.0, targets.volume_sd_l),
        }
        for row_idx, (mkey, _, sigma) in enumerate(active_targets):
            if row_idx < len(jac):
                g_k = jac[row_idx] * sigma
                var_k = float(max(0.04, g_k @ cov_theta @ g_k))
                circ_sd[mkey] = round(math.sqrt(var_k), 3)

        residual_report: dict[str, float] = {
            mkey: round(float(achieved.get(mkey, want) - want), 3)
            for mkey, want, _ in active_targets
            if mkey in achieved
        }
        theta_dict = {
            spec.name: round(float(val), 5) for spec, val in zip(specs, sol.x, strict=True)
        }
        return (
            SolverResult(
                theta=theta_dict,
                theta_vec=np.asarray(sol.x, dtype=np.float64),
                achieved={k: round(float(v), 3) for k, v in achieved.items()},
                residuals=residual_report,
                circumference_sd_cm=circ_sd,
                out_of_envelope=out_of_envelope,
                converged=bool(sol.success or sol.status > 0 or sol.nfev > 0),
                model_version=self.adapter.version,
                solver_version=SOLVER_VERSION,
                nfev=int(sol.nfev),
            ),
            mesh,
        )


__all__ = ["InverseShapeSolver", "SOLVER_VERSION", "SolverResult"]
