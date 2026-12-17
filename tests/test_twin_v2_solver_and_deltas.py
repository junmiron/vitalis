"""Tests for torso-isolated slicing, watertight volume, Int16 deltas, and TRF solver."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np

from vitalis.analytics.twin_estimator import (
    DailyRawMetrics,
    build_physical_targets,
    estimate_body_states,
)
from vitalis.twin.deltas import (
    compute_barycentric_attachment,
    compute_smooth_normals,
    decode_int16_delta,
    deform_attached_mesh,
    encode_int16_delta,
    read_glb_mesh,
    verify_vertex_alignment,
    write_minimal_glb,
)
from vitalis.twin.fallback_adapter import StudioMorphAdapter
from vitalis.twin.measurements import (
    central_torso_points,
    measure_body_yup,
    signed_volume_l,
    slice_mesh_plane,
)
from vitalis.twin.solver import InverseShapeSolver

REPO_ROOT = Path(__file__).resolve().parents[1]
ASSETS_DIR = REPO_ROOT / "apps" / "web" / "src" / "assets"


def _cylinder_mesh(
    radius: float, height: float, *, x_offset: float = 0.0, y_offset: float = 0.0, n_seg: int = 32
) -> tuple[np.ndarray, np.ndarray]:
    angles = np.linspace(0.0, 2.0 * np.pi, n_seg, endpoint=False)
    bottom = np.column_stack(
        [x_offset + radius * np.cos(angles), np.full(n_seg, y_offset), radius * np.sin(angles)]
    )
    top = np.column_stack(
        [
            x_offset + radius * np.cos(angles),
            np.full(n_seg, y_offset + height),
            radius * np.sin(angles),
        ]
    )
    b_center = np.array([[x_offset, y_offset, 0.0]])
    t_center = np.array([[x_offset, y_offset + height, 0.0]])
    verts = np.vstack([bottom, top, b_center, t_center])
    b_idx = 2 * n_seg
    t_idx = 2 * n_seg + 1
    faces: list[list[int]] = []
    for i in range(n_seg):
        j = (i + 1) % n_seg
        faces.append([i, j, n_seg + j])
        faces.append([i, n_seg + j, n_seg + i])
        faces.append([b_idx, j, i])
        faces.append([t_idx, n_seg + i, n_seg + j])
    return verts, np.asarray(faces, dtype=np.int64)


def test_torso_isolation_ignores_side_arms_and_watertight_volume() -> None:
    """Adding flanking arm cylinders must NOT inflate the central torso circumference."""
    torso_v, torso_f = _cylinder_mesh(0.16, 1.0, x_offset=0.0)
    arm_l_v, arm_l_f = _cylinder_mesh(0.05, 0.8, x_offset=0.25, y_offset=0.1)
    arm_r_v, arm_r_f = _cylinder_mesh(0.05, 0.8, x_offset=-0.25, y_offset=0.1)

    combined_v = np.vstack([torso_v, arm_l_v, arm_r_v])
    combined_f = np.vstack([torso_f, arm_l_f + len(torso_v), arm_r_f + len(torso_v) + len(arm_l_v)])

    segs = slice_mesh_plane(
        combined_v, combined_f, np.array([0.0, 0.5, 0.0]), np.array([0.0, 1.0, 0.0])
    )
    pts = central_torso_points(segs)
    from vitalis.twin.measurements import hull_perimeter_2d

    perim = hull_perimeter_2d(pts)
    expected = 2.0 * np.pi * 0.16
    assert abs(perim - expected) < 0.015

    # Watertight volume of torso cylinder alone (r=0.16, h=1.0) = pi * 0.16^2 * 1000 L = 80.42 L
    vol_l = signed_volume_l(torso_v, torso_f, close_boundaries=True)
    assert abs(vol_l - (np.pi * 0.16**2 * 1000.0)) < 1.5


def test_smooth_normals_int16_deltas_and_barycentric_garment_attachment(tmp_path: Path) -> None:
    verts, faces = _cylinder_mesh(0.15, 1.0)
    normals = compute_smooth_normals(verts, faces)
    assert normals.shape == verts.shape
    assert np.allclose(np.linalg.norm(normals, axis=1), 1.0, atol=1e-4)

    glb_path = tmp_path / "base.glb"
    write_minimal_glb(verts, faces, glb_path, normals=normals)
    reloaded_v, reloaded_f, _ = read_glb_mesh(glb_path, mesh_name="body")
    perm, max_err = verify_vertex_alignment(verts, reloaded_v)
    assert len(perm) == len(verts)
    assert max_err < 1e-5
    assert len(reloaded_f) == len(faces)

    deformed = verts.copy()
    deformed[:, 0] *= 1.15
    deformed[:, 2] *= 1.10
    raw, scale = encode_int16_delta(deformed, verts)
    recovered = verts + decode_int16_delta(raw, scale, len(verts))
    assert float(np.abs(recovered - deformed).max()) < 1e-4

    # Barycentric garment attachment follows body expansion cleanly
    garment_verts = verts[:16] * np.array([1.05, 1.0, 1.05])
    att = compute_barycentric_attachment(verts, faces, garment_verts)
    moved_garment = deform_attached_mesh(deformed, att)
    assert float(moved_garment[:, 0].max()) > float(garment_verts[:, 0].max())


def test_studio_morph_adapter_inverse_solver_and_out_of_envelope(tmp_path: Path) -> None:
    adapter = StudioMorphAdapter(ASSETS_DIR)
    base_manifest = adapter.export_base_glb("masculine", tmp_path / "base-m.glb")
    assert base_manifest.vertex_count > 5000
    assert base_manifest.alignment_max_err_m < 1e-4

    solver = InverseShapeSolver(adapter)
    heavy = estimate_body_states(
        [
            DailyRawMetrics(
                day=date(2026, 1, 15),
                source_system="synthetic",
                weight_kg=98.0,
                height_cm=178.0,
                body_fat_pct=30.0,
                circumferences_cm={"waist": 103.0, "hip": 106.0},
            )
        ],
        presentation="masculine",
        age_years=35.0,
    )[0]
    slim = estimate_body_states(
        [
            DailyRawMetrics(
                day=date(2026, 6, 15),
                source_system="synthetic",
                weight_kg=74.0,
                height_cm=178.0,
                body_fat_pct=14.0,
                circumferences_cm={"waist": 80.0, "hip": 94.0},
            )
        ],
        presentation="masculine",
        age_years=35.0,
    )[0]

    res_heavy, mesh_heavy = solver.solve(build_physical_targets(heavy), max_nfev=24)
    res_slim, mesh_slim = solver.solve(
        build_physical_targets(slim), prev_theta=res_heavy.theta_vec, dt_days=150.0, max_nfev=24
    )

    assert res_heavy.converged and res_slim.converged
    assert res_heavy.achieved["waist_cm"] > res_slim.achieved["waist_cm"] + 5.0
    assert res_heavy.achieved["volume_l"] > res_slim.achieved["volume_l"] + 10.0
    assert "waist_cm" in res_heavy.circumference_sd_cm
    assert measure_body_yup(mesh_heavy.vertices, mesh_heavy.faces)["height_cm"] > 170.0
    assert measure_body_yup(mesh_slim.vertices, mesh_slim.faces)["height_cm"] > 170.0

    # Extreme height triggers out_of_envelope uniform scaling
    tall = estimate_body_states(
        [
            DailyRawMetrics(
                day=date(2026, 6, 15), weight_kg=95.0, height_cm=235.0, body_fat_pct=15.0
            )
        ],
        presentation="masculine",
        age_years=30.0,
    )[0]
    res_tall, _ = solver.solve(build_physical_targets(tall), max_nfev=12)
    assert res_tall.out_of_envelope is True
    assert abs(res_tall.achieved["height_cm"] - 235.0) < 1.0

    # High-muscle athletic state must preserve positive muscle_global
    athletic = estimate_body_states(
        [
            DailyRawMetrics(
                day=date(2026, 7, 1),
                source_system="synthetic",
                weight_kg=82.0,
                height_cm=178.0,
                body_fat_pct=15.0,
                skeletal_muscle_kg=42.0,
                circumferences_cm={"waist": 82.0},
            )
        ],
        presentation="masculine",
        age_years=30.0,
    )[0]
    res_ath, _ = solver.solve(build_physical_targets(athletic), max_nfev=24)
    assert res_ath.theta["muscle_global"] > 0.2
