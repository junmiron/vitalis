"""Model-neutral mesh measurement definitions for offline body-model fitting."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import trimesh
from trimesh.intersections import mesh_plane


@dataclass(frozen=True)
class MeasurementSpec:
    """A horizontal plane cut at a fraction of the mesh height."""

    name: str
    height_fraction: float


DEFAULT_SPECS = (
    MeasurementSpec("waist", 0.58),
    MeasurementSpec("hip", 0.52),
    MeasurementSpec("chest", 0.67),
    MeasurementSpec("thigh", 0.35),
    MeasurementSpec("upperarm", 0.63),
)


def hull_perimeter(points: np.ndarray) -> float:
    """Perimeter of the convex hull of a 2D point set."""
    ordered = sorted({(float(x), float(y)) for x, y in points})
    if len(ordered) < 3:
        return 0.0

    def cross(o, a, b) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[tuple[float, float]] = []
    for point in ordered:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], point) <= 0:
            lower.pop()
        lower.append(point)
    upper: list[tuple[float, float]] = []
    for point in reversed(ordered):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], point) <= 0:
            upper.pop()
        upper.append(point)
    hull = np.asarray(lower[:-1] + upper[:-1])
    return float(np.sum(np.linalg.norm(np.roll(hull, -1, axis=0) - hull, axis=1)))


def circumference(mesh: trimesh.Trimesh, height_fraction: float) -> float:
    bounds = mesh.bounds
    height = bounds[1][2] - bounds[0][2]
    z = bounds[0][2] + height_fraction * height
    segments = mesh_plane(
        mesh, plane_normal=np.array([0.0, 0.0, 1.0]), plane_origin=np.array([0.0, 0.0, z])
    )
    points = np.asarray(segments, dtype=float).reshape(-1, 3)
    points = points[np.abs(points[:, 0]) < 0.30]
    if len(points) < 3:
        return 0.0
    return hull_perimeter(points[:, :2])


def measure_mesh(mesh: trimesh.Trimesh, specs=DEFAULT_SPECS) -> dict[str, float]:
    """Return circumference measurements in metres for each plane definition."""
    return {spec.name: circumference(mesh, spec.height_fraction) for spec in specs}


def mesh_volume_m3(mesh: trimesh.Trimesh) -> float:
    return abs(float(mesh.volume))
