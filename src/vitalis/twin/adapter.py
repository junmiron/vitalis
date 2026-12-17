"""Model-agnostic body adapter interface for the Digital Twin v2 engine."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol, runtime_checkable

import numpy as np

from vitalis.analytics.twin_state import PhysicalTargets


@dataclass(frozen=True, slots=True)
class ParamSpec:
    """Single optimizable model parameter with box bounds."""

    name: str
    low: float
    high: float
    default: float
    group: Literal["phenotype", "local"]


@dataclass(frozen=True, slots=True)
class MeshData:
    """Triangulated mesh in glTF Y-up meters (feet grounded at y=0)."""

    vertices: np.ndarray  # (N, 3) float32/float64
    faces: np.ndarray  # (F, 3) int64
    normals: np.ndarray | None = None  # (N, 3) float32


@dataclass(frozen=True, slots=True)
class BaseMeshManifest:
    """Metadata emitted when exporting a canonical Base GLB."""

    presentation: str
    model_version: str
    vertex_count: int
    triangle_count: int
    alignment_max_err_m: float
    glb_path: Path


@runtime_checkable
class ModelAdapter(Protocol):
    """Contract isolating all body-model specifics from estimation and solving."""

    name: str
    version: str

    def param_specs(self, presentation: str) -> list[ParamSpec]: ...

    def prior_mean_and_cov(self, targets: PhysicalTargets) -> tuple[np.ndarray, np.ndarray]: ...

    def generate(self, theta: np.ndarray, presentation: str) -> MeshData: ...

    def measure(self, mesh: MeshData) -> dict[str, float]: ...

    def export_base_glb(self, presentation: str, out_path: Path) -> BaseMeshManifest: ...


__all__ = [
    "BaseMeshManifest",
    "MeshData",
    "ModelAdapter",
    "ParamSpec",
]
