"""Build the Digital Twin GLB from the MakeHuman basemesh (offline, requires Blender + MPFB2).

Run with: blender -b -noaudio --python scripts/build_twin_asset_blender.py -- [output.glb]

The script is not part of CI. It needs MPFB2 installed as a Blender extension named
bl_ext.user_default.mpfb. All generated geometry derives from MakeHuman's CC0 basemesh;
optional garments come from locally extracted MakeHuman asset packs. The skin albedo is
generated locally so it carries no painted anatomy and can be tinted by the frontend.
"""

from __future__ import annotations

import importlib
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import closest_point_on_tri

MORPHS = (
    ("fat_global", 0.025),
    ("fat_abdomen", 0.025),
    ("fat_trunk", 0.025),
    ("fat_arm_l", 0.025),
    ("fat_arm_r", 0.025),
    ("fat_thigh_l", 0.025),
    ("fat_thigh_r", 0.025),
    ("muscle_global", 0.010),
    ("muscle_arm_l", 0.018),
    ("muscle_arm_r", 0.018),
    ("muscle_thigh_l", 0.018),
    ("muscle_thigh_r", 0.018),
    ("waist_taper", 0.012),
    ("hip_taper", 0.012),
)

# Small, deliberately conservative detail targets applied to the masculine presentation.
MASCULINE_TARGETS: dict[str, float] = {
    "breast-volume-vert-down": 0.85,
    "breast-dist-decr": 0.35,
    "torso-muscle-pectoral-incr": 0.35,
    "torso-muscle-dorsi-incr": 0.25,
    "head-square": 0.35,
    "head-scale-horiz-incr": 0.20,
    "chin-width-incr": 0.45,
    "chin-bones-incr": 0.30,
    "chin-jaw-drop-incr": 0.35,
    "nose-scale-depth-incr": 0.25,
}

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
    "muscle_arm_l": {"arm_l": 1.0},
    "muscle_arm_r": {"arm_r": 1.0},
    "muscle_thigh_l": {"thigh_l": 1.0},
    "muscle_thigh_r": {"thigh_r": 1.0},
    "waist_taper": {"abdomen": -1.0, "hip": 0.35, "chest": 0.35},
    "hip_taper": {"hip": 1.0, "abdomen": -0.25},
}


def dynamic_import(suffix: str, key: str):
    for name in list(sys.modules):
        if name.endswith(suffix):
            return getattr(importlib.import_module(name), key)
    raise ValueError(f"no module ending in {suffix}")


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


def neutral_skin_material(size: int = 512) -> bpy.types.Material:
    """A near-white, subtly varied albedo with no painted anatomy."""
    rng = np.random.default_rng(20261130)
    axis = np.linspace(0.0, 1.0, size, dtype=np.float64)
    u, v = np.meshgrid(axis, axis)
    variation = (
        0.018 * np.sin(u * 9.0) * np.sin(v * 7.0)
        + 0.010 * np.sin(u * 23.0 + v * 11.0)
        + 0.006 * rng.standard_normal((size, size))
    )
    tone = np.clip(0.96 + variation, 0.90, 1.0)
    pixels = np.empty((size, size, 4), dtype=np.float32)
    pixels[:, :, 0] = tone
    pixels[:, :, 1] = tone * 0.995
    pixels[:, :, 2] = tone * 0.985
    pixels[:, :, 3] = 1.0
    image = bpy.data.images.new("skin_neutral", width=size, height=size, alpha=True)
    image.colorspace_settings.name = "sRGB"
    image.pixels.foreach_set(pixels.reshape(-1))
    mat = material("skin", (1.0, 1.0, 1.0, 1.0), 0.78)
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    texture = nodes.new("ShaderNodeTexImage")
    texture.image = image
    texture.interpolation = "Linear"
    principled = nodes.get("Principled BSDF")
    links.new(texture.outputs["Color"], principled.inputs["Base Color"])
    return mat


def smoothstep(edge0: float, edge1: float, value: float) -> float:
    t = max(0.0, min(1.0, (value - edge0) / (edge1 - edge0)))
    return t * t * (3.0 - 2.0 * t)


def region_weights(vertex) -> dict[str, float]:
    """Continuous body-region weights; hard bands caused knee and waist breaks."""
    x, _y, z = vertex.co
    ax = abs(x)
    side = "l" if x < 0 else "r"
    foot = 1.0 - smoothstep(0.08, 0.14, z)
    shin = smoothstep(0.08, 0.14, z) * (1.0 - smoothstep(0.40, 0.50, z))
    thigh = smoothstep(0.40, 0.50, z) * (1.0 - smoothstep(0.88, 0.98, z))
    hip = smoothstep(0.88, 0.98, z) * (1.0 - smoothstep(1.00, 1.08, z))
    abdomen = smoothstep(1.00, 1.08, z) * (1.0 - smoothstep(1.08, 1.16, z))
    chest = smoothstep(1.08, 1.16, z) * (1.0 - smoothstep(1.42, 1.50, z))
    neck = smoothstep(1.42, 1.50, z) * (1.0 - smoothstep(1.50, 1.56, z))
    head = smoothstep(1.50, 1.56, z)
    arm = smoothstep(0.16, 0.22, ax) * smoothstep(0.70, 0.80, z) * (1.0 - smoothstep(1.50, 1.56, z))
    hand = arm * smoothstep(0.33, 0.40, ax)
    return {
        "head": head,
        "neck": neck,
        f"hand_{side}": hand,
        f"shin_{side}": shin,
        f"foot_{side}": foot,
        "abdomen": abdomen,
        "chest": chest,
        "hip": hip,
        f"arm_{side}": arm,
        f"thigh_{side}": thigh,
    }


def sculpt_pectorals(base: bpy.types.Object) -> None:
    """Small bilateral pectoral relief with a sternal valley (no breast mass)."""
    for vertex in base.data.vertices:
        x, y, z = vertex.co
        if abs(x) > 0.17 or not 1.16 <= z <= 1.38 or y > -0.075:
            continue
        lobe = math.exp(-(((abs(x) - 0.075) / 0.045) ** 2) - (((z - 1.27) / 0.065) ** 2))
        valley = math.exp(-((x / 0.025) ** 2) - (((z - 1.27) / 0.075) ** 2))
        vertex.co.y -= max(0.0, 0.012 * lobe - 0.004 * valley)


def offset_garment(obj: bpy.types.Object, amount: float = 0.0025) -> None:
    """Lift a fitted garment off the skin to stop poke-through at nonzero morphs."""
    obj.data.update()
    for vertex in obj.data.vertices:
        vertex.co += vertex.normal * amount
    obj.data.update()


def bake_modifiers(obj: bpy.types.Object) -> None:
    """Apply MASK/SUBSURF modifiers so the exported geometry matches the viewport."""
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    for modifier in list(obj.modifiers):
        if modifier.type not in {"MASK", "SUBSURF"}:
            continue
        try:
            bpy.ops.object.modifier_apply(modifier=modifier.name)
        except RuntimeError:
            obj.modifiers.remove(modifier)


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


def group_centroid(base: bpy.types.Object, name: str) -> Vector | None:
    groups = {group.name: group.index for group in base.vertex_groups}
    index = groups.get(name)
    if index is None:
        return None
    coords = [
        vertex.co.copy()
        for vertex in base.data.vertices
        if any(item.group == index and item.weight > 0.5 for item in vertex.groups)
    ]
    if not coords:
        return None
    return sum(coords, start=coords[0].copy() * 0) / len(coords)


def capture_eye_centres(base: bpy.types.Object) -> dict[str, Vector]:
    """Capture eye sockets before MPFB deletes the helper groups."""
    eyes: dict[str, Vector] = {}
    for side in ("l", "r"):
        centre = group_centroid(base, f"helper-{side}-eye")
        if centre is None:
            raise ValueError(f"missing helper-{side}-eye vertex group")
        eyes[side] = centre
    return eyes


def add_eyes(
    base: bpy.types.Object, materials: dict[str, bpy.types.Material], centres: dict[str, Vector]
) -> None:
    """Layered eye: fixed sclera, tinted iris and fixed pupil at the captured socket."""
    for side in ("l", "r"):
        centre = centres[side]
        front = Vector((0.0, -1.0, 0.0))
        for layer, radius, advance, flatten in (
            ("sclera", 0.013, 0.0, 1.0),
            ("iris", 0.0055, 0.0105, 0.40),
            ("pupil", 0.0024, 0.0125, 0.40),
        ):
            bpy.ops.mesh.primitive_uv_sphere_add(
                segments=16 if layer != "sclera" else 12,
                ring_count=8,
                radius=radius,
                location=centre + front * advance,
            )
            eye = bpy.context.object
            eye.name = f"eye_{side}_{layer}"
            eye.data.name = eye.name
            eye.scale.y = flatten
            bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
            eye.data.materials.append(materials[layer])


def rename_material(mat: bpy.types.Material, desired: str) -> None:
    """Force an exact material name; Blender otherwise appends .001 on conflict."""
    if mat.name == desired:
        return
    for other in list(bpy.data.materials):
        if other is not mat and other.name == desired:
            other.name = f"{desired}_unused"
    mat.name = desired


def configure_gltf_material(mat: bpy.types.Material) -> None:
    """Opaque albedo-only materials avoid glTF alpha-sort stripes on the body."""
    if mat.use_nodes:
        principled = mat.node_tree.nodes.get("Principled BSDF")
        if principled is not None:
            alpha = principled.inputs.get("Alpha")
            if alpha is not None:
                for link in list(alpha.links):
                    mat.node_tree.links.remove(link)
                alpha.default_value = 1.0
        for node in list(mat.node_tree.nodes):
            if node.type == "NORMAL_MAP":
                for link in list(node.outputs["Normal"].links):
                    mat.node_tree.links.remove(link)
    blend_method = getattr(mat, "blend_method", None)
    if blend_method is not None:
        mat.blend_method = "OPAQUE"
    render_method = getattr(mat, "surface_render_method", None)
    if render_method is not None:
        mat.surface_render_method = "DITHERED"


def downscale_images(max_size: int = 1024) -> None:
    """Keep embedded GLB textures small enough for a local web app."""
    for image in bpy.data.images:
        if image.source != "FILE":
            continue
        try:
            pixels = image.pixels
            _ = pixels[0]
        except (IndexError, RuntimeError):
            continue
        width, height = image.size
        if max(width, height) <= max_size:
            continue
        scale = max_size / max(width, height)
        image.scale(max(1, int(width * scale)), max(1, int(height * scale)))
        print("DOWNSCALED", image.name, image.size[:])


def find_asset(root: Path, filename: str) -> Path:
    matches = list(root.rglob(filename))
    if not matches:
        raise FileNotFoundError(f"{filename} not found under {root}")
    return matches[0]


def barycentric(point, a, b, c) -> tuple[float, float, float]:
    v0, v1, v2 = b - a, c - a, point - a
    d00, d01, d11 = v0.dot(v0), v0.dot(v1), v1.dot(v1)
    d20, d21 = v2.dot(v0), v2.dot(v1)
    denominator = d00 * d11 - d01 * d01
    if abs(denominator) < 1e-12:
        return 1.0, 0.0, 0.0
    v = (d11 * d20 - d01 * d21) / denominator
    w = (d00 * d21 - d01 * d20) / denominator
    u = 1.0 - v - w
    return max(0.0, u), max(0.0, v), max(0.0, w)


def transfer_morphs(base, basis, base_keys, garment) -> None:
    """Transfer the 14 body morphs to a fitted garment by nearest-surface interpolation."""
    vertices = [vertex.co.copy() for vertex in base.data.vertices]
    polygons = [tuple(poly.vertices) for poly in base.data.polygons]
    tree = BVHTree.FromPolygons(vertices, polygons, all_triangles=False, epsilon=0.0)
    garment_basis = garment.shape_key_add(name="Basis", from_mix=False)
    samples = []
    for vertex in garment.data.vertices:
        point = vertex.co
        _location, _normal, polygon_index, _distance = tree.find_nearest(point)
        poly = polygons[polygon_index]
        best = None
        for index in range(1, len(poly) - 1):
            a, b, c = vertices[poly[0]], vertices[poly[index]], vertices[poly[index + 1]]
            closest = closest_point_on_tri(point, a, b, c)
            distance = (point - closest).length
            if best is None or distance < best[0]:
                best = (distance, (poly[0], poly[index], poly[index + 1]), closest)
        assert best is not None
        samples.append((best[1], barycentric(best[2], *(vertices[i] for i in best[1]))))
    for name, _amplitude in MORPHS:
        key = garment.shape_key_add(name=name, from_mix=False)
        source = base_keys[name]
        for index, (triangle, weights) in enumerate(samples):
            delta = Vector((0.0, 0.0, 0.0))
            for vertex_index, weight in zip(triangle, weights, strict=True):
                if weight:
                    delta += (source.data[vertex_index].co - basis.data[vertex_index].co) * weight
            key.data[index].co = garment_basis.data[index].co + delta
        key.value = 0.0


def main() -> None:
    args = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    output = Path(args[0]) if args else Path("apps/web/src/assets/body.glb")

    bpy.ops.preferences.addon_enable(module="bl_ext.user_default.mpfb")
    HumanService = dynamic_import("mpfb.services.humanservice", "HumanService")
    ExportService = dynamic_import("mpfb.services.exportservice", "ExportService")
    LocationService = dynamic_import("mpfb.services.locationservice", "LocationService")
    HumanObjectProperties = dynamic_import(
        "mpfb.entities.objectproperties", "HumanObjectProperties"
    )
    TargetService = dynamic_import("mpfb.services.targetservice", "TargetService")

    parser = __import__("argparse").ArgumentParser(description=__doc__)
    parser.add_argument("output", nargs="?", default=str(output))
    parser.add_argument("--presentation", choices=("masculine", "feminine"), default="masculine")
    parser.add_argument("--assets-dir", type=Path, default=None)
    parser.add_argument("--underwear", type=Path, default=None)
    parser.add_argument("--top", type=Path, default=None)
    parsed = parser.parse_args(args)
    output = Path(parsed.output)

    feminine = parsed.presentation == "feminine"
    base = HumanService.create_human()
    base.data.name = "body"
    # MPFB encodes gender 0.0 as female and 1.0 as male.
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
        for name, weight in MASCULINE_TARGETS.items():
            path = TargetService.target_full_path(name)
            if path is None:
                raise ValueError(f"missing MakeHuman target {name}")
            TargetService.load_target(base, path, weight=weight, name=name)
    # Bake gender and detail targets into the mesh; otherwise removing shape keys
    # below would silently discard the entire presentation change.
    TargetService.bake_targets(base)
    if not feminine:
        sculpt_pectorals(base)
    eye_centres = capture_eye_centres(base)

    garments: list[tuple[bpy.types.Object, str]] = []
    assets = parsed.assets_dir
    if assets is not None:
        shorts = parsed.underwear or find_asset(
            assets,
            "mindfront_male_swimming_trunks_01.mhclo"
            if not feminine
            else "punkduck_female_short_jeans.mhclo",
        )
        garments.append(
            (
                HumanService.add_mhclo_asset(
                    str(shorts),
                    base,
                    material_type="GAMEENGINE",
                    set_up_rigging=False,
                    subdiv_levels=0,
                ),
                "shorts",
            )
        )
        if feminine:
            top = parsed.top or find_asset(assets, "wolgade_female_top_01.mhclo")
            garments.append(
                (
                    HumanService.add_mhclo_asset(
                        str(top),
                        base,
                        material_type="GAMEENGINE",
                        set_up_rigging=False,
                        subdiv_levels=0,
                    ),
                    "top",
                )
            )
    for obj, name in garments:
        bake_modifiers(obj)
        offset_garment(obj)
        obj.name = name
        obj.data.name = name

    # Refitting clothes adds a temporary shape key to the basemesh and leaves a
    # Basis key behind. Remove it so modifier baking uses the simple path.
    while base.data.shape_keys:
        base.shape_key_remove(base.data.shape_keys.key_blocks[-1])
    if not feminine:
        # Tighten the lower-jaw contour without changing the rest of the head.
        for vertex in base.data.vertices:
            x, y, z = vertex.co
            if 1.50 <= z <= 1.60 and y < -0.02 and abs(x) < 0.10:
                vertex.co.y = y + 0.004
                vertex.co.z = z + 0.003

    # MPFB adds a MASK per fitted garment to hide the skin underneath it. Baking
    # those onto our exported body leaves holes, so only keep the helper mask.
    for modifier in list(base.modifiers):
        if modifier.type == "MASK" and modifier.vertex_group.startswith("Delete."):
            base.modifiers.remove(modifier)
    ExportService.bake_modifiers_remove_helpers(
        base, bake_masks=True, bake_subdiv=True, remove_helpers=True, also_proxy=True
    )
    while base.data.shape_keys:
        base.shape_key_remove(base.data.shape_keys.key_blocks[-1])

    skin = neutral_skin_material()
    rename_material(skin, "skin")
    configure_gltf_material(skin)
    base.data.materials.clear()
    base.data.materials.append(skin)

    for obj, _name in garments:
        for mat in obj.data.materials:
            if mat is not None:
                configure_gltf_material(mat)

    height = max(vertex.co.z for vertex in base.data.vertices)
    print("BASE", len(base.data.vertices), len(base.data.polygons), "height", round(height, 4))

    sclera_material = material("sclera", (0.95, 0.95, 0.93, 1.0), 0.25)
    iris_material = material("eyes", (0.25, 0.45, 0.65, 1.0), 0.20)
    pupil_material = material("pupil", (0.01, 0.01, 0.01, 1.0), 0.15)
    for mat, name in (
        (sclera_material, "sclera"),
        (iris_material, "eyes"),
        (pupil_material, "pupil"),
    ):
        rename_material(mat, name)
        configure_gltf_material(mat)
    add_eyes(
        base,
        {"sclera": sclera_material, "iris": iris_material, "pupil": pupil_material},
        eye_centres,
    )

    basis = base.shape_key_add(name="Basis", from_mix=False)
    base_keys = {"Basis": basis}
    weights = [region_weights(vertex) for vertex in base.data.vertices]
    for name, amplitude in MORPHS:
        key = base.shape_key_add(name=name, from_mix=False)
        base_keys[name] = key
        factors = REGION_FACTORS[name]
        for index, _vertex in enumerate(base.data.vertices):
            weight = sum(
                factors.get(region, 0.0) * value for region, value in weights[index].items()
            )
            if not weight:
                key.data[index].co = basis.data[index].co.copy()
                continue
            x, y, z = basis.data[index].co
            dx, dy = x, y
            norm = math.hypot(dx, dy) or 1.0
            key.data[index].co = (
                x + dx / norm * amplitude * weight,
                y + dy / norm * amplitude * weight,
                z,
            )
        key.value = 0.0

    for obj, _name in garments:
        transfer_morphs(base, basis, base_keys, obj)

    helper = bpy.data.objects.get("Cube")
    if helper is not None:
        bpy.data.objects.remove(helper, do_unlink=True)
    selected = [base, *[obj for obj, _ in garments]]
    selected.extend(obj for obj in bpy.context.scene.objects if obj.name.startswith("eye_"))
    bpy.ops.object.select_all(action="DESELECT")
    for obj in selected:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = base
    for mat in base.data.materials:
        if mat is not None:
            rename_material(mat, "skin")
            configure_gltf_material(mat)
    downscale_images()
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
    print("GARMENTS", [name for _obj, name in garments])
    print("MPFB_DATA", LocationService.get_mpfb_data("targets"))


if __name__ == "__main__":
    main()
