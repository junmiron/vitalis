"""Optional SMPL-X adapter. Model files stay local and are never committed."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .base import as_mesh
from .measurements import measure_mesh, mesh_volume_m3
from .optional import fit_beta_vector, require_local_model
from .targets import BodyTargets


class SmplxAdapter:
    name = "smplx"

    def __init__(self) -> None:
        self.model_path: Path = require_local_model("smplx", "VITALIS_SMPLX_MODEL_PATH")
        self._gender = "female" if _female_requested() else "male"

    def _model(self, betas: np.ndarray):
        import smplx  # local, user-installed package; not vendored here

        return smplx.create(
            model_path=str(self.model_path),
            model_type="smplx",
            gender=self._gender,
            betas=betas,
            use_face_contour=False,
            ext="npz",
        )

    def fit(self, targets: BodyTargets) -> dict[str, float]:
        return fit_beta_vector(targets, self.generate)

    def generate(self, params: dict[str, float]) -> tuple[np.ndarray, np.ndarray]:
        betas = np.array([params.get(f"beta_{i}", 0.0) for i in range(10)], dtype=np.float32)
        output = self._model(betas)
        return output.vertices.detach().cpu().numpy()[0], np.asarray(self._model(betas).faces)

    def measure(self, vertices: np.ndarray, faces: np.ndarray) -> dict[str, float]:
        return measure_mesh(as_mesh(vertices, faces))

    def volume_m3(self, vertices: np.ndarray, faces: np.ndarray) -> float:
        return mesh_volume_m3(as_mesh(vertices, faces))


def _female_requested() -> bool:
    import os

    return os.environ.get("VITALIS_MODEL_GENDER", "male").lower() == "female"
