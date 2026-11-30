"""Shared guards for locally provisioned, non-distributable body models."""

from __future__ import annotations

import os
from pathlib import Path

from .base import as_mesh
from .fit import fit_coordinates
from .measurements import DEFAULT_SPECS, measure_mesh, mesh_volume_m3
from .targets import BodyTargets


class LocalModelError(RuntimeError):
    """Raised when a licensed model is not provisioned locally."""


def require_local_model(model: str, path_var: str) -> Path:
    """Require explicit local files and licence acknowledgement; no download."""
    if os.environ.get("VITALIS_MODEL_LICENSE_ACK") != "1":
        raise LocalModelError(f"{model}: set VITALIS_MODEL_LICENSE_ACK=1 after accepting its terms")
    raw = os.environ.get(path_var)
    if not raw:
        raise LocalModelError(f"{model}: set {path_var} to a locally downloaded model directory")
    path = Path(raw).expanduser()
    if not path.is_dir():
        raise LocalModelError(f"{model}: {path_var} is not a directory: {path}")
    return path


def fit_beta_vector(
    targets: BodyTargets,
    generate: object,
    *,
    count: int = 10,
) -> dict[str, float]:
    """Fit a small PCA beta vector against neutral targets."""
    initial = {f"beta_{i}": 0.0 for i in range(count)}
    bounds = {name: (-2.0, 2.0) for name in initial}

    def evaluate(params: dict[str, float]) -> float:
        vertices, faces = generate(params)  # type: ignore[operator]
        mesh = as_mesh(vertices, faces)
        measured = measure_mesh(mesh)
        loss = 0.0
        for spec in DEFAULT_SPECS:
            want_cm = targets.circumferences_cm.get(spec.name)
            if want_cm is not None:
                loss += ((measured[spec.name] * 100.0 - want_cm) / 2.0) ** 2
        volume = mesh_volume_m3(mesh)
        loss += ((volume - targets.volume_m3) / max(targets.volume_m3, 1e-6) * 3.0) ** 2
        return loss

    return fit_coordinates(evaluate, initial, bounds, iterations=4, start_step=0.4)
