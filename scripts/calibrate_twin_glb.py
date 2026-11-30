"""Measure the Digital Twin calibration table from an exported GLB (offline, NumPy only)."""

from __future__ import annotations

import argparse
import json
import math
import struct
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
DENSITY = {"fat": 900.0, "muscle": 1060.0, "shape": 0.0}
EXPECTED_NAMES = (
    "fat_global",
    "fat_abdomen",
    "fat_trunk",
    "fat_arm_l",
    "fat_arm_r",
    "fat_thigh_l",
    "fat_thigh_r",
    "muscle_global",
    "muscle_chest",
    "muscle_arm_l",
    "muscle_arm_r",
    "muscle_thigh_l",
    "muscle_thigh_r",
    "waist_taper",
)
REGIONS = {
    "fat_global": "head_shins_feet_hands",
    "fat_abdomen": "abdomen",
    "fat_trunk": "trunk",
    "fat_arm_l": "arm_l",
    "fat_arm_r": "arm_r",
    "fat_thigh_l": "thigh_l",
    "fat_thigh_r": "thigh_r",
    "muscle_global": "full_body",
    "muscle_chest": "chest",
    "muscle_arm_l": "arm_l",
    "muscle_arm_r": "arm_r",
    "muscle_thigh_l": "thigh_l",
    "muscle_thigh_r": "thigh_r",
    "waist_taper": "waist",
}
TISSUE = {
    name: ("shape" if name == "waist_taper" else name.split("_")[0]) for name in EXPECTED_NAMES
}


def read_glb(path: Path) -> tuple[dict, bytes]:
    raw = path.read_bytes()
    if raw[:4] != b"glTF":
        raise ValueError("not a GLB file")
    json_length = struct.unpack_from("<I", raw, 12)[0]
    gltf = json.loads(raw[20 : 20 + json_length].decode("utf-8"))
    binary_offset = 20 + json_length + 8
    return gltf, raw[binary_offset:]


def _dense_values(
    gltf: dict, binary: bytes, view_index: int, offset: int, count: int
) -> np.ndarray:
    view = gltf["bufferViews"][view_index]
    stride = view.get("byteStride", 12)
    values = np.ndarray(
        shape=(count, 3),
        dtype=np.float32,
        buffer=binary,
        offset=view.get("byteOffset", 0) + offset,
        strides=(stride, 4),
    )
    return np.asarray(values, dtype=np.float64).copy()


def accessor_data(gltf: dict, binary: bytes, index: int) -> np.ndarray:
    accessor = gltf["accessors"][index]
    count = accessor["count"]
    if "bufferView" in accessor:
        return _dense_values(
            gltf, binary, accessor["bufferView"], accessor.get("byteOffset", 0), count
        )
    if "sparse" not in accessor:
        raise ValueError(f"accessor {index} has no data")
    sparse = accessor["sparse"]
    values = np.zeros((count, 3), dtype=np.float64)
    indices_accessor = {
        "bufferView": sparse["indices"]["bufferView"],
        "componentType": sparse["indices"]["componentType"],
        "count": sparse["count"],
    }
    view = gltf["bufferViews"][sparse["indices"]["bufferView"]]
    dtype = {5121: "<u1", 5123: "<u2", 5125: "<u4"}[indices_accessor["componentType"]]
    indices = np.ndarray(
        shape=(sparse["count"],),
        dtype=dtype,
        buffer=binary,
        offset=view.get("byteOffset", 0),
        strides=view.get("byteStride", np.dtype(dtype).itemsize),
    ).astype(np.int64)
    values[indices] = _dense_values(
        gltf, binary, sparse["values"]["bufferView"], 0, sparse["count"]
    )
    return values


def index_data(gltf: dict, binary: bytes, index: int) -> np.ndarray:
    accessor = gltf["accessors"][index]
    view = gltf["bufferViews"][accessor["bufferView"]]
    dtype = {5121: "<u1", 5123: "<u2", 5125: "<u4"}[accessor["componentType"]]
    offset = view.get("byteOffset", 0) + accessor.get("byteOffset", 0)
    stride = view.get("byteStride", np.dtype(dtype).itemsize)
    values = np.ndarray(
        shape=(accessor["count"],),
        dtype=dtype,
        buffer=binary,
        offset=offset,
        strides=stride,
    )
    return np.asarray(values, dtype=np.int64).copy()


def signed_volume(vertices: np.ndarray, triangles: np.ndarray) -> float:
    a, b, c = (vertices[triangles[:, i]] for i in range(3))
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


def waist_perimeter(vertices: np.ndarray, height: float) -> float:
    ring_y = 0.63 * height
    # Arms hang beside the torso in the exported pose; a narrow x window keeps
    # hands and arms out of the waist measurement.
    band = vertices[(np.abs(vertices[:, 1] - ring_y) < 0.02) & (np.abs(vertices[:, 0]) < 0.10)]
    if len(band) < 3:
        raise ValueError("no waist ring vertices")
    centre = band[:, [0, 2]].mean(axis=0)
    radii = np.linalg.norm(band[:, [0, 2]] - centre, axis=1)
    return float(2.0 * math.pi * radii.max() * 100.0)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("glb", type=Path)
    parser.add_argument(
        "--calibration",
        type=Path,
        default=REPO_ROOT / "data" / "twin-calibration.json",
    )
    args = parser.parse_args()

    gltf, binary = read_glb(args.glb)
    targeted = [
        mesh
        for mesh in gltf["meshes"]
        if len(mesh["primitives"][0].get("targets", [])) == len(EXPECTED_NAMES)
    ]
    body = next(
        (mesh for mesh in targeted if mesh.get("name") in {"body", "base.001"}),
        targeted[0] if targeted else None,
    )
    if body is None:
        raise ValueError("no morph-target body mesh in GLB")
    primitive = body["primitives"][0]
    position_index = primitive["attributes"]["POSITION"]
    base = accessor_data(gltf, binary, position_index)
    triangles = index_data(gltf, binary, primitive["indices"]).reshape(-1, 3)
    names = body.get("extras", {}).get("targetNames", [])
    if tuple(names) != EXPECTED_NAMES:
        raise ValueError(f"unexpected morph target names: {names}")

    height = float(base[:, 1].max())
    base_waist = waist_perimeter(base, height)
    base_volume = signed_volume(base, triangles)
    shape_keys = []
    for name, target in zip(names, primitive["targets"], strict=True):
        accessor_index = target["POSITION"] if isinstance(target, dict) else target
        values = accessor_data(gltf, binary, accessor_index)
        delta = values - base if np.abs(values).max() > 1.0 else values
        changed = signed_volume(base + delta, triangles) - base_volume
        kg_per_unit = round(abs(changed) * DENSITY[TISSUE[name]], 4)
        waist_delta = round(waist_perimeter(base + delta, height) - base_waist, 4)
        shape_keys.append(
            {
                "name": name,
                "region": REGIONS[name],
                "tissue": TISSUE[name],
                "kg_per_unit": kg_per_unit,
                "waist_cm_per_unit": waist_delta,
            }
        )
        print(f"{name:18s} kg={kg_per_unit:8.4f} waist_cm={waist_delta:8.4f}")

    calibration = json.loads(args.calibration.read_text(encoding="utf-8"))
    calibration["fixture"] = False
    calibration["reference"]["height_cm"] = round(height * 100, 2)
    calibration["reference"]["waist_cm"] = round(base_waist, 3)
    calibration["shape_keys"] = shape_keys
    taper = next(key for key in shape_keys if key["name"] == "waist_taper")
    calibration["waist_per_unit"] = taper["waist_cm_per_unit"]
    args.calibration.write_text(
        json.dumps(calibration, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"height_cm={height * 100:.2f} waist_cm={base_waist:.2f}")


if __name__ == "__main__":
    main()
