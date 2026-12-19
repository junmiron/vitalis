"""Committed twin GLBs keep morphs, fitted Studio clothes, eyes and overlays."""

from __future__ import annotations

import json
import struct
import sys
from pathlib import Path

import numpy as np

from vitalis.analytics.body_model import ALL_MORPH_NAMES

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from calibrate_twin_glb import accessor_data  # noqa: E402

ASSETS = ROOT / "apps" / "web" / "src" / "assets"
STUDY = ("body-study-masculine.glb", "body-study-feminine.glb")
STUDIO = ("body-studio-masculine.glb", "body-studio-feminine.glb")
HAIR = (
    "hair-short-masculine.glb",
    "hair-short-feminine.glb",
    "hair-long-masculine.glb",
    "hair-long-feminine.glb",
)
VARIANTS = (*STUDY, *STUDIO, *HAIR)


def _gltf(path: Path) -> dict:
    raw = path.read_bytes()
    assert raw[:4] == b"glTF"
    length = struct.unpack_from("<I", raw, 12)[0]
    return json.loads(raw[20 : 20 + length].decode("utf-8"))


def _meshes(path: Path) -> list[dict]:
    return _gltf(path)["meshes"]


def _names(path: Path) -> list[str]:
    return [mesh.get("name", "").lower() for mesh in _meshes(path)]


def _body_from_gltf(gltf: dict) -> dict:
    return next(m for m in gltf["meshes"] if m.get("name") == "body")


def _body(path: Path) -> dict:
    return _body_from_gltf(_gltf(path))


def _target_array(gltf: dict, binary: bytes, target: dict, base: np.ndarray) -> np.ndarray:
    assert isinstance(target, dict), f"glTF 2.0 target must be dict, got {type(target)}"
    index = target["POSITION"]
    values = _read_accessor(gltf, binary, index)
    return values - base if np.abs(values).max() > 1.0 else values


def _read_accessor(gltf: dict, binary: bytes, index: int) -> np.ndarray:
    return accessor_data(gltf, binary, index)


def test_all_assets_exist_with_matching_morphs() -> None:
    from vitalis.twin.deltas import read_glb_mesh

    expected = list(ALL_MORPH_NAMES)
    for name in VARIANTS:
        path = ASSETS / name
        assert path.is_file(), name
        gltf = _gltf(path)
        targeted = [
            mesh
            for mesh in gltf["meshes"]
            if len(mesh["primitives"][0].get("targets", [])) == len(expected)
        ]
        assert targeted, name
        for mesh in targeted:
            assert mesh.get("extras", {}).get("targetNames") == expected, name
            for target in mesh["primitives"][0]["targets"]:
                assert isinstance(target, dict) and "POSITION" in target, (name, target)
                acc = gltf["accessors"][target["POSITION"]]
                assert "min" in acc and "max" in acc, (name, target)
        if name in STUDY:
            _, _, morphs = read_glb_mesh(path, mesh_name="body")
            assert list(morphs.keys()) == expected, name
            assert all(float(np.abs(delta).max()) > 0.0 for delta in morphs.values()), name


def test_body_assets_have_no_hair_and_study_has_no_clothes() -> None:
    for name in STUDY:
        names = _names(ASSETS / name)
        assert not any(
            word in joined for joined in names for word in ("hair", "shorts", "top", "bra")
        ), name
    for name in STUDIO:
        assert "hair" not in _names(ASSETS / name), name


def test_studio_garments_and_hair_overlays() -> None:
    for name in STUDIO:
        names = _names(ASSETS / name)
        assert "shorts" in names, name
    assert "top" in _names(ASSETS / "body-studio-feminine.glb")
    for name in HAIR:
        assert _names(ASSETS / name) == ["hair"], name


def test_clothes_cover_the_body_and_carry_all_morphs() -> None:
    for name in STUDIO:
        gltf = _gltf(ASSETS / name)
        garment = next(m for m in gltf["meshes"] if m.get("name") == "shorts")
        assert len(garment["primitives"][0].get("targets", [])) == len(ALL_MORPH_NAMES)
        accessor = gltf["accessors"][garment["primitives"][0]["attributes"]["POSITION"]]
        low, high = accessor["min"][1], accessor["max"][1]
        assert low <= 0.85, (name, low)
        assert high >= 0.90, (name, high)


def test_eyes_are_layered_and_visible_from_the_front() -> None:
    for name in (*STUDY, *STUDIO):
        gltf = _gltf(ASSETS / name)
        materials = {m.get("name") for m in gltf.get("materials", [])}
        eye_meshes = [m for m in gltf["meshes"] if m.get("name", "").startswith("eye_")]
        if name in STUDY:
            assert len([m for m in gltf["meshes"] if m.get("name") == "eyes"]) == 1, name
            continue
        assert len(eye_meshes) == 6, (name, [m.get("name") for m in eye_meshes])
        assert {"sclera", "eyes", "pupil"} <= materials, name
        nodes = [n for n in gltf["nodes"] if str(n.get("name", "")).startswith("eye_")]
        for node in nodes:
            assert node["translation"][2] > 0.10, (name, node["translation"])


def test_studio_skin_is_tintable_and_embedded() -> None:
    gltf = _gltf(ASSETS / "body-studio-masculine.glb")
    skin = next(m for m in gltf["materials"] if m.get("name") == "skin")
    pbr = skin["pbrMetallicRoughness"]
    assert "baseColorTexture" in pbr
    assert pbr.get("baseColorFactor", [1, 1, 1, 1])[:3] == [1, 1, 1]
    assert gltf.get("images"), "no embedded textures"
    for image in gltf["images"]:
        assert "uri" not in image, "external image URI"


def test_morph_deltas_are_continuous_across_height_bands() -> None:
    for name in (*STUDIO, *HAIR):
        raw = (ASSETS / name).read_bytes()
        length = struct.unpack_from("<I", raw, 12)[0]
        gltf = json.loads(raw[20 : 20 + length].decode("utf-8"))
        binary = raw[20 + length + 8 :]
        body = _body_from_gltf(gltf) if name in STUDIO else gltf["meshes"][0]
        primitive = body["primitives"][0]
        base = _read_accessor(gltf, binary, primitive["attributes"]["POSITION"])
        names = body.get("extras", {}).get("targetNames", [])
        order = np.argsort(base[:, 1])
        for target_name in ("fat_abdomen", "fat_thigh_l", "waist_taper"):
            if target_name not in names:
                continue
            index = names.index(target_name)
            delta = _target_array(gltf, binary, primitive["targets"][index], base)
            magnitude = np.linalg.norm(delta, axis=1)
            means = np.array([band.mean() for band in np.array_split(magnitude[order], 40)])
            assert np.abs(np.diff(means)).max() < 0.02, (name, target_name)


def test_security_scanner_rejects_external_glb_uri(tmp_path: Path) -> None:
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    from security_review import _scan_glb_asset

    payload = json.dumps(
        {"asset": {"version": "2.0"}, "buffers": [{"uri": "https://example.com/b.bin"}]}
    ).encode()
    padded = payload + b" " * ((4 - len(payload) % 4) % 4)
    total = 12 + 8 + len(padded)
    glb = (
        struct.pack("<4sII", b"glTF", 2, total) + struct.pack("<I4s", len(padded), b"JSON") + padded
    )
    path = tmp_path / "bad.glb"
    path.write_bytes(glb)
    assert any(
        "external GLB buffers URI forbidden" in item for item in _scan_glb_asset(path, "bad.glb")
    )
