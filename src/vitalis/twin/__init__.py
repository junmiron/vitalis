"""Digital Twin v2 body-shape engine (model-agnostic solver + Base GLB + Int16 deltas)."""

from .adapter import BaseMeshManifest, MeshData, ModelAdapter, ParamSpec
from .anny_adapter import AnnyModelAdapter, anny_available
from .deltas import (
    BarycentricAttachment,
    compute_barycentric_attachment,
    compute_smooth_normals,
    decode_int16_delta,
    deform_attached_mesh,
    encode_int16_delta,
    read_glb_mesh,
    verify_vertex_alignment,
    write_minimal_glb,
)
from .fallback_adapter import StudioMorphAdapter
from .measurements import (
    central_torso_points,
    close_open_boundary_loops,
    hull_perimeter_2d,
    measure_body_yup,
    measure_limb_circumference,
    signed_volume_l,
    slice_mesh_plane,
)
from .service import TwinEngineService
from .solver import SOLVER_VERSION, CalibratedModelAdapter, InverseShapeSolver, SolverResult

__all__ = [
    "AnnyModelAdapter",
    "BaseMeshManifest",
    "BarycentricAttachment",
    "CalibratedModelAdapter",
    "InverseShapeSolver",
    "MeshData",
    "ModelAdapter",
    "ParamSpec",
    "SOLVER_VERSION",
    "SolverResult",
    "StudioMorphAdapter",
    "TwinEngineService",
    "anny_available",
    "central_torso_points",
    "close_open_boundary_loops",
    "compute_barycentric_attachment",
    "compute_smooth_normals",
    "decode_int16_delta",
    "deform_attached_mesh",
    "encode_int16_delta",
    "hull_perimeter_2d",
    "measure_body_yup",
    "measure_limb_circumference",
    "read_glb_mesh",
    "signed_volume_l",
    "slice_mesh_plane",
    "verify_vertex_alignment",
    "write_minimal_glb",
]
