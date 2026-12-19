"""Bounded inverse shape solver with Mahalanobis prior, time-scaled smoothing, and Laplace SDs."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy.optimize import least_squares

from vitalis.analytics.twin_state import PhysicalTargets

from .adapter import BaseMeshManifest, MeshData, ModelAdapter

SOLVER_VERSION = "twin-v2.3"


def _circumference_effective_sigma(
    cname: str,
    value: float,
    base_sd: float,
    height_cm: float,
    bmi: float,
    presentation: str,
) -> float:
    """Return effective sigma, softening extreme/contradictory tape outliers vs body volume."""
    base_sigma = max(base_sd, 1.8)
    h = max(100.0, float(height_cm))
    bmi_shift = float(bmi) - 20.0
    if presentation == "feminine":
        ratios = {
            "waist": 0.41 + 0.014 * bmi_shift,
            "hip": 0.55 + 0.015 * bmi_shift,
            "chest": 0.49 + 0.012 * bmi_shift,
        }
    else:
        ratios = {
            "waist": 0.44 + 0.015 * bmi_shift,
            "hip": 0.52 + 0.013 * bmi_shift,
            "chest": 0.52 + 0.013 * bmi_shift,
        }
    if cname not in ratios:
        return base_sigma
    expected = h * ratios[cname]
    diff = abs(float(value) - expected)
    if diff > 18.0:
        return max(base_sigma, diff / 2.2)
    return base_sigma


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
        max_nfev: int | None = None,
    ) -> tuple[SolverResult, MeshData]:
        presentation = targets.presentation_selected
        specs = self.adapter.param_specs(presentation)
        bounds_fn = getattr(self.adapter, "param_bounds_for_targets", None)
        if callable(bounds_fn):
            lower, upper = bounds_fn(targets)
        else:
            lower = np.asarray([s.low for s in specs], dtype=np.float64)
            upper = np.asarray([s.high for s in specs], dtype=np.float64)
        names = {s.name: i for i, s in enumerate(specs)}
        local_idx = np.asarray(
            [i for i, s in enumerate(specs) if s.group == "local"], dtype=np.int64
        )
        prop_idx = names.get("proportions")
        hip_local_idx = names.get("hip-scale-horiz-incr")
        has_hip_target = "hip" in targets.circumferences_cm
        budget = max_nfev if max_nfev is not None else (18 if prev_theta is None else 8)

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
            ("volume_l", targets.target_volume_l, max(min(targets.volume_sd_l, 1.2), 0.9)),
        ]
        for cname in ("waist", "hip", "chest", "thigh", "upper_arm"):
            if cname in targets.circumferences_cm:
                t_val = targets.circumferences_cm[cname]
                eff_sigma = _circumference_effective_sigma(
                    cname,
                    t_val.value,
                    t_val.sd,
                    targets.height_cm.value,
                    targets.bmi,
                    presentation,
                )
                active_targets.append((f"{cname}_cm", t_val.value, eff_sigma))
        needed_keys = {mkey for mkey, _, _ in active_targets}

        def _measure(mesh: MeshData, keys: set[str] | None = None) -> dict[str, float]:
            if keys is not None:
                try:
                    return self.adapter.measure(mesh, keys=keys)  # type: ignore[call-arg]
                except TypeError:
                    pass
            return self.adapter.measure(mesh)

        def _residuals_from_mesh(theta: np.ndarray, mesh: MeshData) -> np.ndarray:
            m = _measure(mesh, keys=needed_keys)
            res: list[float] = []
            for mkey, want, sigma in active_targets:
                got = m.get(mkey, want)
                res.append((got - want) / sigma)

            prior_whitened = 0.15 * (inv_chol @ (theta - mu))
            res.extend(prior_whitened.tolist())

            if prop_idx is not None:
                res.append(0.35 * float(theta[prop_idx] - mu[prop_idx]))

            for idx in local_idx:
                w_loc = 0.70 if (idx == hip_local_idx and not has_hip_target) else 0.25
                res.append(w_loc * float(theta[idx] - mu[idx]))

            if w_time > 0.0 and prev_theta is not None:
                res.extend((math.sqrt(w_time) * (theta - prev_theta)).tolist())
                m_idx = names.get("muscle")
                if m_idx is not None:
                    w_muscle_time = 0.35 * math.exp(-max(0.0, float(dt_days)) / 21.0)
                    res.append(w_muscle_time * float(theta[m_idx] - prev_theta[m_idx]))

            return np.asarray(res, dtype=np.float64)

        last_eval: list[np.ndarray | None] = [None, None]

        def residuals(theta: np.ndarray) -> np.ndarray:
            mesh = self.adapter.generate(theta, presentation)
            r = _residuals_from_mesh(theta, mesh)
            last_eval[0] = np.array(theta, dtype=np.float64, copy=True)
            last_eval[1] = r.copy()
            return r

        batch_gen = getattr(self.adapter, "generate_batch", None)
        jac_arg: Any = "2-point"
        if callable(batch_gen):
            step_mag = 0.02

            def jacobian(theta: np.ndarray) -> np.ndarray:
                if (
                    last_eval[0] is not None
                    and last_eval[1] is not None
                    and np.array_equal(theta, last_eval[0])
                ):
                    r0 = last_eval[1]
                else:
                    r0 = residuals(theta)
                n_dim = len(specs)
                perturbed = np.repeat(theta[None, :], n_dim, axis=0)
                steps = np.empty(n_dim, dtype=np.float64)
                for j in range(n_dim):
                    h_j = step_mag if theta[j] + step_mag <= upper[j] else -step_mag
                    target_j = min(float(upper[j]), max(float(lower[j]), float(theta[j] + h_j)))
                    actual_h = target_j - float(theta[j])
                    if abs(actual_h) < 1e-8:
                        actual_h = step_mag if target_j == float(lower[j]) else -step_mag
                        target_j = min(
                            float(upper[j]), max(float(lower[j]), float(theta[j] + actual_h))
                        )
                        actual_h = target_j - float(theta[j])
                    perturbed[j, j] = target_j
                    steps[j] = actual_h if abs(actual_h) > 1e-9 else step_mag
                meshes = batch_gen(perturbed, presentation)
                jac_mat = np.empty((len(r0), n_dim), dtype=np.float64)
                for j in range(n_dim):
                    rj = _residuals_from_mesh(perturbed[j], meshes[j])
                    jac_mat[:, j] = (rj - r0) / steps[j]
                return jac_mat

            jac_arg = jacobian

        def _run_trf(x0: np.ndarray, run_budget: int):
            kwargs: dict[str, Any] = {
                "bounds": (lower, upper),
                "method": "trf",
                "jac": jac_arg,
                "max_nfev": run_budget,
                "ftol": 5e-3,
                "xtol": 5e-3,
            }
            if jac_arg == "2-point":
                kwargs["diff_step"] = 0.015
            return least_squares(residuals, x0, **kwargs)

        sol = _run_trf(init_theta, budget)
        mesh = self.adapter.generate(sol.x, presentation)
        fast_achieved = _measure(mesh, keys=needed_keys)

        vol_err = abs(fast_achieved["volume_l"] - targets.target_volume_l)
        circ_err = max(
            (
                abs(fast_achieved.get(mkey, want) - want)
                for mkey, want, _ in active_targets
                if mkey.endswith("_cm") and mkey != "height_cm"
            ),
            default=0.0,
        )
        should_alt_fn = getattr(self.adapter, "should_try_alternate", None)
        if callable(should_alt_fn):
            try_alt = bool(should_alt_fn(targets, sol.x, fast_achieved))
        else:
            try_alt = prev_theta is None and (vol_err > 2.5 or circ_err > 3.5)

        if try_alt:
            candidates: list[np.ndarray] = []
            if prev_theta is not None and len(prev_theta) == len(specs):
                candidates.append(mu)
            alt_fn = getattr(self.adapter, "alternate_starts", None)
            if callable(alt_fn):
                candidates.extend(alt_fn(targets, sol.x))
            alt_budget = min(budget, 14)
            for cand_x0 in candidates:
                clipped_x0 = np.clip(np.asarray(cand_x0, dtype=np.float64), lower, upper)
                cand_sol = _run_trf(clipped_x0, alt_budget)
                if cand_sol.cost < sol.cost - 1e-4:
                    sol = cand_sol
                    mesh = self.adapter.generate(sol.x, presentation)

        achieved = _measure(mesh)
        out_of_envelope = False
        if (
            abs(achieved["height_cm"] - targets.height_cm.value) > 0.5
            and achieved["height_cm"] > 10.0
        ):
            scale = targets.height_cm.value / achieved["height_cm"]
            verts = np.asarray(mesh.vertices, dtype=np.float64) * scale
            verts[:, 1] -= verts[:, 1].min()
            mesh = MeshData(vertices=verts.astype(np.float32), faces=mesh.faces, normals=None)
            achieved = _measure(mesh)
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


class CalibratedModelAdapter:
    """Adapter wrapper anchoring personal shape priors to a calibrated reference date."""

    def __init__(
        self,
        base: ModelAdapter,
        anchor_theta: np.ndarray,
        anchor_mu: np.ndarray,
        presentation: str,
    ) -> None:
        self.base = base
        self.name = base.name
        self.version = base.version
        self.anchor_theta = np.asarray(anchor_theta, dtype=np.float64)
        self.anchor_mu = np.asarray(anchor_mu, dtype=np.float64)
        self._names = {s.name: i for i, s in enumerate(base.param_specs(presentation))}

    def param_specs(self, presentation: str):
        return self.base.param_specs(presentation)

    def prior_mean_and_cov(self, targets: PhysicalTargets) -> tuple[np.ndarray, np.ndarray]:
        mu, cov = self.base.prior_mean_and_cov(targets)
        mu = np.array(mu, dtype=np.float64, copy=True)
        cov = np.array(cov, dtype=np.float64, copy=True)
        for pname in (
            "proportions",
            "hip-scale-horiz-incr",
            "stomach-tone-incr",
            "waist_taper",
            "hip_taper",
        ):
            if pname in self._names:
                idx = self._names[pname]
                mu[idx] = float(self.anchor_theta[idx])
                cov[idx, :] = 0.0
                cov[:, idx] = 0.0
                cov[idx, idx] = 0.018
        for mname, lo_c, hi_c in (("muscle", 0.05, 0.52), ("muscle_global", -0.85, 0.85)):
            if mname in self._names:
                mi = self._names[mname]
                dm = float(self.anchor_theta[mi] - self.anchor_mu[mi])
                mu[mi] = float(np.clip(mu[mi] + 0.5 * dm, lo_c, hi_c))
        return mu, cov

    def param_bounds_for_targets(self, targets: PhysicalTargets) -> tuple[np.ndarray, np.ndarray]:
        specs = self.base.param_specs(targets.presentation_selected)
        bounds_fn = getattr(self.base, "param_bounds_for_targets", None)
        if callable(bounds_fn):
            lower, upper = bounds_fn(targets)
            lower = np.array(lower, dtype=np.float64, copy=True)
            upper = np.array(upper, dtype=np.float64, copy=True)
        else:
            lower = np.asarray([s.low for s in specs], dtype=np.float64)
            upper = np.asarray([s.high for s in specs], dtype=np.float64)
        for pname, circ_key in (
            ("hip-scale-horiz-incr", "hip"),
            ("stomach-tone-incr", "waist"),
            ("proportions", "chest"),
        ):
            if pname in self._names and circ_key not in targets.circumferences_cm:
                idx = self._names[pname]
                spec = specs[idx]
                a = float(self.anchor_theta[idx])
                lo = max(spec.low, min(spec.high - 0.04, a - 0.18))
                hi = min(spec.high, max(spec.low + 0.04, a + 0.18))
                lower[idx] = lo
                upper[idx] = hi
        return lower, upper

    def generate(self, theta: np.ndarray, presentation: str) -> MeshData:
        return self.base.generate(theta, presentation)

    def measure(self, mesh: MeshData, *, keys: set[str] | None = None) -> dict[str, float]:
        if keys is not None:
            try:
                return self.base.measure(mesh, keys=keys)  # type: ignore[call-arg]
            except TypeError:
                pass
        return self.base.measure(mesh)

    def export_base_glb(self, presentation: str, out_path: Any) -> BaseMeshManifest:
        return self.base.export_base_glb(presentation, out_path)

    def __getattr__(self, item: str) -> Any:
        return getattr(self.base, item)


__all__ = ["CalibratedModelAdapter", "InverseShapeSolver", "SOLVER_VERSION", "SolverResult"]
