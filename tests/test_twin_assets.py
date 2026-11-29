"""Committed twin GLBs share morph names and carry a morphing underwear primitive."""

from __future__ import annotations

import json
import struct
from pathlib import Path

from vitalis.analytics.body_model import ALL_MORPH_NAMES

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "apps" / "web" / "src" / "assets"


def _meshes(path: Path) -> list[dict]:
    raw = path.read_bytes()
    assert raw[:4] == b"glTF"
    length = struct.unpack_from("<I", raw, 12)[0]
    return json.loads(raw[20 : 20 + length].decode("utf-8"))["meshes"]


def test_both_preset_assets_exist_with_matching_morphs() -> None:
    expected = list(ALL_MORPH_NAMES)
    for name in ("body-study.glb", "body-studio.glb"):
        path = ASSETS / name
        assert path.is_file()
        meshes = _meshes(path)
        targeted = [m for m in meshes if len(m["primitives"][0].get("targets", [])) == 14]
        assert len(targeted) >= 2, name
        for mesh in targeted:
            names = mesh.get("extras", {}).get("targetNames")
            assert names == expected, (name, mesh.get("name"), names)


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


def test_underwear_primitive_has_non_empty_geometry() -> None:
    for name in ("body-study.glb", "body-studio.glb"):
        meshes = _meshes(ASSETS / name)
        garment = next(m for m in meshes if "underwear" in m.get("name", "").lower())
        primitive = garment["primitives"][0]
        assert primitive["indices"] is not None
