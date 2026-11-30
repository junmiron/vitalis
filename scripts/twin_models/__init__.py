"""Build-time body-model adapters; never imported by the running app."""

from .base import BodyModelAdapter
from .measurements import DEFAULT_SPECS, MeasurementSpec, measure_mesh, mesh_volume_m3

__all__ = [
    "BodyModelAdapter",
    "DEFAULT_SPECS",
    "MeasurementSpec",
    "measure_mesh",
    "mesh_volume_m3",
]
