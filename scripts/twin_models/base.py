"""Offline adapter contract for swappable body models."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

import numpy as np
import trimesh

from .targets import BodyTargets


@runtime_checkable
class BodyModelAdapter(Protocol):
    """A build-time model adapter. Implementations never run in the app."""

    name: str

    def fit(self, targets: BodyTargets) -> dict[str, float]:
        """Return model parameters that approximate the neutral targets."""
        ...

    def generate(self, params: dict[str, float]) -> tuple[np.ndarray, np.ndarray]:
        """Return vertices and faces in the model's native topology."""
        ...

    def measure(self, vertices: np.ndarray, faces: np.ndarray) -> dict[str, float]:
        """Return model-neutral circumference measurements in metres."""
        ...

    def volume_m3(self, vertices: np.ndarray, faces: np.ndarray) -> float:
        """Return mesh volume in cubic metres."""
        ...


def as_mesh(vertices: np.ndarray, faces: np.ndarray) -> trimesh.Trimesh:
    return trimesh.Trimesh(vertices=np.asarray(vertices), faces=np.asarray(faces))
