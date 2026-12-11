"""Generate deterministic compact PBR .glb 3D assets for Spaceship Sim V3 via headless Blender.

Run with:
    blender --background --factory-startup --python tools/build_assets.py

Coordinate convention:
- Authors construct geometry in Blender space: +Y forward (nose), +X starboard, +Z dorsal.
- Exported via glTF 2.0 (export_yup=True), which maps into Godot space cleanly:
  -Z forward (nose), +X starboard, +Y dorsal.
"""
from __future__ import annotations

import math
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "cockpit" / "assets" / "models"


def _reset_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    for col in list(bpy.data.collections):
        bpy.data.collections.remove(col)


def _make_mat(name: str, color: tuple[float, float, float, float], metallic: float = 0.72,
              roughness: float = 0.42, emission: tuple[float, float, float, float] | None = None,
              emission_strength: float = 0.0) -> bpy.types.Material:
    if name in bpy.data.materials:
        return bpy.data.materials[name]
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        bsdf.inputs["Base Color"].default_value = color
        bsdf.inputs["Metallic"].default_value = metallic
        bsdf.inputs["Roughness"].default_value = roughness
        if emission is not None and "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = emission
            bsdf.inputs["Emission Strength"].default_value = emission_strength
    return mat


def _ensure_mats() -> dict[str, bpy.types.Material]:
    return {
        "armor_dark": _make_mat("ArmorDark", (0.09, 0.12, 0.17, 1.0), 0.78, 0.38),
        "armor_slate": _make_mat("ArmorSlate", (0.20, 0.25, 0.34, 1.0), 0.72, 0.42),
        "armor_light": _make_mat("ArmorLight", (0.44, 0.50, 0.60, 1.0), 0.68, 0.36),
        "mcrn_red": _make_mat("McrnRed", (0.68, 0.20, 0.16, 1.0), 0.50, 0.42),
        "tug_amber": _make_mat("TugAmber", (0.76, 0.44, 0.14, 1.0), 0.45, 0.46),
        "courier_violet": _make_mat("CourierViolet", (0.42, 0.36, 0.66, 1.0), 0.58, 0.35),
        "morrigan_teal": _make_mat("MorriganTeal", (0.14, 0.58, 0.46, 1.0), 0.55, 0.40),
        "recon_cyan": _make_mat("ReconCyan", (0.22, 0.62, 0.72, 1.0), 0.60, 0.34),
        "gunmetal": _make_mat("Gunmetal", (0.14, 0.16, 0.20, 1.0), 0.90, 0.28),
        "radiator": _make_mat("RadiatorPanel", (0.07, 0.08, 0.11, 1.0), 0.40, 0.65),
        "glow_cyan": _make_mat("GlowCyan", (0.35, 0.90, 0.95, 1.0), 0.1, 0.2,
                               (0.35, 0.92, 0.98, 1.0), 2.4),
        "glow_amber": _make_mat("GlowAmber", (0.95, 0.62, 0.22, 1.0), 0.1, 0.25,
                                (0.98, 0.62, 0.20, 1.0), 2.2),
        "glow_beacon": _make_mat("GlowBeacon", (1.0, 0.92, 0.68, 1.0), 0.05, 0.2,
                                 (1.0, 0.92, 0.68, 1.0), 3.0),
        "wreck_rust": _make_mat("WreckRust", (0.24, 0.16, 0.14, 1.0), 0.55, 0.78),
        "station_ring": _make_mat("StationRing", (0.34, 0.40, 0.48, 1.0), 0.65, 0.44),
    }


def _add_box(name: str, size: tuple[float, float, float], loc: tuple[float, float, float],
             mat: bpy.types.Material, rot_deg: tuple[float, float, float] = (0.0, 0.0, 0.0),
             taper_y: float = 1.0) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name + "_Mesh")
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    sx, sy, sz = size
    for v in bm.verts:
        v.co.x *= sx
        v.co.y *= sy
        v.co.z *= sz
        if taper_y != 1.0 and v.co.y > 0.0:
            v.co.x *= taper_y
            v.co.z *= taper_y
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    obj.location = Vector(loc)
    obj.rotation_euler = Euler([math.radians(a) for a in rot_deg], "XYZ")
    obj.data.materials.append(mat)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _add_cyl(name: str, r1: float, r2: float, depth: float, loc: tuple[float, float, float],
             mat: bpy.types.Material, axis: str = "Y", segs: int = 16,
             rot_deg: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name + "_Mesh")
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segs,
                          radius1=r1, radius2=r2, depth=depth)
    if axis == "Y":
        bmesh.ops.rotate(bm, verts=bm.verts, matrix=Matrix.Rotation(math.radians(-90.0), 3, "X"))
    elif axis == "X":
        bmesh.ops.rotate(bm, verts=bm.verts, matrix=Matrix.Rotation(math.radians(90.0), 3, "Y"))
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    obj.location = Vector(loc)
    obj.rotation_euler = Euler([math.radians(a) for a in rot_deg], "XYZ")
    obj.data.materials.append(mat)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _add_torus_ring(name: str, major_r: float, minor_r: float, loc: tuple[float, float, float],
                    mat: bpy.types.Material, axis: str = "Y", segs: int = 32,
                    ring_segs: int = 10) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name + "_Mesh")
    bm = bmesh.new()
    rings: list[list] = []
    for i in range(segs):
        theta = (i / segs) * math.tau
        ct, st = math.cos(theta), math.sin(theta)
        loop = []
        for j in range(ring_segs):
            phi = (j / ring_segs) * math.tau
            cp, sp = math.cos(phi), math.sin(phi)
            rx = (major_r + minor_r * cp) * ct
            ry = (major_r + minor_r * cp) * st
            rz = minor_r * sp
            if axis == "Y":
                co = Vector((rx, rz, ry))
            elif axis == "X":
                co = Vector((rz, rx, ry))
            else:
                co = Vector((rx, ry, rz))
            loop.append(bm.verts.new(co))
        rings.append(loop)
    for i in range(segs):
        ni = (i + 1) % segs
        for j in range(ring_segs):
            nj = (j + 1) % ring_segs
            bm.faces.new((rings[i][j], rings[ni][j], rings[ni][nj], rings[i][nj]))
    bm.normal_update()
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    obj.location = Vector(loc)
    obj.data.materials.append(mat)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _export_selected(out_path: Path, keep_names: set[str] | None = None) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.object.select_all(action="DESELECT")
    objs = list(bpy.context.scene.collection.objects)
    for o in objs:
        o.select_set(True)
    if keep_names is None and len(objs) > 1:
        bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.export_scene.gltf(
        filepath=str(out_path),
        export_format="GLB",
        use_selection=True,
        export_yup=True,
        export_materials="EXPORT",
    )


def _build_corvette(mats: dict[str, bpy.types.Material]) -> None:
    # Tall-spined Rocinante-class frigate/corvette (+Y nose)
    _add_box("Hull_Spine", (1.05, 3.2, 0.95), (0.0, 0.0, 0.0), mats["armor_slate"], taper_y=0.82)
    _add_box("Nose_Bow", (0.78, 1.55, 0.68), (0.0, 2.05, 0.0), mats["mcrn_red"], taper_y=0.58)
    _add_box("Upper_Deck", (0.64, 2.2, 0.26), (0.0, 0.25, 0.56), mats["armor_dark"], taper_y=0.75)
    _add_box("Railgun_Barrel", (0.14, 2.9, 0.14), (0.0, 1.75, 0.62), mats["gunmetal"])
    _add_box("Railgun_Shroud", (0.24, 1.35, 0.22), (0.0, 0.95, 0.62), mats["armor_light"])
    _add_box("Wing_Sponson_L", (0.48, 1.35, 0.34), (-0.75, -0.35, -0.05), mats["armor_dark"])
    _add_box("Wing_Sponson_R", (0.48, 1.35, 0.34), (0.75, -0.35, -0.05), mats["armor_dark"])
    _add_box("Drive_Aft_Collar", (0.98, 0.55, 0.92), (0.0, -1.75, 0.0), mats["armor_dark"])
    _add_cyl("Epstein_Bell", 0.52, 0.36, 0.72, (0.0, -2.25, 0.0), mats["gunmetal"], axis="Y", segs=18)
    _add_box("Nav_Strip_Fwd", (0.06, 0.55, 0.05), (0.0, 2.55, 0.36), mats["glow_cyan"])


def _build_heavy_tug(mats: dict[str, bpy.types.Material]) -> None:
    _add_box("Tug_Core", (1.55, 2.9, 1.15), (0.0, -0.1, 0.0), mats["armor_slate"])
    _add_box("Tug_Bumper_Fwd", (2.45, 0.75, 0.85), (0.0, 1.65, 0.0), mats["tug_amber"])
    _add_box("Grapple_Arm_L", (0.34, 2.4, 0.36), (-1.10, 1.20, 0.0), mats["gunmetal"])
    _add_box("Grapple_Arm_R", (0.34, 2.4, 0.36), (1.10, 1.20, 0.0), mats["gunmetal"])
    _add_cyl("Fuel_Drum_L", 0.36, 0.36, 2.0, (-0.82, -0.35, 0.42), mats["armor_light"], axis="Y", segs=14)
    _add_cyl("Fuel_Drum_R", 0.36, 0.36, 2.0, (0.82, -0.35, 0.42), mats["armor_light"], axis="Y", segs=14)
    _add_cyl("Main_Nozzle_L", 0.44, 0.32, 0.70, (-0.42, -1.95, 0.0), mats["gunmetal"], axis="Y", segs=16)
    _add_cyl("Main_Nozzle_R", 0.44, 0.32, 0.70, (0.42, -1.95, 0.0), mats["gunmetal"], axis="Y", segs=16)
    _add_box("Work_Beacon_Light", (0.32, 0.14, 0.14), (0.0, 1.98, 0.46), mats["glow_amber"])


def _build_lab_courier(mats: dict[str, bpy.types.Material]) -> None:
    _add_box("Courier_Hull", (0.95, 3.0, 0.75), (0.0, 0.0, 0.0), mats["armor_light"], taper_y=0.72)
    _add_box("Courier_Fairing", (0.68, 1.35, 0.50), (0.0, 1.95, 0.0), mats["courier_violet"], taper_y=0.50)
    _add_box("Sensor_Boom", (0.12, 1.9, 0.12), (0.0, 1.45, 0.45), mats["gunmetal"])
    _add_cyl("Science_Pod", 0.28, 0.28, 1.4, (0.0, -0.15, 0.45), mats["armor_dark"], axis="Y", segs=14)
    _add_cyl("Courier_Bell", 0.44, 0.28, 0.65, (0.0, -1.92, 0.0), mats["gunmetal"], axis="Y", segs=16)
    _add_box("Beacon_Trim", (0.40, 0.12, 0.06), (0.0, 2.35, 0.24), mats["glow_cyan"])


def _build_kestrel_recon(mats: dict[str, bpy.types.Material]) -> None:
    _add_box("Kestrel_Spine", (0.68, 3.1, 0.54), (0.0, 0.05, 0.0), mats["armor_dark"], taper_y=0.60)
    _add_box("Kestrel_Nose", (0.48, 1.45, 0.36), (0.0, 2.15, 0.0), mats["recon_cyan"], taper_y=0.38)
    _add_box("Wing_L", (1.15, 1.25, 0.08), (-0.82, -0.25, 0.0), mats["armor_slate"], rot_deg=(0.0, 0.0, -18.0))
    _add_box("Wing_R", (1.15, 1.25, 0.08), (0.82, -0.25, 0.0), mats["armor_slate"], rot_deg=(0.0, 0.0, 18.0))
    _add_box("Sensor_Fin", (0.09, 0.90, 0.56), (0.0, 0.70, 0.50), mats["recon_cyan"])
    _add_cyl("Kestrel_Bell", 0.36, 0.24, 0.60, (0.0, -1.85, 0.0), mats["gunmetal"], axis="Y", segs=16)
    _add_box("Recon_Optics", (0.18, 0.14, 0.10), (0.0, 2.75, 0.12), mats["glow_cyan"])


def _build_morrigan_patrol(mats: dict[str, bpy.types.Material]) -> None:
    _add_box("Morrigan_Body", (0.84, 3.05, 0.68), (0.0, 0.0, 0.0), mats["armor_slate"], taper_y=0.70)
    _add_box("Morrigan_Bow", (0.64, 1.45, 0.48), (0.0, 2.05, 0.0), mats["morrigan_teal"], taper_y=0.45)
    _add_box("Patrol_Wings", (2.25, 0.85, 0.12), (0.0, -0.55, -0.04), mats["armor_dark"])
    _add_box("Spinal_Rail", (0.13, 2.45, 0.13), (0.0, 1.65, 0.44), mats["gunmetal"])
    _add_cyl("Morrigan_Bell", 0.44, 0.30, 0.64, (0.0, -1.92, 0.0), mats["gunmetal"], axis="Y", segs=16)
    _add_box("Transponder_Bar", (0.28, 0.12, 0.06), (0.0, 2.45, 0.22), mats["glow_amber"])


def _build_bastion_gunship(mats: dict[str, bpy.types.Material]) -> None:
    _add_box("Bastion_Core", (1.65, 3.6, 1.25), (0.0, -0.1, 0.0), mats["armor_dark"], taper_y=0.88)
    _add_box("Bastion_Prow", (1.42, 1.75, 1.02), (0.0, 2.15, 0.0), mats["mcrn_red"], taper_y=0.68)
    _add_box("Twin_Rail_L", (0.18, 3.4, 0.18), (-0.36, 1.95, 0.66), mats["gunmetal"])
    _add_box("Twin_Rail_R", (0.18, 3.4, 0.18), (0.36, 1.95, 0.66), mats["gunmetal"])
    _add_box("Broadside_Armor", (2.85, 2.05, 0.36), (0.0, -0.25, 0.0), mats["armor_slate"])
    _add_cyl("Twin_Bell_L", 0.50, 0.36, 0.78, (-0.42, -2.35, 0.0), mats["gunmetal"], axis="Y", segs=16)
    _add_cyl("Twin_Bell_R", 0.50, 0.36, 0.78, (0.42, -2.35, 0.0), mats["gunmetal"], axis="Y", segs=16)
    _add_box("Bridge_Slit", (0.72, 0.16, 0.08), (0.0, 2.65, 0.46), mats["glow_amber"])


def _build_freighter(mats: dict[str, bpy.types.Material]) -> None:
    _add_box("Freighter_Truss", (0.75, 5.2, 0.65), (0.0, 0.0, 0.0), mats["gunmetal"])
    for idx, y_off in enumerate((-1.2, 0.2, 1.5)):
        cmat = mats["tug_amber"] if idx % 2 == 0 else mats["armor_light"]
        _add_box(f"Pod_L_{idx}", (0.85, 1.05, 0.85), (-0.82, y_off, 0.0), cmat)
        _add_box(f"Pod_R_{idx}", (0.85, 1.05, 0.85), (0.82, y_off, 0.0), mats["armor_slate"])
    _add_box("Bridge_Tower", (0.95, 0.90, 0.75), (0.0, 2.75, 0.35), mats["armor_light"])
    _add_cyl("Freighter_Drive", 0.60, 0.44, 0.85, (0.0, -2.95, 0.0), mats["gunmetal"], axis="Y", segs=16)


def _build_wreck_hulk(mats: dict[str, bpy.types.Material]) -> None:
    _add_box("Wreck_Spine", (1.20, 3.6, 0.85), (0.0, 0.0, 0.0), mats["wreck_rust"], rot_deg=(4.0, 12.0, -6.0))
    _add_box("Rib_Shear_1", (2.1, 0.25, 0.24), (-0.25, 0.75, 0.25), mats["gunmetal"], rot_deg=(0.0, 18.0, 22.0))
    _add_box("Rib_Shear_2", (1.8, 0.22, 0.22), (0.35, -0.85, -0.15), mats["wreck_rust"], rot_deg=(8.0, -25.0, -14.0))
    _add_box("Breach_Ember", (0.45, 0.65, 0.14), (0.15, 0.20, 0.38), mats["glow_amber"], rot_deg=(0.0, 14.0, 0.0))


def _build_nav_beacon(mats: dict[str, bpy.types.Material]) -> None:
    _add_cyl("Beacon_Mast", 0.26, 0.26, 5.2, (0.0, 0.0, 0.0), mats["armor_light"], axis="Z", segs=14)
    _add_cyl("Beacon_Core", 0.95, 0.95, 1.4, (0.0, 0.0, 0.0), mats["glow_beacon"], axis="Z", segs=16)
    _add_torus_ring("Beacon_Halo", 3.6, 0.16, (0.0, 0.0, 0.0), mats["glow_cyan"], axis="Y", segs=28, ring_segs=8)
    _add_torus_ring("Beacon_Cross", 2.8, 0.12, (0.0, 0.0, 0.0), mats["armor_slate"], axis="Z", segs=24, ring_segs=8)


def _build_belt_station(mats: dict[str, bpy.types.Material]) -> None:
    # Keep docking ring aligned near origin & nose (+Y / Godot -Z), plus rotating CentrifugeDrum child.
    _add_box("Station_Spine", (1.15, 11.5, 1.15), (0.0, -4.8, 0.0), mats["armor_dark"])
    _add_torus_ring("Dock_Collar", 1.85, 0.22, (0.0, 0.4, 0.0), mats["glow_cyan"], axis="Y", segs=28, ring_segs=8)
    _add_box("Guide_Rail_L", (0.22, 3.6, 0.22), (-2.15, -1.2, 0.0), mats["glow_amber"])
    _add_box("Guide_Rail_R", (0.22, 3.6, 0.22), (2.15, -1.2, 0.0), mats["glow_amber"])

    # Named sub-assembly rotated at runtime in Godot (CentrifugeDrum around axis=Y / Godot Z)
    drum = _add_torus_ring("CentrifugeDrum", 4.4, 0.56, (0.0, -5.2, 0.0), mats["station_ring"],
                           axis="Y", segs=32, ring_segs=10)
    # Parent 4 radial spokes & hub directly to CentrifugeDrum so rotating the drum spins the entire ring!
    for ang_deg in (0.0, 90.0, 180.0, 270.0):
        spoke = _add_box(f"DrumSpoke_{int(ang_deg)}", (0.24, 0.24, 8.6), (0.0, 0.0, 0.0),
                         mats["armor_slate"], rot_deg=(0.0, ang_deg, 0.0))
        spoke.parent = drum
    hub = _add_cyl("DrumHub", 1.1, 1.1, 1.4, (0.0, 0.0, 0.0), mats["armor_light"], axis="Y", segs=16)
    hub.parent = drum


def _build_bridge(kind: str, mats: dict[str, bpy.types.Material]) -> None:
    # Camera is at (0, 0, 0) looking +Y (Godot -Z). Keep |X| < 0.72, -0.34 < Z < 0.58 totally clear!
    if kind == "tug":
        frame_mat = mats["tug_amber"]
        trim_mat = mats["armor_light"]
        glow_mat = mats["glow_amber"]
        p_x = 1.18
        top_z = 0.68
    elif kind == "courier":
        frame_mat = mats["courier_violet"]
        trim_mat = mats["armor_slate"]
        glow_mat = mats["glow_cyan"]
        p_x = 1.06
        top_z = 0.62
    else:
        frame_mat = mats["armor_slate"]
        trim_mat = mats["mcrn_red"]
        glow_mat = mats["glow_cyan"]
        p_x = 1.12
        top_z = 0.64

    # Forward canopy left/right A-pillars + overhead header bar
    _add_box("Canopy_Pillar_L", (0.05, 0.06, 0.96), (-p_x, 1.04, 0.16), frame_mat, rot_deg=(0.0, -8.0, 0.0))
    _add_box("Canopy_Pillar_R", (0.05, 0.06, 0.96), (p_x, 1.04, 0.16), frame_mat, rot_deg=(0.0, 8.0, 0.0))
    _add_box("Canopy_Brow_Bar", (p_x * 2.08, 0.08, 0.05), (0.0, 1.02, top_z), frame_mat)
    _add_box("Glare_Shield_Rim", (p_x * 1.92, 0.10, 0.05), (0.0, 1.00, -0.36), trim_mat)

    # Overhead spine ceiling ribs (framing freelook up)
    _add_box("Overhead_Spine_L", (0.06, 1.15, 0.05), (-0.52, 0.45, top_z + 0.04), mats["armor_dark"])
    _add_box("Overhead_Spine_R", (0.06, 1.15, 0.05), (0.52, 0.45, top_z + 0.04), mats["armor_dark"])
    _add_box("Overhead_Crossbar", (2.10, 0.09, 0.05), (0.0, 0.18, top_z + 0.05), frame_mat)

    # Side coaming ribs & glowing ambient deck accents (framing freelook left/right)
    for side, sname in ((-1.0, "L"), (1.0, "R")):
        _add_box(f"Side_Bulkhead_{sname}", (0.14, 1.45, 0.48), (side * (p_x + 0.14), 0.35, -0.32), mats["armor_dark"])
        _add_box(f"Side_Handrail_{sname}", (0.04, 1.25, 0.04), (side * (p_x - 0.02), 0.42, -0.05), trim_mat)
        _add_box(f"Deck_Strip_{sname}", (0.02, 0.95, 0.02), (side * (p_x - 0.04), 0.45, -0.22), glow_mat)

    if kind == "tug":
        # Extra overhead gantry brace for Tug industrial cab
        _add_box("Tug_Gantry_Center", (0.04, 0.04, 0.14), (0.0, 1.00, top_z + 0.02), frame_mat)
    elif kind == "courier":
        # Sleek angled side winglet struts on Courier canopy
        _add_box("Courier_Corner_L", (0.34, 0.04, 0.04), (-p_x + 0.14, 1.02, top_z - 0.08), trim_mat, rot_deg=(0.0, 28.0, 0.0))
        _add_box("Courier_Corner_R", (0.34, 0.04, 0.04), (p_x - 0.14, 1.02, top_z - 0.08), trim_mat, rot_deg=(0.0, -28.0, 0.0))


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    builders = [
        ("corvette_escort.glb", lambda m: _build_corvette(m), None),
        ("heavy_tug.glb", lambda m: _build_heavy_tug(m), None),
        ("lab_courier.glb", lambda m: _build_lab_courier(m), None),
        ("kestrel_recon.glb", lambda m: _build_kestrel_recon(m), None),
        ("morrigan_patrol.glb", lambda m: _build_morrigan_patrol(m), None),
        ("bastion_gunship.glb", lambda m: _build_bastion_gunship(m), None),
        ("freighter_hull.glb", lambda m: _build_freighter(m), None),
        ("wreck_hulk.glb", lambda m: _build_wreck_hulk(m), None),
        ("nav_beacon.glb", lambda m: _build_nav_beacon(m), None),
        ("belt_station.glb", lambda m: _build_belt_station(m), {"CentrifugeDrum"}),
        ("bridge_corvette.glb", lambda m: _build_bridge("corvette", m), None),
        ("bridge_tug.glb", lambda m: _build_bridge("tug", m), None),
        ("bridge_courier.glb", lambda m: _build_bridge("courier", m), None),
    ]
    total_bytes = 0
    for filename, fn, keep in builders:
        _reset_scene()
        mats = _ensure_mats()
        fn(mats)
        target = OUT_DIR / filename
        _export_selected(target, keep_names=keep)
        sz = target.stat().st_size
        total_bytes += sz
        print(f"Built {target.relative_to(ROOT)} ({sz:,} bytes)")
    print(f"Total .glb assets: {len(builders)} files, {total_bytes / (1024 * 1024):.3f} MiB")


if __name__ == "__main__":
    main()
