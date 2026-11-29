"""Build the Digital Twin GLB from the MakeHuman basemesh (offline, requires Blender + MPFB2).

Run with: blender -b -noaudio --python scripts/build_twin_asset_blender.py -- [output.glb]

The script is not part of CI. It needs MPFB2 installed as a Blender extension named
bl_ext.user_default.mpfb. All generated geometry derives from MakeHuman's CC0 basemesh.
"""

from __future__ import annotations

import importlib
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

MORPHS = (
    ("fat_global", 0.025),
    ("fat_abdomen", 0.025),
    ("fat_trunk", 0.025),
    ("fat_arm_l", 0.025),
    ("fat_arm_r", 0.025),
    ("fat_thigh_l", 0.025),
    ("fat_thigh_r", 0.025),
    ("muscle_global", 0.010),
    ("muscle_chest", 0.018),
    ("muscle_arm_l", 0.018),
    ("muscle_arm_r", 0.018),
    ("muscle_thigh_l", 0.018),
    ("muscle_thigh_r", 0.018),
    ("waist_taper", 0.012),
)

REGION_FACTORS: dict[str, dict[str, float]] = {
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
    "fat_abdomen": {"abdomen": 1.0},
    "fat_trunk": {"chest": 1.0, "hip": 0.5},
    "fat_arm_l": {"arm_l": 1.0},
    "fat_arm_r": {"arm_r": 1.0},
    "fat_thigh_l": {"thigh_l": 1.0},
    "fat_thigh_r": {"thigh_r": 1.0},
    "muscle_global": {
        "abdomen": 0.15,
        "chest": 0.15,
        "hip": 0.15,
        "arm_l": 0.15,
        "arm_r": 0.15,
        "thigh_l": 0.15,
        "thigh_r": 0.15,
    },
    "muscle_chest": {"chest": 1.0},
    "muscle_arm_l": {"arm_l": 1.0},
    "muscle_arm_r": {"arm_r": 1.0},
    "muscle_thigh_l": {"thigh_l": 1.0},
    "muscle_thigh_r": {"thigh_r": 1.0},
    "waist_taper": {"abdomen": -1.0, "hip": 0.35, "chest": 0.35},
}


def dynamic_import(suffix: str, key: str):
    for name in list(sys.modules):
        if name.endswith(suffix):
            return getattr(importlib.import_module(name), key)
    raise ValueError(f"no module ending in {suffix}")


def smoothstep(edge0: float, edge1: float, value: float) -> float:
    t = max(0.0, min(1.0, (value - edge0) / (edge1 - edge0)))
    return t * t * (3.0 - 2.0 * t)


def material(
    name: str, colour: tuple[float, float, float, float], roughness: float
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name=name)
    mat.diffuse_color = colour
    mat.use_nodes = True
    principled = mat.node_tree.nodes.get("Principled BSDF")
    if principled:
        principled.inputs["Base Color"].default_value = colour
        principled.inputs["Roughness"].default_value = roughness
        principled.inputs["Metallic"].default_value = 0.0
    return mat


def classify(vertex, height: float) -> str:
    x, _, z = vertex.co
    side = "l" if x < 0 else "r"
    ax = abs(x)
    if z < 0.10:
        return f"foot_{side}"
    if z < 0.45:
        return f"shin_{side}"
    if ax > 0.20 and z > 1.40:
        return f"hand_{side}"
    if ax > 0.19 and z > 0.72:
        return f"arm_{side}"
    if z < 0.93:
        return f"thigh_{side}"
    if z < 1.02:
        return "hip"
    if z < 1.08:
        return "abdomen"
    if z < 1.47:
        return "chest"
    if z < 1.54:
        return "neck"
    return "head"


def lower_arms(mesh: bpy.types.Object) -> None:
    """MPFB exports a T-pose; rotate the arm vertices down around the shoulders."""
    shoulder_z = 1.36
    shoulder_x = 0.17
    angle = math.radians(72.0)
    for vertex in mesh.data.vertices:
        x, y, z = vertex.co
        side = -1.0 if x < 0 else 1.0
        if abs(x) < shoulder_x or z < 0.72 or z > 1.48:
            continue
        blend = smoothstep(shoulder_x, shoulder_x + 0.06, abs(x))
        dx = x - side * shoulder_x
        dz = z - shoulder_z
        theta = -side * angle * blend
        new_x = dx * math.cos(theta) - dz * math.sin(theta)
        new_z = dx * math.sin(theta) + dz * math.cos(theta)
        vertex.co.x = side * shoulder_x + new_x
        vertex.co.z = shoulder_z + new_z


def add_derived_mesh(
    base: bpy.types.Object,
    name: str,
    predicate,
    offset: float,
    mat: bpy.types.Material,
) -> tuple[bpy.types.Object, list[int]] | None:
    keep = [poly for poly in base.data.polygons if predicate(poly)]
    if not keep:
        return None
    indices = sorted({index for poly in keep for index in poly.vertices})
    remap = {old: new for new, old in enumerate(indices)}
    vertices = [base.data.vertices[index].co.copy() for index in indices]
    faces = [[remap[index] for index in poly.vertices] for poly in keep]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    for index, vertex in enumerate(obj.data.vertices):
        normal = base.data.vertices[indices[index]].normal
        vertex.co += normal * offset
    obj.data.materials.append(mat)
    return obj, indices


def add_eyes(base: bpy.types.Object, mat: bpy.types.Material) -> None:
    groups = {group.name: group.index for group in base.vertex_groups}
    for side in ("l", "r"):
        group = groups.get(f"helper-{side}-eye")
        coords = []
        if group is not None:
            for vertex in base.data.vertices:
                if any(item.group == group and item.weight > 0.5 for item in vertex.groups):
                    coords.append(vertex.co.copy())
        if coords:
            centre = sum(coords, start=coords[0].copy() * 0) / len(coords)
        else:
            centre = Vector((-0.032 if side == "l" else 0.032, -0.078, 1.545))
        bpy.ops.mesh.primitive_uv_sphere_add(
            segments=12, ring_count=8, radius=0.010, location=centre
        )
        eye = bpy.context.object
        eye.name = f"eye_{side}"
        eye.data.materials.append(mat)


def main() -> None:
    args = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    output = Path(args[0]) if args else Path("apps/web/src/assets/body.glb")

    bpy.ops.preferences.addon_enable(module="bl_ext.user_default.mpfb")
    HumanService = dynamic_import("mpfb.services.humanservice", "HumanService")
    ExportService = dynamic_import("mpfb.services.exportservice", "ExportService")
    LocationService = dynamic_import("mpfb.services.locationservice", "LocationService")

    base = HumanService.create_human()
    lower_arms(base)
    ExportService.bake_modifiers_remove_helpers(
        base, bake_masks=True, bake_subdiv=True, remove_helpers=True, also_proxy=True
    )
    while base.data.shape_keys:
        base.shape_key_remove(base.data.shape_keys.key_blocks[-1])
    base.data.materials.clear()
    skin_material = material("skin", (0.78, 0.60, 0.48, 1.0), 0.72)
    base.data.materials.append(skin_material)

    height = max(vertex.co.z for vertex in base.data.vertices)
    print("BASE", len(base.data.vertices), len(base.data.polygons), "height", round(height, 4))

    underwear_material = material("underwear", (0.16, 0.20, 0.30, 1.0), 0.85)
    hair_material = material("hair", (0.12, 0.08, 0.06, 1.0), 0.90)
    eye_material = material("eyes", (0.25, 0.45, 0.65, 1.0), 0.20)

    def hip_predicate(poly):
        return 0.80 <= poly.center.z <= 0.95

    def scalp_predicate(poly):
        return poly.center.z > 1.56 and all(
            abs(base.data.vertices[index].co.x) < 0.13 for index in poly.vertices
        )

    underwear = add_derived_mesh(base, "underwear", hip_predicate, 0.004, underwear_material)
    hair = add_derived_mesh(base, "hair", scalp_predicate, 0.006, hair_material)
    add_eyes(base, eye_material)

    basis = base.shape_key_add(name="Basis", from_mix=False)
    base_keys = {"Basis": basis}
    regions = [classify(vertex, height) for vertex in base.data.vertices]
    for name, amplitude in MORPHS:
        key = base.shape_key_add(name=name, from_mix=False)
        base_keys[name] = key
        factors = REGION_FACTORS[name]
        for index, _vertex in enumerate(base.data.vertices):
            weight = factors.get(regions[index], 0.0)
            if not weight:
                key.data[index].co = basis.data[index].co.copy()
                continue
            x, y, z = basis.data[index].co
            centre_x = 0.0
            dx, dy = x - centre_x, y
            norm = math.hypot(dx, dy) or 1.0
            key.data[index].co = (
                x + dx / norm * amplitude * weight,
                y + dy / norm * amplitude * weight,
                z,
            )
        key.value = 0.0

    if underwear is not None:
        garment, sources = underwear
        garment_basis = garment.shape_key_add(name="Basis", from_mix=False)
        for name, _ in MORPHS:
            garment_key = garment.shape_key_add(name=name, from_mix=False)
            source_key = base_keys[name]
            for index, source in enumerate(sources):
                delta = source_key.data[source].co - basis.data[source].co
                garment_key.data[index].co = garment_basis.data[index].co + delta
            garment_key.value = 0.0

    helper = bpy.data.objects.get("Cube")
    if helper is not None:
        bpy.data.objects.remove(helper, do_unlink=True)
    selected = [base, *[obj for obj, _ in (underwear, hair) if obj is not None]]
    selected.extend(obj for obj in bpy.context.scene.objects if obj.name.startswith("eye_"))
    bpy.ops.object.select_all(action="DESELECT")
    for obj in selected:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = base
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
    print("HEIGHT_CM", round(height * 100, 2))
    print("MPFB_DATA", LocationService.get_mpfb_data("targets"))


if __name__ == "__main__":
    main()
