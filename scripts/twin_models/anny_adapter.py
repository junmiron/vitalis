"""Anny body-model adapter for offline fitting and mesh generation."""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np

from .base import as_mesh
from .fit import fit_coordinates
from .measurements import DEFAULT_SPECS, measure_mesh, mesh_volume_m3
from .targets import BodyTargets


class AnnyAdapter:
    """Adapter over a locally cached Anny installation (Apache-2.0)."""

    name = "anny"

    def __init__(self, topology: str = "makehuman") -> None:
        if not os.environ.get("ANNY_CACHE_DIR"):
            raise RuntimeError("ANNY_CACHE_DIR must point to a pre-provisioned local cache")
        import anny

        self._model = anny.Anny(topology=topology, local_changes="all")
        self.topology = topology

    def _phenotype(self, params: dict[str, float]) -> dict[str, float]:
        return {name: params.get(name, 0.5) for name in self._model.phenotype_labels}

    def _local(self, params: dict[str, float]) -> dict[str, float]:
        return {"stomach-tone-incr": params.get("stomach-tone-incr", 0.5)}

    def fit(self, targets: BodyTargets) -> dict[str, float]:
        """Fit semantic sliders to neutral circumferences and volume."""
        initial = {
            "gender": 1.0 if targets.sex == "feminine" else 0.0,
            "age": _scale(targets.age_years or 30.0, 10.0, 90.0),
            "muscle": _ratio(targets.muscle_kg, targets.weight_kg, 0.30, 0.55),
            "weight": _ratio(targets.weight_kg, 90.0, 0.2, 0.8),
            "height": _scale(targets.height_cm, 140.0, 200.0),
            "proportions": 0.5,
            "stomach-tone-incr": 0.5,
        }
        bounds = {name: (0.0, 1.0) for name in initial}

        def evaluate(params: dict[str, float]) -> float:
            vertices, faces = self.generate(params)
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

        return fit_coordinates(evaluate, initial, bounds)

    def generate(self, params: dict[str, float]) -> tuple[np.ndarray, np.ndarray]:
        output = self._model(
            phenotype_kwargs=self._phenotype(params),
            local_changes_kwargs=self._local(params),
        )
        vertices = output["vertices"].detach().cpu().numpy()[0]
        faces = self._model.faces.detach().cpu().numpy()
        return vertices, faces

    def measure(self, vertices: np.ndarray, faces: np.ndarray) -> dict[str, float]:
        return measure_mesh(as_mesh(vertices, faces))

    def volume_m3(self, vertices: np.ndarray, faces: np.ndarray) -> float:
        return mesh_volume_m3(as_mesh(vertices, faces))


def _scale(value: float, low: float, high: float) -> float:
    return min(1.0, max(0.0, (value - low) / (high - low)))


def _ratio(value: float, scale: float, low: float, high: float) -> float:
    return min(1.0, max(0.0, (value / scale - low) / (high - low)))


def cache_dir() -> Path:
    return Path(os.environ["ANNY_CACHE_DIR"])
