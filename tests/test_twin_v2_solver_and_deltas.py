"""Tests for torso-isolated slicing, watertight volume, Int16 deltas, and TRF solver."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import numpy as np
import pytest

from vitalis.analytics.twin_estimator import (
    DailyRawMetrics,
    build_physical_targets,
    estimate_body_states,
)
from vitalis.twin.anny_adapter import AnnyModelAdapter, anny_available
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
    close_open_boundary_loops,
    extract_boundary_loops,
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


@pytest.mark.skipif(
    not anny_available(REPO_ROOT / "var" / "tools" / "anny-cache"),
    reason="local Anny cache unavailable",
)
def test_anny_solver_tracks_11kg_trajectory() -> None:
    adapter = AnnyModelAdapter(anny_cache_dir=REPO_ROOT / "var" / "tools" / "anny-cache")
    solver = InverseShapeSolver(adapter)
    days = [
        DailyRawMetrics(
            day=date(2026, 7, 25),
            source_system="synthetic",
            weight_kg=86.5,
            height_cm=175.0,
            body_fat_pct=27.8,
            skeletal_muscle_kg=34.5,
            water_kg=86.5 * 0.525,
            bone_kg=86.5 * 0.041,
            circumferences_cm={"waist": 98.5},
        ),
        DailyRawMetrics(
            day=date(2026, 11, 21),
            source_system="synthetic",
            weight_kg=75.5,
            height_cm=175.0,
            body_fat_pct=17.6,
            skeletal_muscle_kg=35.8,
            water_kg=75.5 * 0.580,
            bone_kg=75.5 * 0.041,
            circumferences_cm={"waist": 84.5},
        ),
    ]
    for presentation in ("masculine", "feminine"):
        states = estimate_body_states(
            days, presentation=presentation, age_years=37.0, use_filtered=False
        )
        res_heavy, mesh_heavy = solver.solve(build_physical_targets(states[0]))
        res_slim, mesh_slim = solver.solve(
            build_physical_targets(states[1]), prev_theta=res_heavy.theta_vec, dt_days=119.0
        )
        assert res_heavy.achieved["volume_l"] - res_slim.achieved["volume_l"] > 8.0, presentation
        assert res_heavy.achieved["waist_cm"] - res_slim.achieved["waist_cm"] > 8.0, presentation
        max_disp = float(np.linalg.norm(mesh_heavy.vertices - mesh_slim.vertices, axis=1).max())
        assert max_disp > 0.03, (presentation, max_disp)

    # Typical lean female without measured hip must keep realistic volume and uncrushed hips
    female_slim = estimate_body_states(
        [
            DailyRawMetrics(
                day=date(2026, 8, 1),
                source_system="synthetic",
                weight_kg=62.0,
                height_cm=165.0,
                body_fat_pct=22.0,
                skeletal_muscle_kg=25.5,
                water_kg=62.0 * 0.55,
                bone_kg=62.0 * 0.041,
                circumferences_cm={"waist": 74.0},
            )
        ],
        presentation="feminine",
        age_years=35.0,
        use_filtered=False,
    )[0]
    res_f, _ = solver.solve(build_physical_targets(female_slim))
    assert res_f.achieved["volume_l"] >= 57.5
    assert res_f.achieved["hip_cm"] >= 92.0
    assert abs(res_f.theta["hip-scale-horiz-incr"]) <= 0.21


def test_boundary_loop_caching_and_selective_measure() -> None:
    verts, faces = _cylinder_mesh(0.16, 1.0)
    # Remove top cap triangles to create an open boundary loop
    open_faces = faces[faces[:, 0] != (len(verts) - 1)]
    open_faces = open_faces[open_faces[:, 1] != (len(verts) - 1)]
    open_faces = open_faces[open_faces[:, 2] != (len(verts) - 1)]

    loops = extract_boundary_loops(open_faces)
    assert len(loops) == 1

    vol_uncached = signed_volume_l(verts, open_faces, close_boundaries=True)
    vol_cached = signed_volume_l(verts, open_faces, close_boundaries=True, boundary_loops=loops)
    capped_v, capped_f = close_open_boundary_loops(verts, open_faces, boundary_loops=loops)
    vol_explicit = signed_volume_l(capped_v, capped_f, close_boundaries=False)
    assert abs(vol_cached - vol_uncached) < 1e-6
    assert abs(vol_cached - vol_explicit) < 1e-6

    full = measure_body_yup(verts, open_faces, boundary_loops=loops)
    selective = measure_body_yup(
        verts, open_faces, only_keys={"height_cm", "volume_l", "waist_cm"}, boundary_loops=loops
    )
    assert set(selective) == {"height_cm", "volume_l", "waist_cm"}
    assert abs(selective["volume_l"] - full["volume_l"]) < 1e-6
    assert abs(selective["waist_cm"] - full["waist_cm"]) < 1e-6


@pytest.mark.skipif(
    not anny_available(REPO_ROOT / "var" / "tools" / "anny-cache"),
    reason="local Anny cache unavailable",
)
def test_anny_constant_muscle_no_jump_and_override_volume_guard() -> None:
    """Constant muscle trajectories must stay off the >0.55 cusp and resist extreme waist typos."""
    adapter = AnnyModelAdapter(anny_cache_dir=REPO_ROOT / "var" / "tools" / "anny-cache")
    solver = InverseShapeSolver(adapter)

    # 1. Repro of contradictory waist=54cm override + 57.4kg SMM on an 81kg male
    prev = None
    muscles_a: list[float] = []
    for day_offset, (w, bf) in enumerate([(80.9, 24.4), (81.2, 24.1), (80.6, 24.0)]):
        raw = DailyRawMetrics(
            day=date(2026, 10, 12 + day_offset * 5),
            source_system="renpho_csv",
            weight_kg=w,
            height_cm=173.0,
            body_fat_pct=bf,
            skeletal_muscle_kg=57.4,
            circumferences_cm={"waist": 54.0, "hip": 95.0, "chest": 88.0},
        )
        st = estimate_body_states(
            [raw], presentation="masculine", age_years=35.0, use_filtered=False
        )[0]
        tgt = build_physical_targets(st)
        res, _ = solver.solve(tgt, prev_theta=prev, dt_days=5.0)
        prev = res.theta_vec
        muscles_a.append(res.theta["muscle"])
        assert res.theta["muscle"] <= 0.48
        assert res.achieved["volume_l"] >= tgt.target_volume_l - 8.0
    assert all(abs(muscles_a[i] - muscles_a[i - 1]) < 0.12 for i in range(1, len(muscles_a)))

    # 2. Clean monotonic weight loss with constant 35kg SMM
    prev = None
    muscles_b: list[float] = []
    for i, (w, bf) in enumerate(
        [(78.0, 23.0), (76.0, 21.5), (74.0, 20.0), (72.0, 18.5), (70.0, 17.5), (67.0, 15.5)]
    ):
        raw = DailyRawMetrics(
            day=date(2026, 11, 1 + i * 3),
            source_system="renpho_csv",
            weight_kg=w,
            height_cm=175.0,
            body_fat_pct=bf,
            skeletal_muscle_kg=35.0,
        )
        st = estimate_body_states(
            [raw], presentation="masculine", age_years=35.0, use_filtered=False
        )[0]
        res, _ = solver.solve(build_physical_targets(st), prev_theta=prev, dt_days=3.0)
        prev = res.theta_vec
        muscles_b.append(res.theta["muscle"])
        assert res.theta["muscle"] <= 0.48
    assert all(abs(muscles_b[i] - muscles_b[i - 1]) < 0.12 for i in range(1, len(muscles_b)))


@pytest.mark.skipif(
    not anny_available(REPO_ROOT / "var" / "tools" / "anny-cache"),
    reason="local Anny cache unavailable",
)
def test_studio_and_anny_agree_on_heavy_and_lean_prototype_fixtures() -> None:
    """Studio and Twin v2 both read heavy at Day 0 (104kg) and lean at Day 8 (77kg)."""
    from vitalis.analytics.body_model import (
        TwinInput,
        build_point,
        load_twin_calibration,
        load_twin_shape_regression,
    )

    studio_adapter = StudioMorphAdapter(ASSETS_DIR)
    cal = load_twin_calibration(REPO_ROOT / "data" / "twin-calibration-studio-masculine.json")
    reg = load_twin_shape_regression(REPO_ROOT / "data" / "twin-shape-regression.json")
    base_v, faces, morph_deltas, loops = studio_adapter._load_presentation("masculine")

    anny_adapter = AnnyModelAdapter(anny_cache_dir=REPO_ROOT / "var" / "tools" / "anny-cache")
    solver = InverseShapeSolver(anny_adapter)

    specs = [
        (date(2026, 1, 15), 104.0, 33.0, 37.5, 109.0, 109.5, 113.0, "heavy"),
        (date(2026, 9, 15), 77.0, 14.0, 38.2, 81.0, 95.5, 99.0, "lean"),
    ]
    for day, w, bf, smm, waist, hip, chest, tag in specs:
        fat = w * bf / 100.0
        pt = build_point(
            TwinInput(
                day=day,
                height_cm=178.0,
                weight_kg=w,
                fat_mass_kg=fat,
                muscle_kg=smm,
                bmi=w / 1.78**2,
                body_fat_pct=bf,
                waist_cm=waist,
                hip_cm=hip,
                chest_cm=chest,
                sex="masculine",
                age_years=36.0,
            ),
            cal,
            reg,
            presentation="masculine",
        )
        sv = base_v.copy()
        for name, weight_val in pt.morphs.items():
            if name in morph_deltas:
                sv = sv + float(weight_val) * morph_deltas[name]
        sv *= 178.0 / cal.reference.height_cm
        sv[:, 1] -= sv[:, 1].min()
        st_meas = measure_body_yup(sv, faces, boundary_loops=loops)

        raw = DailyRawMetrics(
            day=day,
            source_system="synthetic",
            weight_kg=w,
            height_cm=178.0,
            body_fat_pct=bf,
            skeletal_muscle_kg=smm,
            circumferences_cm={"waist": waist, "hip": hip, "chest": chest},
        )
        st = estimate_body_states(
            [raw], presentation="masculine", age_years=36.0, use_filtered=False
        )[0]
        res, _ = solver.solve(build_physical_targets(st))

        if tag == "heavy":
            assert st_meas["volume_l"] > 90.0
            assert st_meas["waist_cm"] > 105.0
            assert res.achieved["volume_l"] > 90.0
            assert res.achieved["waist_cm"] > 105.0
        else:
            assert st_meas["waist_cm"] < 86.0
            assert res.achieved["waist_cm"] < 86.0
            assert res.theta["muscle"] <= 0.50


@pytest.mark.skipif(
    not anny_available(REPO_ROOT / "var" / "tools" / "anny-cache"),
    reason="local Anny cache unavailable",
)
def test_single_date_calibration_propagates_changes_to_other_dates(tmp_path: Path) -> None:
    """Calibrating Date X anchors personal proportions while earlier/later dates still evolve."""
    from datetime import UTC, datetime

    from vitalis.canonical import DuckDBStore, Observation, load_catalog
    from vitalis.twin import TwinEngineService

    store = DuckDBStore(tmp_path / "cal.duckdb")
    catalog = load_catalog(REPO_ROOT / "data" / "metrics-catalog.csv")
    store.sync_catalog(catalog)

    rows = [
        Observation(
            "weight.kg",
            datetime(2026, 7, 25, 9, tzinfo=UTC),
            86.5,
            "kg",
            source_system="renpho_csv",
        ),
        Observation(
            "height.cm",
            datetime(2026, 7, 25, 9, tzinfo=UTC),
            175.0,
            "cm",
            source_system="renpho_csv",
        ),
        Observation(
            "body.fat.pct",
            datetime(2026, 7, 25, 9, tzinfo=UTC),
            27.8,
            "%",
            source_system="renpho_csv",
        ),
        Observation(
            "body.muscle.kg",
            datetime(2026, 7, 25, 9, tzinfo=UTC),
            34.5,
            "kg",
            source_system="renpho_csv",
        ),
        Observation(
            "weight.kg",
            datetime(2026, 9, 20, 9, tzinfo=UTC),
            81.0,
            "kg",
            source_system="renpho_csv",
        ),
        Observation(
            "height.cm",
            datetime(2026, 9, 20, 9, tzinfo=UTC),
            175.0,
            "cm",
            source_system="renpho_csv",
        ),
        Observation(
            "body.fat.pct",
            datetime(2026, 9, 20, 9, tzinfo=UTC),
            22.7,
            "%",
            source_system="renpho_csv",
        ),
        Observation(
            "body.muscle.kg",
            datetime(2026, 9, 20, 9, tzinfo=UTC),
            35.2,
            "kg",
            source_system="renpho_csv",
        ),
        Observation(
            "weight.kg",
            datetime(2026, 11, 21, 9, tzinfo=UTC),
            75.5,
            "kg",
            source_system="renpho_csv",
        ),
        Observation(
            "height.cm",
            datetime(2026, 11, 21, 9, tzinfo=UTC),
            175.0,
            "cm",
            source_system="renpho_csv",
        ),
        Observation(
            "body.fat.pct",
            datetime(2026, 11, 21, 9, tzinfo=UTC),
            17.6,
            "%",
            source_system="renpho_csv",
        ),
        Observation(
            "body.muscle.kg",
            datetime(2026, 11, 21, 9, tzinfo=UTC),
            35.8,
            "kg",
            source_system="renpho_csv",
        ),
    ]
    store.insert_observations(rows)

    svc = TwinEngineService(
        store,
        cache_dir=tmp_path / "cache",
        assets_dir=ASSETS_DIR,
        anny_cache_dir=REPO_ROOT / "var" / "tools" / "anny-cache",
    )
    out = svc.solve_timeline(
        presentation="masculine",
        engine="anny",
        age_years=36.0,
        waist_cm=82.0,
        hip_cm=99.0,
        chest_cm=103.0,
        calibration_date=date(2026, 11, 21),
    )
    pts = out["points"]
    assert len(pts) == 3
    p_heavy, _, p_anchor = pts
    assert p_anchor["state"]["geometry_tier"] == "G1"
    assert p_heavy["state"]["geometry_tier"] == "G0"
    assert p_heavy["achieved"]["volume_l"] >= p_anchor["achieved"]["volume_l"] + 8.0
    assert p_heavy["achieved"]["waist_cm"] >= p_anchor["achieved"]["waist_cm"] + 6.0
    assert p_heavy["achieved"]["hip_cm"] >= p_anchor["achieved"]["hip_cm"] + 4.0
    assert p_heavy["achieved"]["chest_cm"] >= p_anchor["achieved"]["chest_cm"] + 4.0

    out_shifted = svc.solve_timeline(
        presentation="masculine",
        engine="anny",
        age_years=36.0,
        waist_cm=89.0,
        hip_cm=99.0,
        chest_cm=103.0,
        calibration_date=date(2026, 11, 21),
    )
    assert out_shifted["etag"] != out["etag"]
    assert out_shifted["points"][-1]["delta_key"] != p_anchor["delta_key"]
