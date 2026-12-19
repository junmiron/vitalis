"""Build a dependency-free fallback Digital Twin mesh and calibration table.

The committed asset is generated from the MakeHuman basemesh by
scripts/build_twin_asset_blender.py; this script remains as a NumPy-only fallback.
"""

from __future__ import annotations

import argparse
import json
import math
import struct
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
SEGMENTS = 20
FAT_DENSITY = 900.0
MUSCLE_DENSITY = 1060.0

FAT_TARGET_KG = {
    "fat_global": 1.6,
    "fat_abdomen": 1.6,
    "fat_trunk": 1.8,
    "fat_arm_l": 0.45,
    "fat_arm_r": 0.45,
    "fat_thigh_l": 0.9,
    "fat_thigh_r": 0.9,
}
MUSCLE_TARGET_KG = {
    "muscle_global": 1.4,
    "muscle_arm_l": 0.4,
    "muscle_arm_r": 0.4,
    "muscle_thigh_l": 0.75,
    "muscle_thigh_r": 0.75,
}
REGION_TISSUE = {
    **{name: "fat" for name in FAT_TARGET_KG},
    **{name: "muscle" for name in MUSCLE_TARGET_KG},
    "waist_taper": "shape",
    "hip_taper": "shape",
}
MORPH_AMPLITUDES: dict[str, float] = {
    "fat_global": 0.010,
    "fat_abdomen": 0.028,
    "fat_trunk": 0.020,
    "fat_arm_l": 0.010,
    "fat_arm_r": 0.010,
    "fat_thigh_l": 0.016,
    "fat_thigh_r": 0.016,
    "muscle_global": 0.008,
    "muscle_arm_l": 0.007,
    "muscle_arm_r": 0.007,
    "muscle_thigh_l": 0.011,
    "muscle_thigh_r": 0.011,
    "waist_taper": 0.014,
    "hip_taper": 0.014,
}
MIN_KG_PER_UNIT: dict[str, float] = {
    "fat_global": 14.0,
    "fat_abdomen": 3.2,
    "fat_trunk": 6.0,
    "fat_arm_l": 1.2,
    "fat_arm_r": 1.2,
    "fat_thigh_l": 2.0,
    "fat_thigh_r": 2.0,
    "muscle_global": 4.0,
    "muscle_arm_l": 1.4,
    "muscle_arm_r": 1.4,
    "muscle_thigh_l": 2.0,
    "muscle_thigh_r": 2.0,
}
PRESENTATION_REFERENCES: dict[str, dict[str, float]] = {
    "masculine": {
        "weight_kg": 68.0,
        "fat_mass_kg": 12.0,
        "lean_mass_kg": 56.0,
        "muscle_kg": 33.5,
    },
    "feminine": {
        "weight_kg": 54.0,
        "fat_mass_kg": 13.0,
        "lean_mass_kg": 41.0,
        "muscle_kg": 21.5,
    },
}

MORPH_REGIONS: dict[str, dict[str, float]] = {
    "fat_global": {
        "head": 1.0,
        "neck": 0.5,
        "hand_l": 1.0,
        "hand_r": 1.0,
        "shin_l": 1.0,
        "shin_r": 1.0,
        "foot_l": 1.0,
        "foot_r": 1.0,
    },
    "fat_abdomen": {"torso_waist": 1.0},
    "fat_trunk": {"torso_chest": 1.0, "torso_hip": 0.5},
    "fat_arm_l": {"arm_l": 1.0},
    "fat_arm_r": {"arm_r": 1.0},
    "fat_thigh_l": {"thigh_l": 1.0},
    "fat_thigh_r": {"thigh_r": 1.0},
    "muscle_global": {
        region: 0.15
        for region in (
            "torso_waist",
            "torso_chest",
            "torso_hip",
            "arm_l",
            "arm_r",
            "thigh_l",
            "thigh_r",
        )
    },
    "muscle_arm_l": {"arm_l": 1.0},
    "muscle_arm_r": {"arm_r": 1.0},
    "muscle_thigh_l": {"thigh_l": 1.0},
    "muscle_thigh_r": {"thigh_r": 1.0},
    "waist_taper": {"torso_waist": -1.0, "torso_hip": 0.35, "torso_chest": 0.35},
    "hip_taper": {"torso_hip": 1.0, "torso_waist": -0.25},
}


class MeshBuilder:
    def __init__(self) -> None:
        self.vertices: list[tuple[float, float, float]] = []
        self.centers: list[tuple[float, float]] = []
        self.regions: list[str] = []
        self.triangles: list[tuple[int, int, int]] = []

    def add_ring_series(
        self,
        centers: list[tuple[float, float, float]],
        radii: list[tuple[float, float]],
        regions: list[str],
    ) -> None:
        base = len(self.vertices)
        for (cx, cy, cz), (rx, rz), region in zip(centers, radii, regions, strict=True):
            for j in range(SEGMENTS):
                angle = 2.0 * math.pi * j / SEGMENTS
                self.vertices.append((cx + rx * math.cos(angle), cy, cz + rz * math.sin(angle)))
                self.centers.append((cx, cz))
                self.regions.append(region)
        for index in range(len(centers) - 1):
            for j in range(SEGMENTS):
                a = base + index * SEGMENTS + j
                b = base + index * SEGMENTS + (j + 1) % SEGMENTS
                c = base + (index + 1) * SEGMENTS + j
                d = base + (index + 1) * SEGMENTS + (j + 1) % SEGMENTS
                self.triangles.extend(((a, c, d), (a, d, b)))
        start_cap = len(self.vertices)
        self.vertices.append(centers[0])
        self.centers.append((centers[0][0], centers[0][2]))
        self.regions.append(regions[0])
        for j in range(SEGMENTS):
            self.triangles.append((start_cap, base + (j + 1) % SEGMENTS, base + j))
        end_cap = len(self.vertices)
        last_index = centers[-1]
        self.vertices.append(last_index)
        self.centers.append((last_index[0], last_index[2]))
        self.regions.append(regions[-1])
        last = base + (len(centers) - 1) * SEGMENTS
        for j in range(SEGMENTS):
            self.triangles.append((end_cap, last + j, last + (j + 1) % SEGMENTS))


def _mix(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def smoothstep(edge0: float, edge1: float, value: float) -> float:
    t = max(0.0, min(1.0, (value - edge0) / (edge1 - edge0)))
    return t * t * (3.0 - 2.0 * t)


def region_weights(x: float, y: float, height_scale: float = 1.0) -> dict[str, float]:
    """Continuous vertical/lateral weights; hard bands caused leg and waist breaks."""
    side = "l" if x < 0 else "r"
    ax = abs(x)
    ys = y / max(height_scale, 1e-6)
    foot = 1.0 - smoothstep(0.06, 0.12, ys)
    shin = smoothstep(0.06, 0.12, ys) * (1.0 - smoothstep(0.40, 0.50, ys))
    thigh = smoothstep(0.40, 0.50, ys) * (1.0 - smoothstep(0.83, 0.93, ys))
    torso_hip = smoothstep(0.83, 0.93, ys) * (1.0 - smoothstep(0.98, 1.06, ys))
    torso_waist = smoothstep(0.98, 1.06, ys) * (1.0 - smoothstep(1.10, 1.18, ys))
    torso_chest = smoothstep(1.10, 1.18, ys) * (1.0 - smoothstep(1.42, 1.50, ys))
    neck = smoothstep(1.42, 1.50, ys) * (1.0 - smoothstep(1.50, 1.56, ys))
    head = smoothstep(1.50, 1.56, ys)
    arm = (
        smoothstep(0.15, 0.21, ax) * smoothstep(0.70, 0.80, ys) * (1.0 - smoothstep(1.42, 1.50, ys))
    )
    hand = arm * smoothstep(0.23, 0.27, ax)
    return {
        "head": head,
        "neck": neck,
        f"hand_{side}": hand,
        f"shin_{side}": shin,
        f"foot_{side}": foot,
        "torso_waist": torso_waist,
        "torso_chest": torso_chest,
        "torso_hip": torso_hip,
        f"arm_{side}": arm,
        f"thigh_{side}": thigh,
    }


def build_body(*, feminine: bool = False) -> MeshBuilder:
    mesh = MeshBuilder()
    torso_y = [0.88 + i * 0.05 for i in range(13)]
    torso_rx = [_mix(0.175, 0.20, i / 12) for i in range(13)]
    torso_rz = [_mix(0.115, 0.105, i / 12) for i in range(13)]
    # Waist is narrower than hips and shoulders.
    pinch_depth = 0.054 if feminine else 0.048
    for i, y in enumerate(torso_y):
        pinch = math.exp(-(((y - 1.10) / 0.12) ** 2))
        torso_rx[i] -= pinch_depth * pinch
        torso_rz[i] -= 0.025 * pinch
    if feminine:
        for index, y in enumerate(torso_y):
            if y < 1.02:
                torso_rx[index] *= 1.07
            if y > 1.40:
                torso_rx[index] *= 0.91
    torso_regions = [
        "torso_hip" if y < 1.02 else "torso_waist" if y < 1.16 else "torso_chest" for y in torso_y
    ]
    mesh.add_ring_series(
        [(0.0, y, 0.0) for y in torso_y],
        list(zip(torso_rx, torso_rz, strict=True)),
        torso_regions,
    )

    neck_y = [1.48 + i * 0.02 for i in range(4)]
    neck_r = 0.050 if feminine else 0.055
    mesh.add_ring_series(
        [(0.0, y, 0.0) for y in neck_y],
        [(neck_r, neck_r) for _ in neck_y],
        ["neck"] * len(neck_y),
    )

    head_y = [1.53 + i * 0.034 for i in range(8)]
    head_r = [math.sin(math.pi * i / 7) for i in range(8)]
    mesh.add_ring_series(
        [(0.0, y, 0.0) for y in head_y],
        [(0.087 * r + 0.004, 0.10 * r + 0.004) for r in head_r],
        ["head"] * len(head_y),
    )

    arm_x_base = 0.174 if feminine else 0.19
    arm_r_scale = 0.84 if feminine else 1.0
    for side, sign in (("l", -1.0), ("r", 1.0)):
        arm_y = [1.42 - i * 0.055 for i in range(12)]
        centers = [
            (sign * (arm_x_base + 0.09 * math.sin(i / 11 * math.pi)), y, 0.0)
            for i, y in enumerate(arm_y)
        ]
        radii = [
            (arm_r_scale * (0.055 - 0.022 * i / 11), arm_r_scale * (0.055 - 0.022 * i / 11))
            for i in range(12)
        ]
        regions = ["arm_l" if side == "l" else "arm_r"] * 10 + [
            "hand_l" if side == "l" else "hand_r"
        ] * 2
        mesh.add_ring_series(centers, radii, regions)

        leg_y = [0.88 - i * 0.081 for i in range(11)]
        leg_x = [sign * (0.09 + 0.015 * math.sin(i / 10 * math.pi)) for i in range(11)]
        radii = [
            (max(0.04, 0.095 - 0.055 * i / 10), max(0.045, 0.10 - 0.055 * i / 10))
            for i in range(11)
        ]
        regions = ["thigh_l" if side == "l" else "thigh_r"] * 7 + [
            "shin_l" if side == "l" else "shin_r"
        ] * 4
        mesh.add_ring_series(
            [(x, y, 0.0) for x, y in zip(leg_x, leg_y, strict=True)], radii, regions
        )
        foot_y = [0.09 - i * 0.03 for i in range(4)]
        mesh.add_ring_series(
            [(sign * 0.10, y, -0.06) for y in foot_y],
            [(0.05, 0.10), (0.05, 0.11), (0.045, 0.09), (0.04, 0.07)],
            ["foot_l" if side == "l" else "foot_r"] * 4,
        )
    if feminine:
        shaped = []
        for x, y, z in mesh.vertices:
            if 1.20 <= y <= 1.36 and z < -0.02 and abs(x) < 0.12:
                bump = 0.035 * math.exp(-((x / 0.06) ** 2) - (((y - 1.28) / 0.06) ** 2))
                z -= bump
            shaped.append((x, y * 0.93, z))
        mesh.vertices = shaped
    return mesh


def signed_volume(vertices: np.ndarray, triangles: np.ndarray) -> float:
    a = vertices[triangles[:, 0]]
    b = vertices[triangles[:, 1]]
    c = vertices[triangles[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


def radial_direction(mesh: MeshBuilder) -> np.ndarray:
    vertices = np.asarray(mesh.vertices, dtype=np.float64)
    centers = np.asarray(mesh.centers, dtype=np.float64)
    direction = np.zeros_like(vertices)
    direction[:, 0] = vertices[:, 0] - centers[:, 0]
    direction[:, 2] = vertices[:, 2] - centers[:, 1]
    norm = np.linalg.norm(direction, axis=1, keepdims=True)
    norm[norm < 1e-9] = 1.0
    return direction / norm


def morph_delta(
    mesh: MeshBuilder,
    name: str,
    amplitude: float,
    direction: np.ndarray,
    *,
    height_scale: float = 1.0,
) -> np.ndarray:
    factors = MORPH_REGIONS[name]
    delta = np.zeros_like(direction)
    for index, (x, y, _z) in enumerate(mesh.vertices):
        rw = region_weights(x, y, height_scale=height_scale)
        if not mesh.regions[index].startswith("torso_"):
            rw["torso_waist"] = 0.0
            rw["torso_chest"] = 0.0
            rw["torso_hip"] = 0.0
        weight = sum(factors.get(region, 0.0) * value for region, value in rw.items())
        if weight:
            delta[index] = direction[index] * amplitude * weight
    return delta


def waist_perimeter(mesh: MeshBuilder, vertices: np.ndarray) -> float:
    from vitalis.twin.measurements import hull_perimeter_2d

    y_min = float(vertices[:, 1].min())
    y_max = float(vertices[:, 1].max())
    ring_y = y_min + 0.62 * (y_max - y_min)
    torso = {"torso_waist", "torso_hip", "torso_chest"}
    indices = [
        index
        for index, (region, (_, y, _)) in enumerate(zip(mesh.regions, vertices, strict=True))
        if region in torso and abs(y - ring_y) < 0.045
    ]
    if len(indices) < 3:
        raise ValueError("no waist ring vertices")
    band = vertices[indices]
    return float(hull_perimeter_2d(band[:, [0, 2]]) * 100.0)


def _float_accessor(payload: bytearray, values: np.ndarray, *, with_bounds: bool) -> int:
    offset = len(payload)
    flat = np.asarray(values, dtype=np.float32).reshape(-1, 3)
    payload.extend(flat.astype("<f4").tobytes())
    accessor: dict = {
        "bufferView": len(_views),
        "componentType": 5126,
        "count": int(flat.shape[0]),
        "type": "VEC3",
    }
    _views.append(
        {"buffer": 0, "byteOffset": offset, "byteLength": len(flat) * 12, "target": 34962}
    )
    if with_bounds:
        accessor["min"] = flat.min(axis=0).tolist()
        accessor["max"] = flat.max(axis=0).tolist()
    _accessors.append(accessor)
    return len(_accessors) - 1


_views: list[dict] = []
_accessors: list[dict] = []


def _front_facing(values: np.ndarray) -> np.ndarray:
    """Rotate 180 degrees about Y so the face points at the default +Z camera."""
    rotated = np.asarray(values, dtype=np.float64).copy()
    rotated[:, 0] *= -1.0
    rotated[:, 2] *= -1.0
    return rotated


def write_glb(path: Path, meshes: list[dict]) -> None:
    payload = bytearray()
    _views.clear()
    _accessors.clear()
    gltf_meshes = []
    for mesh in meshes:
        positions = _float_accessor(payload, _front_facing(mesh["positions"]), with_bounds=True)
        normals = _float_accessor(payload, _front_facing(mesh["normals"]), with_bounds=False)
        indices_offset = len(payload)
        idx = np.asarray(mesh["indices"], dtype=np.uint16).reshape(-1)
        payload.extend(idx.astype("<u2").tobytes())
        _views.append(
            {
                "buffer": 0,
                "byteOffset": indices_offset,
                "byteLength": idx.size * 2,
                "target": 34963,
            }
        )
        index_accessor = {
            "bufferView": len(_views) - 1,
            "componentType": 5123,
            "count": int(idx.size),
            "type": "SCALAR",
        }
        _accessors.append(index_accessor)
        primitive: dict = {
            "attributes": {"POSITION": positions, "NORMAL": normals},
            "indices": len(_accessors) - 1,
            "material": mesh["material"],
        }
        if mesh.get("targets"):
            primitive["targets"] = [
                {"POSITION": _float_accessor(payload, _front_facing(target), with_bounds=True)}
                for target in mesh["targets"]
            ]
        gltf_meshes.append(
            {
                "name": mesh["name"],
                "primitives": [primitive],
                "weights": [0.0] * len(mesh.get("targets", [])),
                "extras": {"targetNames": list(mesh.get("targetNames", []))},
            }
        )
    while len(payload) % 4:
        payload.append(0)
    gltf = {
        "asset": {"version": "2.0", "generator": "vitalis-build-twin-asset"},
        "scene": 0,
        "scenes": [{"nodes": list(range(len(gltf_meshes)))}],
        "nodes": [{"mesh": index, "name": mesh["name"]} for index, mesh in enumerate(gltf_meshes)],
        "meshes": gltf_meshes,
        "materials": [
            {
                "name": "skin",
                "pbrMetallicRoughness": {
                    "baseColorFactor": [0.78, 0.60, 0.48, 1.0],
                    "metallicFactor": 0.0,
                    "roughnessFactor": 0.72,
                },
                "doubleSided": True,
            },
            {
                "name": "underwear",
                "pbrMetallicRoughness": {
                    "baseColorFactor": [0.16, 0.20, 0.30, 1.0],
                    "metallicFactor": 0.0,
                    "roughnessFactor": 0.85,
                },
                "doubleSided": True,
            },
            {
                "name": "hair",
                "pbrMetallicRoughness": {
                    "baseColorFactor": [0.12, 0.08, 0.06, 1.0],
                    "metallicFactor": 0.0,
                    "roughnessFactor": 0.9,
                },
                "doubleSided": True,
            },
            {
                "name": "eyes",
                "pbrMetallicRoughness": {
                    "baseColorFactor": [0.25, 0.45, 0.65, 1.0],
                    "metallicFactor": 0.0,
                    "roughnessFactor": 0.2,
                },
                "doubleSided": True,
            },
        ],
        "buffers": [{"byteLength": len(payload)}],
        "bufferViews": _views,
        "accessors": _accessors,
    }
    json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    json_bytes += b" " * ((4 - len(json_bytes) % 4) % 4)
    total = 12 + 8 + len(json_bytes) + 8 + len(payload)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as handle:
        handle.write(struct.pack("<4sII", b"glTF", 2, total))
        handle.write(struct.pack("<I4s", len(json_bytes), b"JSON"))
        handle.write(json_bytes)
        handle.write(struct.pack("<I4s", len(payload), b"BIN\x00"))
        handle.write(payload)


def normals_for(vertices: np.ndarray, triangles: np.ndarray) -> np.ndarray:
    normals = np.zeros_like(vertices)
    a, b, c = (vertices[triangles[:, i]] for i in range(3))
    face = np.cross(b - a, c - a)
    for index in range(3):
        np.add.at(normals, triangles[:, index], face)
    norm = np.linalg.norm(normals, axis=1, keepdims=True)
    norm[norm < 1e-9] = 1.0
    return -normals / norm


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=REPO_ROOT / "apps" / "web" / "src" / "assets" / "body.glb",
    )
    parser.add_argument(
        "--calibration",
        type=Path,
        default=REPO_ROOT / "data" / "twin-calibration-study-masculine.json",
    )
    parser.add_argument("--presentation", choices=("masculine", "feminine"), default="masculine")
    args = parser.parse_args()

    feminine = args.presentation == "feminine"
    height_scale = 0.93 if feminine else 1.0
    mesh = build_body(feminine=feminine)
    vertices = np.asarray(mesh.vertices, dtype=np.float64)
    triangles = np.asarray(mesh.triangles, dtype=np.int64)
    direction = radial_direction(mesh)

    base_waist = waist_perimeter(mesh, vertices)
    shape_keys = []
    targets: dict[str, np.ndarray] = {}
    for name in (*FAT_TARGET_KG, *MUSCLE_TARGET_KG):
        amplitude = MORPH_AMPLITUDES[name]
        delta = morph_delta(mesh, name, amplitude, direction, height_scale=height_scale)
        volume_delta = abs(
            signed_volume(vertices + delta, triangles) - signed_volume(vertices, triangles)
        )
        density = FAT_DENSITY if name in FAT_TARGET_KG else MUSCLE_DENSITY
        kg_per_unit = round(max(volume_delta * density, MIN_KG_PER_UNIT[name]), 4)
        targets[name] = delta
        waist_delta = waist_perimeter(mesh, vertices + delta) - base_waist
        shape_keys.append(
            {
                "name": name,
                "region": MORPH_REGIONS[name].__iter__().__next__(),
                "tissue": REGION_TISSUE[name],
                "kg_per_unit": kg_per_unit,
                "waist_cm_per_unit": round(waist_delta, 4),
            }
        )
    for name, region in (("waist_taper", "waist"), ("hip_taper", "hip")):
        unit = morph_delta(mesh, name, MORPH_AMPLITUDES[name], direction, height_scale=height_scale)
        targets[name] = unit
        waist_delta = waist_perimeter(mesh, vertices + unit) - base_waist
        shape_keys.append(
            {
                "name": name,
                "region": region,
                "tissue": "shape",
                "kg_per_unit": 0.0,
                "waist_cm_per_unit": round(waist_delta, 4),
            }
        )

    target_names = [*FAT_TARGET_KG, *MUSCLE_TARGET_KG, "waist_taper", "hip_taper"]
    body_targets = [targets[name] for name in target_names]
    body_mesh = {
        "name": "body",
        "positions": vertices,
        "normals": normals_for(vertices, triangles),
        "indices": triangles,
        "material": 0,
        "targets": body_targets,
        "targetNames": [
            *FAT_TARGET_KG,
            *MUSCLE_TARGET_KG,
            "waist_taper",
            "hip_taper",
        ],
    }

    eye_positions: list[tuple[float, float, float]] = []
    eye_triangles: list[tuple[int, int, int]] = []
    for sign in (-1.0, 1.0):
        base = len(eye_positions)
        eye_positions.extend(
            [
                (sign * 0.036, 1.665 * height_scale, -0.086),
                (sign * 0.051, 1.665 * height_scale, -0.086),
                (sign * 0.036, 1.680 * height_scale, -0.086),
                (sign * 0.036, 1.665 * height_scale, -0.101),
            ]
        )
        eye_triangles.extend(
            [
                (base, base + 1, base + 2),
                (base, base + 3, base + 1),
                (base, base + 2, base + 3),
                (base + 1, base + 3, base + 2),
            ]
        )
    eye_array = np.asarray(eye_positions, dtype=np.float64)

    write_glb(
        args.output,
        [
            body_mesh,
            {
                "name": "eyes",
                "positions": eye_array,
                "normals": normals_for(eye_array, np.asarray(eye_triangles, dtype=np.int64)),
                "indices": np.asarray(eye_triangles, dtype=np.int64),
                "material": 3,
            },
        ],
    )

    calibration = json.loads(args.calibration.read_text(encoding="utf-8"))
    calibration["fixture"] = False
    calibration["reference"].update(PRESENTATION_REFERENCES[args.presentation])
    calibration["reference"]["height_cm"] = round(float(vertices[:, 1].max()) * 100, 2)
    calibration["reference"]["waist_cm"] = round(base_waist, 3)
    calibration["waist_ring_height_fraction"] = 0.62
    calibration["shape_keys"] = shape_keys
    taper = next(key for key in shape_keys if key["name"] == "waist_taper")
    calibration["waist_per_unit"] = taper["waist_cm_per_unit"]
    args.calibration.write_text(
        json.dumps(calibration, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"wrote {args.output} ({args.output.stat().st_size} bytes)")
    print(f"wrote {args.calibration} ({base_waist:.1f} cm reference waist)")


if __name__ == "__main__":
    main()
