"""Pure-NumPy part-masked, bone-orthogonal anthropometric mesh measurements & watertight volume."""

from __future__ import annotations

from collections import defaultdict

import numpy as np

SLICE_BANDS: dict[str, float] = {
    "hip": 0.50,
    "waist": 0.62,
    "chest": 0.72,
}


def hull_perimeter_2d(points: np.ndarray) -> float:
    """Perimeter of the 2D convex hull via Andrew's monotone chain (meters)."""
    if len(points) < 3:
        return 0.0
    ordered = sorted({(float(p[0]), float(p[1])) for p in points})
    if len(ordered) < 3:
        return 0.0

    def cross(o: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[tuple[float, float]] = []
    for pt in ordered:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], pt) <= 0.0:
            lower.pop()
        lower.append(pt)

    upper: list[tuple[float, float]] = []
    for pt in reversed(ordered):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], pt) <= 0.0:
            upper.pop()
        upper.append(pt)

    hull = np.asarray(lower[:-1] + upper[:-1], dtype=np.float64)
    if len(hull) < 3:
        return 0.0
    return float(np.sum(np.linalg.norm(np.roll(hull, -1, axis=0) - hull, axis=1)))


def slice_mesh_plane(
    vertices: np.ndarray,
    faces: np.ndarray,
    plane_origin: np.ndarray,
    plane_normal: np.ndarray,
    *,
    face_mask: np.ndarray | None = None,
) -> np.ndarray:
    """Vectorized triangle-plane intersection returning `(K, 2, 3)` line segments."""
    verts = np.asarray(vertices, dtype=np.float64)
    tris = np.asarray(faces, dtype=np.int64)
    if face_mask is not None:
        tris = tris[face_mask]
    if len(tris) == 0:
        return np.empty((0, 2, 3), dtype=np.float64)

    n = np.asarray(plane_normal, dtype=np.float64)
    norm_len = float(np.linalg.norm(n))
    if norm_len <= 1e-12:
        return np.empty((0, 2, 3), dtype=np.float64)
    n = n / norm_len
    origin = np.asarray(plane_origin, dtype=np.float64)

    d = np.dot(verts - origin, n)
    fd = d[tris]  # (F, 3)

    # Nudge exact vertices off the plane slightly so edges don't double-emit
    eps = 1e-9
    fd = np.where(np.abs(fd) < eps, eps, fd)

    crosses = (fd.min(axis=1) < 0.0) & (fd.max(axis=1) > 0.0)
    if not np.any(crosses):
        return np.empty((0, 2, 3), dtype=np.float64)

    c_tris = tris[crosses]
    c_fd = fd[crosses]
    v0 = verts[c_tris[:, 0]]
    v1 = verts[c_tris[:, 1]]
    v2 = verts[c_tris[:, 2]]
    d0, d1, d2 = c_fd[:, 0], c_fd[:, 1], c_fd[:, 2]

    # Exactly one vertex is on the opposite side of the other two
    s0 = d0 > 0.0
    s1 = d1 > 0.0
    s2 = d2 > 0.0
    iso0 = (s0 != s1) & (s0 != s2)
    iso1 = (s1 != s0) & (s1 != s2)

    p_iso = np.where(iso0[:, None], v0, np.where(iso1[:, None], v1, v2))
    d_iso = np.where(iso0, d0, np.where(iso1, d1, d2))

    p_a = np.where(iso0[:, None], v1, np.where(iso1[:, None], v0, v0))
    d_a = np.where(iso0, d1, np.where(iso1, d0, d0))

    p_b = np.where(iso0[:, None], v2, np.where(iso1[:, None], v2, v1))
    d_b = np.where(iso0, d2, np.where(iso1, d2, d1))

    t_a = (d_iso / (d_iso - d_a))[:, None]
    t_b = (d_iso / (d_iso - d_b))[:, None]
    seg_a = p_iso + t_a * (p_a - p_iso)
    seg_b = p_iso + t_b * (p_b - p_iso)
    return np.stack([seg_a, seg_b], axis=1)


def _split_segment_components(segments: np.ndarray) -> list[np.ndarray]:
    """Split `(K, 2, 3)` segments into connected 3D polyline components."""
    if len(segments) == 0:
        return []
    key_map: dict[tuple[int, int, int], int] = {}
    parent: list[int] = []

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    def node(pt: np.ndarray) -> int:
        k = (
            int(round(float(pt[0]) * 5000.0)),
            int(round(float(pt[1]) * 5000.0)),
            int(round(float(pt[2]) * 5000.0)),
        )
        idx = key_map.get(k)
        if idx is None:
            idx = len(parent)
            key_map[k] = idx
            parent.append(idx)
        return idx

    roots: list[int] = []
    for seg in segments:
        ia = node(seg[0])
        ib = node(seg[1])
        union(ia, ib)
        roots.append(ia)

    buckets: dict[int, list[np.ndarray]] = defaultdict(list)
    for seg, r in zip(segments, roots, strict=True):
        root = find(r)
        buckets[root].append(seg[0])
        buckets[root].append(seg[1])

    return [np.asarray(pts, dtype=np.float64) for pts in buckets.values() if len(pts) >= 3]


def central_torso_points(segments: np.ndarray) -> np.ndarray:
    """Select only the central torso loop (excluding arms/hands) in `(x, z)`."""
    comps = _split_segment_components(segments)
    if not comps:
        return np.empty((0, 2), dtype=np.float64)

    best_pts = np.empty((0, 2), dtype=np.float64)
    best_score = (False, -1e9, 0)
    for arr in comps:
        x_min, x_max = float(arr[:, 0].min()), float(arr[:, 0].max())
        spans_center = x_min <= 0.0 <= x_max
        x_dist = abs(float(arr[:, 0].mean()))
        score = (spans_center, -x_dist, len(arr))
        if score > best_score:
            best_score = score
            best_pts = arr[:, [0, 2]]
    return best_pts


def measure_limb_circumference(
    vertices: np.ndarray,
    faces: np.ndarray,
    limb_center: np.ndarray,
    bone_axis: np.ndarray,
    *,
    vertex_mask: np.ndarray | None = None,
) -> float:
    """Measure a limb cross-section orthogonal to `bone_axis` (returns cm)."""
    face_mask = None
    if vertex_mask is not None:
        face_mask = np.all(vertex_mask[faces], axis=1)
    segs = slice_mesh_plane(vertices, faces, limb_center, bone_axis, face_mask=face_mask)
    comps = _split_segment_components(segs)
    if not comps:
        return 0.0

    target = np.asarray(limb_center, dtype=np.float64)
    best = min(comps, key=lambda pts: float(np.linalg.norm(pts.mean(axis=0) - target)))

    n = np.asarray(bone_axis, dtype=np.float64)
    n = n / max(float(np.linalg.norm(n)), 1e-12)
    ref = np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.8 else np.array([0.0, 0.0, 1.0])
    u = np.cross(n, ref)
    u /= max(float(np.linalg.norm(u)), 1e-12)
    v = np.cross(n, u)

    rel = best - target
    pts_2d = np.column_stack((rel @ u, rel @ v))
    return hull_perimeter_2d(pts_2d) * 100.0


def extract_boundary_loops(faces: np.ndarray) -> tuple[np.ndarray, ...]:
    """Extract ordered open boundary vertex rings from triangle faces."""
    tris = np.asarray(faces, dtype=np.int64)
    directed = set(map(tuple, np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])))
    next_map: dict[int, list[int]] = defaultdict(list)
    for a, b in directed:
        if (b, a) not in directed:
            next_map[b].append(a)  # reverse orientation for outward cap

    if not next_map:
        return ()

    loops: list[np.ndarray] = []
    visited_edges: set[tuple[int, int]] = set()
    for start, nbrs in list(next_map.items()):
        for nxt in nbrs:
            if (start, nxt) in visited_edges:
                continue
            loop = [start]
            curr, cur_next = start, nxt
            while True:
                visited_edges.add((curr, cur_next))
                loop.append(cur_next)
                if cur_next == start or len(loop) > 512:
                    break
                candidates = [
                    c for c in next_map.get(cur_next, []) if (cur_next, c) not in visited_edges
                ]
                if not candidates:
                    break
                curr, cur_next = cur_next, candidates[0]
            if len(loop) >= 4 and loop[-1] == start:
                loops.append(np.asarray(loop[:-1], dtype=np.int64))
    return tuple(loops)


def close_open_boundary_loops(
    vertices: np.ndarray,
    faces: np.ndarray,
    *,
    boundary_loops: tuple[np.ndarray, ...] | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Close open mesh boundary loops (e.g., eye/mouth sockets) via centroid triangle fans."""
    verts = np.asarray(vertices, dtype=np.float64)
    tris = np.asarray(faces, dtype=np.int64)
    loops = boundary_loops if boundary_loops is not None else extract_boundary_loops(tris)
    if not loops:
        return verts, tris

    extra_verts: list[np.ndarray] = []
    extra_tris: list[tuple[int, int, int]] = []
    base_count = len(verts)
    for ring in loops:
        center_idx = base_count + len(extra_verts)
        extra_verts.append(verts[ring].mean(axis=0))
        n_ring = len(ring)
        for k in range(n_ring):
            a = int(ring[k])
            b = int(ring[(k + 1) % n_ring])
            extra_tris.append((a, b, center_idx))

    capped_verts = np.vstack([verts, np.asarray(extra_verts, dtype=np.float64)])
    capped_tris = np.vstack([tris, np.asarray(extra_tris, dtype=np.int64)])
    return capped_verts, capped_tris


def signed_volume_l(
    vertices: np.ndarray,
    faces: np.ndarray,
    *,
    close_boundaries: bool = True,
    boundary_loops: tuple[np.ndarray, ...] | None = None,
) -> float:
    """Compute watertight volume in liters via the divergence theorem."""
    verts = np.asarray(vertices, dtype=np.float64)
    tris = np.asarray(faces, dtype=np.int64)
    a = verts[tris[:, 0]]
    b = verts[tris[:, 1]]
    c = verts[tris[:, 2]]
    vol6 = float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum())
    if close_boundaries:
        loops = boundary_loops if boundary_loops is not None else extract_boundary_loops(tris)
        for ring in loops:
            ra = verts[ring]
            center = ra.mean(axis=0)
            rb = np.roll(ra, -1, axis=0)
            vol6 += float(np.einsum("ij,ij->i", ra, np.cross(rb, center)).sum())
    return abs(vol6 / 6.0) * 1000.0


def measure_body_yup(
    vertices: np.ndarray,
    faces: np.ndarray,
    *,
    only_keys: set[str] | None = None,
    boundary_loops: tuple[np.ndarray, ...] | None = None,
) -> dict[str, float]:
    """Measure height (cm), watertight volume (L), torso girths, depth, and limb girths."""
    verts = np.asarray(vertices, dtype=np.float64)
    tris = np.asarray(faces, dtype=np.int64)
    y_min = float(verts[:, 1].min())
    y_max = float(verts[:, 1].max())
    height_m = max(y_max - y_min, 1e-6)

    out: dict[str, float] = {
        "height_cm": height_m * 100.0,
        "volume_l": signed_volume_l(
            verts, tris, close_boundaries=True, boundary_loops=boundary_loops
        ),
    }

    normal_y = np.array([0.0, 1.0, 0.0], dtype=np.float64)
    for name, frac in SLICE_BANDS.items():
        if (
            only_keys is not None
            and f"{name}_cm" not in only_keys
            and not (name == "waist" and "sagittal_depth_cm" in only_keys)
        ):
            continue
        y = y_min + frac * height_m
        segs = slice_mesh_plane(verts, tris, np.array([0.0, y, 0.0]), normal_y)
        torso_pts = central_torso_points(segs)
        out[f"{name}_cm"] = hull_perimeter_2d(torso_pts) * 100.0
        if name == "waist" and (only_keys is None or "sagittal_depth_cm" in only_keys):
            out["sagittal_depth_cm"] = (
                float(torso_pts[:, 1].max() - torso_pts[:, 1].min()) * 100.0
                if len(torso_pts) >= 2
                else 0.0
            )

    if only_keys is None or "thigh_cm" in only_keys:
        # Part-masked limb circumferences (right side x < 0, left side x > 0 in Y-up)
        thigh_mask = verts[:, 0] > 0.01
        thigh_pts = verts[thigh_mask & (np.abs(verts[:, 1] - (y_min + 0.38 * height_m)) < 0.04)]
        if len(thigh_pts) >= 3:
            thigh_center = thigh_pts.mean(axis=0)
            out["thigh_cm"] = measure_limb_circumference(
                verts,
                tris,
                thigh_center,
                np.array([0.05, 1.0, 0.0]),
                vertex_mask=thigh_mask,
            )
        else:
            out["thigh_cm"] = 0.0

    if only_keys is None or "upper_arm_cm" in only_keys:
        arm_mask = verts[:, 0] > 0.16
        arm_pts = verts[arm_mask & (verts[:, 1] > y_min + 0.50 * height_m)]
        if len(arm_pts) >= 3:
            arm_center = arm_pts.mean(axis=0)
            # Approximate A-pose upper arm axis (~45 deg downward & outward)
            out["upper_arm_cm"] = measure_limb_circumference(
                verts,
                tris,
                arm_center,
                np.array([0.70, -0.71, 0.0]),
                vertex_mask=arm_mask,
            )
        else:
            out["upper_arm_cm"] = 0.0

    return out


__all__ = [
    "SLICE_BANDS",
    "central_torso_points",
    "close_open_boundary_loops",
    "extract_boundary_loops",
    "hull_perimeter_2d",
    "measure_body_yup",
    "measure_limb_circumference",
    "signed_volume_l",
    "slice_mesh_plane",
]
