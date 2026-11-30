"""Build an Anny-driven Studio candidate GLB and approval renders (offline, Blender).

Run with:
  blender -b -noaudio --python scripts/build_anny_studio_candidate.py -- \
    --presentation masculine \
    --input apps/web/src/assets/body-studio-masculine.glb \
    --deltas var/anny-studio-deltas/masculine \
    --output var/twin-studio-candidates/body-studio-masculine.glb \
    --render-dir var/twin-studio-candidates/renders

The committed Studio asset is untouched. Anny-derived deltas replace the body
morph targets and are transferred to the fitted garments with the existing
``transfer_morphs`` helper. Requires no MPFB addon or asset packs.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
from build_twin_asset_blender import MORPHS, transfer_morphs  # noqa: E402

MORPH_NAMES = [name for name, _amplitude in MORPHS]


def _clear_shape_keys(obj) -> None:
    if obj.data.shape_keys is None:
        return
    for key in reversed(list(obj.data.shape_keys.key_blocks)):
        obj.shape_key_remove(key)


def _body_object():
    candidates = [
        obj
        for obj in bpy.context.scene.objects
        if obj.type == "MESH" and obj.data.name.lower().startswith("body")
    ]
    if len(candidates) != 1:
        raise RuntimeError(f"Expected one body object, got {[obj.name for obj in candidates]}")
    return candidates[0]


def _set_body_deltas(body, deltas_dir: Path) -> dict[str, object]:
    keys = body.data.shape_keys
    if keys is None:
        raise RuntimeError("Imported body has no morph targets")
    basis = keys.key_blocks[0]
    actual = [key.name for key in keys.key_blocks[1:]]
    if actual != MORPH_NAMES:
        raise RuntimeError(f"Morph order mismatch: {actual}")
    for name in MORPH_NAMES:
        source = np.load(deltas_dir / f"{name}.npy").reshape(-1, 3).astype(np.float32)
        delta = np.column_stack((source[:, 0], -source[:, 2], source[:, 1]))
        if len(delta) != len(basis.data):
            raise RuntimeError(f"{name}: {len(delta)} deltas for {len(basis.data)} vertices")
        base = np.empty(len(basis.data) * 3, dtype=np.float32)
        basis.data.foreach_get("co", base)
        target = (base.reshape(-1, 3) + delta).reshape(-1)
        keys.key_blocks[1 + MORPH_NAMES.index(name)].data.foreach_set("co", target)
    return {name: keys.key_blocks[1 + index] for index, name in enumerate(MORPH_NAMES)}


def _render_level(body, garments, render_dir: Path, level: float) -> None:
    for obj in [body, *garments]:
        if obj.data.shape_keys is None:
            continue
        for key in obj.data.shape_keys.key_blocks[1:]:
            key.value = level
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "SINGLE"
    scene.display.shading.single_color = (0.16, 0.20, 0.27)
    scene.display.shading.show_shadows = True
    scene.render.resolution_x = 480
    scene.render.resolution_y = 720
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    camera_data = bpy.data.cameras.new("approval-camera")
    camera = bpy.data.objects.new("approval-camera", camera_data)
    scene.collection.objects.link(camera)
    scene.camera = camera
    target = Vector((0.0, 0.0, 0.9))
    for view, position in (
        ("front", Vector((0.0, -3.2, 0.9))),
        ("side", Vector((3.2, 0.0, 0.9))),
        ("rear", Vector((0.0, 3.2, 0.9))),
    ):
        camera.location = position
        direction = target - position
        camera.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
        camera_data.type = "ORTHO"
        camera_data.ortho_scale = 2.2
        scene.render.filepath = str(render_dir / f"level-{level:.1f}" / f"view-{view}.png")
        (render_dir / f"level-{level:.1f}").mkdir(parents=True, exist_ok=True)
        bpy.ops.render.render(write_still=True)
    bpy.data.objects.remove(camera, do_unlink=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--presentation", choices=("masculine", "feminine"), required=True)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--deltas", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--render-dir", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1 :])

    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    bpy.ops.import_scene.gltf(filepath=str(args.input))

    body = _body_object()
    body_keys = _set_body_deltas(body, args.deltas)
    basis = body.data.shape_keys.key_blocks[0]
    garments = [
        obj
        for obj in bpy.context.scene.objects
        if obj.name.startswith("shorts") or obj.name.startswith("top")
    ]
    for garment in garments:
        _clear_shape_keys(garment)
        transfer_morphs(body, basis, body_keys, garment)

    for level in (0.0, 0.3, 0.6, 1.0):
        _render_level(body, garments, args.render_dir, level)

    for obj in [body, *garments]:
        for key in obj.data.shape_keys.key_blocks[1:]:
            key.value = 0.0
    args.output.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.object.select_all(action="DESELECT")
    for obj in [body, *garments]:
        obj.select_set(True)
    for obj in bpy.context.scene.objects:
        if obj.name.startswith("eye_"):
            obj.select_set(True)
    bpy.context.view_layer.objects.active = body
    bpy.ops.export_scene.gltf(
        filepath=str(args.output),
        export_format="GLB",
        use_selection=True,
        export_apply=False,
        export_morph=True,
        export_morph_normal=False,
        export_materials="EXPORT",
        export_yup=True,
    )
    summary = {
        "presentation": args.presentation,
        "output": str(args.output),
        "bytes": args.output.stat().st_size,
        "morph_names": MORPH_NAMES,
        "garments": [obj.name for obj in garments],
    }
    print("CANDIDATE_JSON " + json.dumps(summary))


if __name__ == "__main__":
    main()
