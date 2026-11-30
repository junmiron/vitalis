"""Build a hair-only overlay GLB from a MakeHuman hair asset (offline, Blender + MPFB2).

Run with:
  blender -b -noaudio --python scripts/build_twin_hair_blender.py -- hair-short-masculine.glb \
      --presentation masculine --assets-dir <extracted packs> --style short

Hair assets are CC0 from the MakeHuman hair01 pack. No model files are committed.
"""

from __future__ import annotations

import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_twin_asset_blender as body  # noqa: E402


def main() -> None:
    args = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", nargs="?", default="apps/web/src/assets/hair-short-masculine.glb")
    parser.add_argument("--presentation", choices=("masculine", "feminine"), default="masculine")
    parser.add_argument("--assets-dir", type=Path, required=True)
    parser.add_argument("--style", choices=("short", "long"), default="short")
    parsed = parser.parse_args(args)
    output = Path(parsed.output)

    bpy.ops.preferences.addon_enable(module="bl_ext.user_default.mpfb")
    HumanService = body.dynamic_import("mpfb.services.humanservice", "HumanService")
    ExportService = body.dynamic_import("mpfb.services.exportservice", "ExportService")
    HumanObjectProperties = body.dynamic_import(
        "mpfb.entities.objectproperties", "HumanObjectProperties"
    )
    TargetService = body.dynamic_import("mpfb.services.targetservice", "TargetService")

    feminine = parsed.presentation == "feminine"
    base = HumanService.create_human()
    base.data.name = "body"
    HumanObjectProperties.set_value("gender", 0.0 if feminine else 1.0, entity_reference=base)
    TargetService.reapply_macro_details(base)
    macro_keys = [key.name for key in base.data.shape_keys.key_blocks if key.name.startswith("$md")]
    has_female = any("$fe" in name for name in macro_keys)
    has_male = any("$ma" in name for name in macro_keys)
    if feminine and (not has_female or has_male):
        raise ValueError(f"feminine macro targets are not female: {macro_keys}")
    if not feminine and (not has_male or has_female):
        raise ValueError(f"masculine macro targets are not male: {macro_keys}")
    if not feminine:
        for name, weight in body.MASCULINE_TARGETS.items():
            path = TargetService.target_full_path(name)
            if path is None:
                raise ValueError(f"missing MakeHuman target {name}")
            TargetService.load_target(base, path, weight=weight, name=name)
    TargetService.bake_targets(base)
    if not feminine:
        body.sculpt_pectorals(base)
    # Match the body asset's final jaw contour before fitting the hair.
    for vertex in base.data.vertices:
        x, y, z = vertex.co
        if 1.50 <= z <= 1.60 and y < -0.02 and abs(x) < 0.10:
            vertex.co.y = y + 0.004
            vertex.co.z = z + 0.003

    filename = (
        "cortu_short_messy_hair.mhclo" if parsed.style == "short" else "toigo_blunt_bob.mhclo"
    )
    path = body.find_asset(parsed.assets_dir, filename)
    hair = HumanService.add_mhclo_asset(
        str(path),
        base,
        asset_type="hair",
        material_type="GAMEENGINE",
        set_up_rigging=False,
        subdiv_levels=0,
    )
    body.bake_modifiers(hair)
    hair.name = "hair"
    hair.data.name = "hair"
    for mat in hair.data.materials:
        if mat is not None:
            body.rename_material(mat, "hair")
            body.configure_gltf_material(mat)

    while base.data.shape_keys:
        base.shape_key_remove(base.data.shape_keys.key_blocks[-1])
    ExportService.bake_modifiers_remove_helpers(
        base, bake_masks=True, bake_subdiv=True, remove_helpers=True, also_proxy=False
    )
    while base.data.shape_keys:
        base.shape_key_remove(base.data.shape_keys.key_blocks[-1])

    basis = base.shape_key_add(name="Basis", from_mix=False)
    base_keys = {"Basis": basis}
    weights = [body.region_weights(vertex) for vertex in base.data.vertices]
    for name, amplitude in body.MORPHS:
        key = base.shape_key_add(name=name, from_mix=False)
        base_keys[name] = key
        factors = body.REGION_FACTORS[name]
        for index, _vertex in enumerate(base.data.vertices):
            weight = sum(
                factors.get(region, 0.0) * value for region, value in weights[index].items()
            )
            if not weight:
                key.data[index].co = basis.data[index].co.copy()
                continue
            x, y, z = basis.data[index].co
            dx, dy = x, y
            norm = (dx * dx + dy * dy) ** 0.5 or 1.0
            key.data[index].co = (
                x + dx / norm * amplitude * weight,
                y + dy / norm * amplitude * weight,
                z,
            )
        key.value = 0.0
    body.transfer_morphs(base, basis, base_keys, hair)

    bpy.ops.object.select_all(action="DESELECT")
    hair.select_set(True)
    bpy.context.view_layer.objects.active = hair
    body.downscale_images()
    output.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.export_scene.gltf(
        filepath=str(output),
        export_format="GLB",
        use_selection=True,
        export_apply=False,
        export_morph=True,
        export_morph_normal=False,
        export_materials="EXPORT",
        export_yup=True,
    )
    print("WROTE", output, output.stat().st_size)
    print("HAIR", parsed.style, parsed.presentation)


if __name__ == "__main__":
    main()
