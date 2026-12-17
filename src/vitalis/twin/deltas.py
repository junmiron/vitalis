"""Quantized Int16 vertex deltas, smooth normals, barycentric attachment, and GLB I/O."""

from __future__ import annotations

import json
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from scipy.spatial import cKDTree


@dataclass(frozen=True, slots=True)
class BarycentricAttachment:
    """Precomputed attachment from source triangles onto a garment or hair overlay mesh."""

    tri_vertex_indices: np.ndarray  # (M, 3) int64
    bary_weights: np.ndarray  # (M, 3) float32
    normal_offsets: np.ndarray  # (M,) float32


def compute_smooth_normals(vertices: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """Compute area-weighted smooth vertex normals `(N, 3)` float32."""
    verts = np.asarray(vertices, dtype=np.float64)
    tris = np.asarray(faces, dtype=np.int64)
    v0 = verts[tris[:, 0]]
    v1 = verts[tris[:, 1]]
    v2 = verts[tris[:, 2]]
    face_normals = np.cross(v1 - v0, v2 - v0)  # weighted by 2x triangle area

    accum = np.zeros_like(verts)
    np.add.at(accum, tris[:, 0], face_normals)
    np.add.at(accum, tris[:, 1], face_normals)
    np.add.at(accum, tris[:, 2], face_normals)

    lengths = np.linalg.norm(accum, axis=1, keepdims=True)
    safe = np.where(lengths > 1e-12, lengths, 1.0)
    normals = accum / safe
    # Any isolated zero-normal vertex gets +Z fallback
    zero_mask = lengths[:, 0] <= 1e-12
    if np.any(zero_mask):
        normals[zero_mask] = np.array([0.0, 0.0, 1.0])
    return normals.astype(np.float32)


def encode_int16_delta(vertices: np.ndarray, base_vertices: np.ndarray) -> tuple[bytes, float]:
    """Quantize `(vertices - base_vertices)` into compact little-endian `Int16` bytes."""
    delta = np.asarray(vertices, dtype=np.float32) - np.asarray(base_vertices, dtype=np.float32)
    max_abs = float(np.abs(delta).max()) if delta.size else 0.0
    scale = max(max_abs / 32767.0, 1e-7)
    quantized = np.clip(np.round(delta / scale), -32767, 32767).astype("<i2")
    return quantized.tobytes(), float(scale)


def decode_int16_delta(raw_bytes: bytes, scale: float, vertex_count: int) -> np.ndarray:
    """Decode `Int16` delta buffer back into `(vertex_count, 3)` float32 meters."""
    arr = np.frombuffer(raw_bytes, dtype="<i2")
    if arr.size != vertex_count * 3:
        raise ValueError(
            f"delta buffer size mismatch: got {arr.size} scalars, expected {vertex_count * 3}"
        )
    return arr.reshape((vertex_count, 3)).astype(np.float32) * np.float32(scale)


def verify_vertex_alignment(
    source_verts: np.ndarray, reloaded_verts: np.ndarray, *, max_err_m: float = 1e-4
) -> tuple[np.ndarray, float]:
    """Verify reloaded GLB vertex correspondence and return `(perm, max_dist_m)`."""
    src = np.asarray(source_verts, dtype=np.float64)
    dst = np.asarray(reloaded_verts, dtype=np.float64)
    if len(src) == len(dst) and np.allclose(src, dst, atol=max_err_m):
        return np.arange(len(src), dtype=np.int64), float(np.abs(src - dst).max())
    dists, perm = cKDTree(src).query(dst)
    max_dist = float(np.max(dists)) if len(dists) else 0.0
    if max_dist >= max_err_m:
        raise ValueError(f"GLB vertex alignment error {max_dist:.6f}m >= {max_err_m:.6f}m")
    return np.asarray(perm, dtype=np.int64), max_dist


def compute_barycentric_attachment(
    source_verts: np.ndarray, source_faces: np.ndarray, target_verts: np.ndarray
) -> BarycentricAttachment:
    """Bind `target_verts` (garment/hair) onto nearest `source_faces` triangles."""
    src = np.asarray(source_verts, dtype=np.float64)
    tris = np.asarray(source_faces, dtype=np.int64)
    dst = np.asarray(target_verts, dtype=np.float64)

    centroids = src[tris].mean(axis=1)
    _, tri_indices = cKDTree(centroids).query(dst)

    tri_v_idx = tris[tri_indices]
    a = src[tri_v_idx[:, 0]]
    b = src[tri_v_idx[:, 1]]
    c = src[tri_v_idx[:, 2]]

    v0 = b - a
    v1 = c - a
    v2 = dst - a
    d00 = np.einsum("ij,ij->i", v0, v0)
    d01 = np.einsum("ij,ij->i", v0, v1)
    d11 = np.einsum("ij,ij->i", v1, v1)
    d20 = np.einsum("ij,ij->i", v2, v0)
    d21 = np.einsum("ij,ij->i", v2, v1)
    denom = np.where(np.abs(d00 * d11 - d01 * d01) > 1e-12, d00 * d11 - d01 * d01, 1e-12)
    v_w = (d11 * d20 - d01 * d21) / denom
    w_w = (d00 * d21 - d01 * d20) / denom
    u_w = 1.0 - v_w - w_w

    bary = np.column_stack((u_w, v_w, w_w))
    # Clamp slightly outside triangle barycentric weights to stay stable
    bary = np.clip(bary, -0.5, 1.5)
    bary /= np.where(
        np.abs(bary.sum(axis=1, keepdims=True)) > 1e-9, bary.sum(axis=1, keepdims=True), 1.0
    )

    proj = a * bary[:, 0:1] + b * bary[:, 1:2] + c * bary[:, 2:3]
    tri_normals = np.cross(v0, v1)
    n_len = np.linalg.norm(tri_normals, axis=1, keepdims=True)
    tri_normals = tri_normals / np.where(n_len > 1e-12, n_len, 1.0)
    normal_offsets = np.einsum("ij,ij->i", dst - proj, tri_normals)

    return BarycentricAttachment(
        tri_vertex_indices=tri_v_idx.astype(np.int64),
        bary_weights=bary.astype(np.float32),
        normal_offsets=normal_offsets.astype(np.float32),
    )


def deform_attached_mesh(
    deformed_source_verts: np.ndarray, attachment: BarycentricAttachment
) -> np.ndarray:
    """Deform an attached garment/hair mesh along a deformed body surface."""
    src = np.asarray(deformed_source_verts, dtype=np.float64)
    idx = attachment.tri_vertex_indices
    w = attachment.bary_weights.astype(np.float64)
    a = src[idx[:, 0]]
    b = src[idx[:, 1]]
    c = src[idx[:, 2]]
    base_pt = a * w[:, 0:1] + b * w[:, 1:2] + c * w[:, 2:3]
    tri_normals = np.cross(b - a, c - a)
    n_len = np.linalg.norm(tri_normals, axis=1, keepdims=True)
    tri_normals = tri_normals / np.where(n_len > 1e-12, n_len, 1.0)
    return (base_pt + tri_normals * attachment.normal_offsets[:, None]).astype(np.float32)


def _read_glb_chunks(path: Path) -> tuple[dict[str, Any], bytes]:
    raw = path.read_bytes()
    if len(raw) < 20 or raw[:4] != b"glTF":
        raise ValueError(f"invalid GLB header in {path}")
    json_length = struct.unpack_from("<I", raw, 12)[0]
    gltf = json.loads(raw[20 : 20 + json_length].decode("utf-8"))
    bin_header = 20 + json_length
    if bin_header + 8 > len(raw):
        return gltf, b""
    return gltf, raw[bin_header + 8 :]


def _dense_vec3(
    gltf: dict[str, Any], binary: bytes, view_index: int, offset: int, count: int
) -> np.ndarray:
    view = gltf["bufferViews"][view_index]
    stride = view.get("byteStride", 12)
    arr = np.ndarray(
        shape=(count, 3),
        dtype="<f4",
        buffer=binary,
        offset=view.get("byteOffset", 0) + offset,
        strides=(stride, 4),
    )
    return np.asarray(arr, dtype=np.float32).copy()


def _accessor_vec3(gltf: dict[str, Any], binary: bytes, accessor_index: int) -> np.ndarray:
    acc = gltf["accessors"][accessor_index]
    count = int(acc["count"])
    if "bufferView" in acc:
        return _dense_vec3(gltf, binary, acc["bufferView"], acc.get("byteOffset", 0), count)
    if "sparse" not in acc:
        return np.zeros((count, 3), dtype=np.float32)
    sparse = acc["sparse"]
    values = np.zeros((count, 3), dtype=np.float32)
    idx_view = gltf["bufferViews"][sparse["indices"]["bufferView"]]
    idx_dtype = {5121: "<u1", 5123: "<u2", 5125: "<u4"}[sparse["indices"]["componentType"]]
    idx_offset = idx_view.get("byteOffset", 0) + sparse["indices"].get("byteOffset", 0)
    idx_stride = idx_view.get("byteStride", np.dtype(idx_dtype).itemsize)
    indices = np.ndarray(
        shape=(sparse["count"],),
        dtype=idx_dtype,
        buffer=binary,
        offset=idx_offset,
        strides=idx_stride,
    ).astype(np.int64)
    values[indices] = _dense_vec3(
        gltf,
        binary,
        sparse["values"]["bufferView"],
        sparse["values"].get("byteOffset", 0),
        sparse["count"],
    )
    return values


def _accessor_indices(gltf: dict[str, Any], binary: bytes, accessor_index: int) -> np.ndarray:
    acc = gltf["accessors"][accessor_index]
    view = gltf["bufferViews"][acc["bufferView"]]
    dtype = {5121: "<u1", 5123: "<u2", 5125: "<u4"}[acc["componentType"]]
    offset = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
    stride = view.get("byteStride", np.dtype(dtype).itemsize)
    arr = np.ndarray(
        shape=(acc["count"],),
        dtype=dtype,
        buffer=binary,
        offset=offset,
        strides=stride,
    )
    return np.asarray(arr, dtype=np.int64).copy()


def read_glb_mesh(
    path: Path, *, mesh_name: str | None = "body"
) -> tuple[np.ndarray, np.ndarray, dict[str, np.ndarray]]:
    """Read `(vertices, faces, morph_deltas)` directly from a glTF 2.0 `.glb` file."""
    gltf, binary = _read_glb_chunks(path)
    meshes = gltf.get("meshes") or []
    if not meshes:
        raise ValueError(f"no meshes found in {path}")
    mesh = None
    if mesh_name is not None:
        mesh = next((m for m in meshes if m.get("name") == mesh_name), None)
    if mesh is None:
        mesh = meshes[0]
    prim = mesh["primitives"][0]
    pos_acc = prim["attributes"]["POSITION"]
    vertices = _accessor_vec3(gltf, binary, pos_acc)
    if "indices" in prim:
        idx = _accessor_indices(gltf, binary, prim["indices"])
        faces = idx.reshape((-1, 3))
    else:
        faces = np.arange(len(vertices), dtype=np.int64).reshape((-1, 3))

    morphs: dict[str, np.ndarray] = {}
    targets = prim.get("targets") or []
    target_names = (mesh.get("extras") or {}).get("targetNames") or []
    for i, target in enumerate(targets):
        if "POSITION" not in target:
            continue
        name = str(target_names[i]) if i < len(target_names) else f"morph_{i}"
        raw_t = _accessor_vec3(gltf, binary, target["POSITION"])
        # Handle either relative morph delta or absolute position encoding
        morphs[name] = (raw_t - vertices) if float(np.abs(raw_t).max()) > 1.2 else raw_t
    return vertices, faces, morphs


def write_minimal_glb(
    vertices: np.ndarray,
    faces: np.ndarray,
    out_path: Path,
    *,
    normals: np.ndarray | None = None,
    base_color_linear: tuple[float, float, float, float] = (0.584, 0.275, 0.144, 1.0),
    mesh_name: str = "body",
) -> None:
    """Write a clean glTF 2.0 binary `.glb` with welded smooth normals and PBR skin material."""
    verts = np.asarray(vertices, dtype="<f4")
    norms = (
        np.asarray(normals, dtype="<f4")
        if normals is not None
        else compute_smooth_normals(verts, faces).astype("<f4")
    )
    tris = np.asarray(faces, dtype="<u4").reshape(-1)

    pos_bytes = verts.tobytes()
    norm_bytes = norms.tobytes()
    idx_bytes = tris.tobytes()

    def pad4(b: bytes, fill: bytes = b"\x00") -> bytes:
        rem = len(b) % 4
        return b if rem == 0 else b + fill * (4 - rem)

    pos_off = 0
    norm_off = len(pos_bytes)
    idx_off = norm_off + len(norm_bytes)
    bin_chunk = pad4(pos_bytes + norm_bytes + idx_bytes)

    v_min = verts.min(axis=0).astype(float).tolist()
    v_max = verts.max(axis=0).astype(float).tolist()

    gltf = {
        "asset": {"version": "2.0", "generator": "vitalis.twin"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": mesh_name}],
        "materials": [
            {
                "name": "skin",
                "pbrMetallicRoughness": {
                    "baseColorFactor": [float(c) for c in base_color_linear],
                    "metallicFactor": 0.0,
                    "roughnessFactor": 0.72,
                },
            }
        ],
        "meshes": [
            {
                "name": mesh_name,
                "primitives": [
                    {
                        "attributes": {"POSITION": 0, "NORMAL": 1},
                        "indices": 2,
                        "material": 0,
                    }
                ],
            }
        ],
        "buffers": [{"byteLength": len(bin_chunk)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": pos_off, "byteLength": len(pos_bytes), "target": 34962},
            {"buffer": 0, "byteOffset": norm_off, "byteLength": len(norm_bytes), "target": 34962},
            {"buffer": 0, "byteOffset": idx_off, "byteLength": len(idx_bytes), "target": 34963},
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": int(len(verts)),
                "type": "VEC3",
                "min": v_min,
                "max": v_max,
            },
            {
                "bufferView": 1,
                "componentType": 5126,
                "count": int(len(norms)),
                "type": "VEC3",
            },
            {
                "bufferView": 2,
                "componentType": 5125,
                "count": int(len(tris)),
                "type": "SCALAR",
            },
        ],
    }
    json_bytes = pad4(json.dumps(gltf, separators=(",", ":")).encode("utf-8"), fill=b" ")
    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_chunk)
    header = struct.pack("<III", 0x46546C67, 2, total_len)
    j_hdr = struct.pack("<II", len(json_bytes), 0x4E4F534A)
    b_hdr = struct.pack("<II", len(bin_chunk), 0x004E4942)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(header + j_hdr + json_bytes + b_hdr + bin_chunk)


__all__ = [
    "BarycentricAttachment",
    "compute_barycentric_attachment",
    "compute_smooth_normals",
    "decode_int16_delta",
    "deform_attached_mesh",
    "encode_int16_delta",
    "read_glb_mesh",
    "verify_vertex_alignment",
    "write_minimal_glb",
]
