"""High-poly hard-surface Blender 4.2 LTS modeling kit & LOD0-LOD2 hierarchy builder (ADR-041)."""
from __future__ import annotations

import math
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector, noise


def reset_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    for col in list(bpy.data.collections):
        bpy.data.collections.remove(col)


def _make_mat(name: str, color: tuple[float, float, float, float], metallic: float = 0.78,
              roughness: float = 0.36, emission: tuple[float, float, float, float] | None = None,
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


def ensure_materials() -> dict[str, bpy.types.Material]:
    return {
        "armor_dark": _make_mat("ArmorDark", (0.10, 0.13, 0.18, 1.0), 0.80, 0.38),
        "armor_slate": _make_mat("ArmorSlate", (0.24, 0.29, 0.38, 1.0), 0.76, 0.36),
        "armor_light": _make_mat("ArmorLight", (0.50, 0.56, 0.66, 1.0), 0.72, 0.32),
        "mcrn_red": _make_mat("McrnRed", (0.64, 0.18, 0.14, 1.0), 0.45, 0.42),
        "tug_amber": _make_mat("TugAmber", (0.76, 0.44, 0.12, 1.0), 0.42, 0.44),
        "courier_violet": _make_mat("CourierViolet", (0.40, 0.34, 0.64, 1.0), 0.55, 0.34),
        "morrigan_teal": _make_mat("MorriganTeal", (0.14, 0.56, 0.44, 1.0), 0.52, 0.38),
        "recon_cyan": _make_mat("ReconCyan", (0.18, 0.54, 0.66, 1.0), 0.58, 0.34),
        "gunmetal": _make_mat("Gunmetal", (0.14, 0.16, 0.20, 1.0), 0.92, 0.26),
        "copper_coil": _make_mat("CopperCoil", (0.78, 0.44, 0.22, 1.0), 0.94, 0.24),
        "radiator": _make_mat("RadiatorPanel", (0.07, 0.08, 0.11, 1.0), 0.48, 0.56),
        "glow_cyan": _make_mat("GlowCyan", (0.35, 0.92, 0.98, 1.0), 0.05, 0.18, (0.35, 0.94, 1.0, 1.0), 3.2),
        "glow_amber": _make_mat("GlowAmber", (0.98, 0.64, 0.22, 1.0), 0.05, 0.20, (1.0, 0.64, 0.20, 1.0), 2.8),
        "glow_plasma": _make_mat("GlowPlasma", (0.60, 0.88, 1.0, 1.0), 0.02, 0.10, (0.65, 0.92, 1.0, 1.0), 5.0),
        "glow_beacon": _make_mat("GlowBeacon", (1.0, 0.92, 0.70, 1.0), 0.05, 0.18, (1.0, 0.92, 0.68, 1.0), 3.6),
        "wreck_rust": _make_mat("WreckRust", (0.28, 0.17, 0.13, 1.0), 0.52, 0.80),
        "station_ring": _make_mat("StationRing", (0.38, 0.44, 0.52, 1.0), 0.68, 0.40),
        "station_solar": _make_mat("StationSolar", (0.08, 0.14, 0.28, 1.0), 0.82, 0.18),
        "bridge_frame": _make_mat("BridgeFrame", (0.14, 0.18, 0.24, 1.0), 0.70, 0.44),
        "bridge_deck": _make_mat("BridgeDeck", (0.11, 0.13, 0.17, 1.0), 0.78, 0.48),
        "bridge_pad": _make_mat("BridgePad", (0.16, 0.18, 0.21, 1.0), 0.15, 0.74),
        "asteroid_rock": _make_mat("AsteroidRock", (0.58, 0.55, 0.52, 1.0), 0.08, 0.88),
    }


def apply_box_uvs(bm: bmesh.types.BMesh, scale_m: float = 1.8) -> None:
    """Deterministic tri-planar box UV projection sized to real-world meters."""
    uv_layer = bm.loops.layers.uv.verify()
    inv = 1.0 / max(0.05, scale_m)
    for f in bm.faces:
        n = f.normal
        ax, ay, az = abs(n.x), abs(n.y), abs(n.z)
        for loop in f.loops:
            co = loop.vert.co
            if ax >= ay and ax >= az:
                u, v = co.y * inv, co.z * inv
            elif ay >= ax and ay >= az:
                u, v = co.x * inv, co.z * inv
            else:
                u, v = co.x * inv, co.y * inv
            loop[uv_layer].uv = (u, v)


def finalize_bmesh(name: str, bm: bmesh.types.BMesh, mat: bpy.types.Material,
                   loc: tuple[float, float, float] = (0.0, 0.0, 0.0),
                   rot_deg: tuple[float, float, float] = (0.0, 0.0, 0.0),
                   uv_scale: float = 1.8, smooth: bool = True,
                   parent: bpy.types.Object | None = None) -> bpy.types.Object:
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    apply_box_uvs(bm, uv_scale)
    mesh = bpy.data.meshes.new(name + "_Mesh")
    bm.to_mesh(mesh)
    bm.free()
    if smooth and len(mesh.polygons) > 0:
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
    obj = bpy.data.objects.new(name, mesh)
    obj.location = Vector(loc)
    obj.rotation_euler = Euler([math.radians(a) for a in rot_deg], "XYZ")
    obj.data.materials.append(mat)
    bpy.context.scene.collection.objects.link(obj)
    if parent is not None:
        obj.parent = parent
    return obj


def add_beveled_box(name: str, size: tuple[float, float, float], loc: tuple[float, float, float],
                    mat: bpy.types.Material, rot_deg: tuple[float, float, float] = (0.0, 0.0, 0.0),
                    bevel: float = 0.03, segments: int = 3, taper_y: float = 1.0,
                    uv_scale: float = 1.8, parent: bpy.types.Object | None = None) -> bpy.types.Object:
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
    if bevel > 0.0:
        b = min(bevel, min(abs(sx), abs(sy), abs(sz)) * 0.34)
        if b > 0.001:
            bmesh.ops.bevel(bm, geom=list(bm.edges), offset=b, offset_type="OFFSET",
                            segments=segments, profile=0.55, affect="EDGES", clamp_overlap=True)
    return finalize_bmesh(name, bm, mat, loc, rot_deg, uv_scale=uv_scale, parent=parent)


def add_lofted_hull(name: str, stations: list[tuple[float, float, float, float]],
                    mat: bpy.types.Material, sides: int = 12,
                    loc: tuple[float, float, float] = (0.0, 0.0, 0.0),
                    bevel: float = 0.025, uv_scale: float = 1.8,
                    parent: bpy.types.Object | None = None) -> bpy.types.Object:
    """Build chamfered multi-station octagonal/dodecagonal fuselage loft along +Y.
    Each station is (y_pos, half_width_x, half_height_z, chamfer_ratio [0.3..1.0]).
    """
    bm = bmesh.new()
    rings: list[list[bmesh.types.BMVert]] = []
    for y_pos, rx, rz, cham in stations:
        ring = []
        for i in range(sides):
            ang = (i / sides) * math.tau + (math.pi / sides)
            ca, sa = math.cos(ang), math.sin(ang)
            # Superellipse cross-section for crisp industrial aerospace hull flats + chamfered corners
            p = max(0.32, min(1.0, cham))
            px = math.copysign(abs(ca) ** p, ca) * rx
            pz = math.copysign(abs(sa) ** p, sa) * rz
            ring.append(bm.verts.new((px, y_pos, pz)))
        rings.append(ring)
    for r_i in range(len(rings) - 1):
        r0, r1 = rings[r_i], rings[r_i + 1]
        for j in range(sides):
            nj = (j + 1) % sides
            bm.faces.new((r0[j], r0[nj], r1[nj], r1[j]))
    bm.faces.new(list(reversed(rings[0])))
    bm.faces.new(rings[-1])
    if bevel > 0.0:
        bmesh.ops.bevel(bm, geom=list(bm.edges), offset=bevel, offset_type="OFFSET",
                        segments=2, profile=0.55, affect="EDGES", clamp_overlap=True)
    return finalize_bmesh(name, bm, mat, loc, uv_scale=uv_scale, parent=parent)


def add_lathe_profile(name: str, profile: list[tuple[float, float]], mat: bpy.types.Material,
                      loc: tuple[float, float, float] = (0.0, 0.0, 0.0),
                      rot_deg: tuple[float, float, float] = (0.0, 0.0, 0.0),
                      axis: str = "Y", segs: int = 32, cap_ends: bool = True,
                      uv_scale: float = 1.6, parent: bpy.types.Object | None = None) -> bpy.types.Object:
    """Revolve (axial_coord, radius) profile around chosen axis."""
    bm = bmesh.new()
    rings: list[list[bmesh.types.BMVert]] = []
    for ax_c, rad in profile:
        r = max(0.002, rad)
        ring = []
        for i in range(segs):
            ang = (i / segs) * math.tau
            c, s = math.cos(ang) * r, math.sin(ang) * r
            if axis == "Y":
                co = (c, ax_c, s)
            elif axis == "X":
                co = (ax_c, c, s)
            else:
                co = (c, s, ax_c)
            ring.append(bm.verts.new(co))
        rings.append(ring)
    for k in range(len(rings) - 1):
        r0, r1 = rings[k], rings[k + 1]
        for i in range(segs):
            ni = (i + 1) % segs
            bm.faces.new((r0[i], r0[ni], r1[ni], r1[i]))
    if cap_ends and len(rings) >= 2:
        bm.faces.new(list(reversed(rings[0])))
        bm.faces.new(rings[-1])
    return finalize_bmesh(name, bm, mat, loc, rot_deg, uv_scale=uv_scale, parent=parent)


def add_torus(name: str, major_r: float, minor_r: float, loc: tuple[float, float, float],
              mat: bpy.types.Material, axis: str = "Y", segs: int = 48, ring_segs: int = 16,
              uv_scale: float = 2.0, parent: bpy.types.Object | None = None) -> bpy.types.Object:
    bm = bmesh.new()
    rings: list[list[bmesh.types.BMVert]] = []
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
                co = (rx, rz, ry)
            elif axis == "X":
                co = (rz, rx, ry)
            else:
                co = (rx, ry, rz)
            loop.append(bm.verts.new(co))
        rings.append(loop)
    for i in range(segs):
        ni = (i + 1) % segs
        for j in range(ring_segs):
            nj = (j + 1) % ring_segs
            bm.faces.new((rings[i][j], rings[ni][j], rings[ni][nj], rings[i][nj]))
    return finalize_bmesh(name, bm, mat, loc, uv_scale=uv_scale, parent=parent)


def add_epstein_bell(prefix: str, loc: tuple[float, float, float], scale: float,
                     mats: dict[str, bpy.types.Material],
                     parent: bpy.types.Object | None = None) -> list[bpy.types.Object]:
    """High-poly parabolic magnetic-pinch fusion nozzle + cooling ribs + actuator struts + plasma throat."""
    objs: list[bpy.types.Object] = []
    # Outer parabolic bell profile along Y (aft is -Y)
    prof = [
        (0.32 * scale, 0.34 * scale),
        (0.18 * scale, 0.30 * scale),
        (0.02 * scale, 0.36 * scale),
        (-0.20 * scale, 0.48 * scale),
        (-0.46 * scale, 0.58 * scale),
        (-0.68 * scale, 0.64 * scale),
        (-0.72 * scale, 0.61 * scale),
        (-0.50 * scale, 0.51 * scale),
        (-0.18 * scale, 0.32 * scale),
        (0.10 * scale, 0.22 * scale),
    ]
    objs.append(add_lathe_profile(f"{prefix}_Bell", prof, mats["gunmetal"], loc, segs=36, parent=parent))
    # 3 toroidal magnetic containment coils around bell exterior
    for idx, (y_off, rad) in enumerate(((-0.08, 0.43), (-0.30, 0.54), (-0.54, 0.63))):
        cmat = mats["copper_coil"] if idx == 1 else mats["armor_light"]
        objs.append(add_torus(f"{prefix}_Coil_{idx}", rad * scale, 0.032 * scale,
                              (loc[0], loc[1] + y_off * scale, loc[2]), cmat, segs=36, ring_segs=12, parent=parent))
    # 6 radial structural stabilizer vanes & gimbal hydraulic cylinders
    for k in range(6):
        ang = (k / 6.0) * math.tau
        ca, sa = math.cos(ang), math.sin(ang)
        rx, rz = loc[0] + ca * 0.46 * scale, loc[2] + sa * 0.46 * scale
        objs.append(add_beveled_box(
            f"{prefix}_Vane_{k}", (0.05 * scale, 0.62 * scale, 0.14 * scale),
            (rx, loc[1] - 0.12 * scale, rz), mats["armor_dark"],
            rot_deg=(0.0, math.degrees(ang), 0.0), bevel=0.012 * scale, segments=2, parent=parent,
        ))
    # Inner incandescent magnetic-pinch plasma core disc
    objs.append(add_lathe_profile(
        f"{prefix}_ThroatGlow",
        [(0.06 * scale, 0.20 * scale), (-0.06 * scale, 0.24 * scale)],
        mats["glow_plasma"], loc, segs=24, parent=parent,
    ))
    return objs


def add_railgun_assembly(prefix: str, loc: tuple[float, float, float], length: float,
                         mats: dict[str, bpy.types.Material],
                         parent: bpy.types.Object | None = None) -> list[bpy.types.Object]:
    """Fixed 0-deg spinal electromagnetic railgun with parallel rails, copper induction coils & breech."""
    objs: list[bpy.types.Object] = []
    # Heavy armored breech & capacitor receiver
    objs.append(add_beveled_box(f"{prefix}_Breech", (0.28, length * 0.36, 0.24),
                                (loc[0], loc[1] - length * 0.22, loc[2]), mats["armor_dark"], bevel=0.025, parent=parent))
    # Twin parallel accelerator rails
    for side, sn in ((-0.058, "L"), (0.058, "R")):
        objs.append(add_beveled_box(f"{prefix}_Rail_{sn}", (0.038, length, 0.088),
                                    (loc[0] + side, loc[1] + length * 0.18, loc[2]), mats["gunmetal"], bevel=0.008, parent=parent))
    # Induction coils & structural collar rings spaced along the barrel
    n_coils = max(5, int(length * 2.4))
    for i in range(n_coils):
        t = -0.18 + (i / max(1, n_coils - 1)) * 0.80
        yc = loc[1] + length * t
        cmat = mats["copper_coil"] if i % 2 == 0 else mats["armor_light"]
        objs.append(add_beveled_box(f"{prefix}_Coil_{i}", (0.19, 0.065, 0.15),
                                    (loc[0], yc, loc[2]), cmat, bevel=0.012, segments=2, parent=parent))
    # Muzzle brake & glowing cyan magnetic charge rail strip
    objs.append(add_beveled_box(f"{prefix}_Muzzle", (0.21, 0.16, 0.16),
                                (loc[0], loc[1] + length * 0.66, loc[2]), mats["gunmetal"], bevel=0.018, parent=parent))
    objs.append(add_beveled_box(f"{prefix}_ChargeStrip", (0.022, length * 0.72, 0.022),
                                (loc[0], loc[1] + length * 0.20, loc[2] + 0.068), mats["glow_cyan"], bevel=0.004, parent=parent))
    return objs


def add_pdc_turret_pod(prefix: str, loc: tuple[float, float, float], mats: dict[str, bpy.types.Material],
                       scale: float = 1.0, flip_z: bool = False,
                       parent: bpy.types.Object | None = None) -> list[bpy.types.Object]:
    """40mm 6-barrel rotary PDC turret cupola + armored dome + ammunition drum."""
    objs: list[bpy.types.Object] = []
    sgn = -1.0 if flip_z else 1.0
    # Circular armored turret ring & cupola
    objs.append(add_lathe_profile(
        f"{prefix}_Base",
        [(0.0, 0.22 * scale), (0.08 * scale * sgn, 0.20 * scale), (0.14 * scale * sgn, 0.14 * scale)],
        mats["armor_dark"], loc, axis="Z", segs=24, parent=parent,
    ))
    # Sensor targeting blister + drum housing
    objs.append(add_beveled_box(f"{prefix}_Housing", (0.22 * scale, 0.30 * scale, 0.16 * scale),
                                (loc[0], loc[1] - 0.02 * scale, loc[2] + 0.14 * scale * sgn),
                                mats["armor_light"], bevel=0.02 * scale, segments=2, parent=parent))
    objs.append(add_beveled_box(f"{prefix}_Optics", (0.08 * scale, 0.06 * scale, 0.06 * scale),
                                (loc[0] + 0.09 * scale, loc[1] + 0.13 * scale, loc[2] + 0.16 * scale * sgn),
                                mats["glow_amber"], bevel=0.008 * scale, segments=2, parent=parent))
    # 6-barrel Gatling rotary cluster + barrel clamp rings
    for b in range(6):
        ang = (b / 6.0) * math.tau
        bx = loc[0] + math.cos(ang) * 0.036 * scale
        bz = loc[2] + 0.15 * scale * sgn + math.sin(ang) * 0.036 * scale
        objs.append(add_lathe_profile(
            f"{prefix}_Brl_{b}", [(0.0, 0.011 * scale), (0.42 * scale, 0.011 * scale)],
            mats["gunmetal"], (bx, loc[1] + 0.12 * scale, bz), axis="Y", segs=10, parent=parent,
        ))
    for cy in (0.24, 0.44):
        objs.append(add_torus(f"{prefix}_Clamp_{int(cy*100)}", 0.044 * scale, 0.011 * scale,
                              (loc[0], loc[1] + cy * scale, loc[2] + 0.15 * scale * sgn),
                              mats["armor_slate"], axis="Y", segs=18, ring_segs=8, parent=parent))
    return objs


def add_rcs_quad_blister(prefix: str, loc: tuple[float, float, float], mats: dict[str, bpy.types.Material],
                         side_x: float = 1.0, scale: float = 1.0,
                         parent: bpy.types.Object | None = None) -> list[bpy.types.Object]:
    """Corner RCS thruster pod with 4 flared vernier nozzles."""
    objs: list[bpy.types.Object] = []
    objs.append(add_beveled_box(f"{prefix}_Pod", (0.18 * scale, 0.30 * scale, 0.18 * scale),
                                loc, mats["armor_dark"], bevel=0.025 * scale, segments=2, parent=parent))
    noz_prof = [(0.0, 0.022 * scale), (0.09 * scale, 0.048 * scale)]
    dirs = [
        ("Out", (side_x * 0.09 * scale, 0.0, 0.0), "X", (0.0, 0.0, 0.0 if side_x > 0 else 180.0)),
        ("Up", (0.0, 0.0, 0.09 * scale), "Z", (0.0, 0.0, 0.0)),
        ("Dn", (0.0, 0.0, -0.09 * scale), "Z", (180.0, 0.0, 0.0)),
        ("Fwd", (0.0, 0.15 * scale, 0.0), "Y", (0.0, 0.0, 0.0)),
    ]
    for tag, off, ax, rot in dirs:
        objs.append(add_lathe_profile(
            f"{prefix}_Noz_{tag}", noz_prof, mats["gunmetal"],
            (loc[0] + off[0], loc[1] + off[1], loc[2] + off[2]),
            rot_deg=rot, axis=ax, segs=14, parent=parent,
        ))
    return objs


def add_radiator_wing(prefix: str, loc: tuple[float, float, float], span_x: float, length_y: float,
                      mats: dict[str, bpy.types.Material], side_x: float = 1.0,
                      parent: bpy.types.Object | None = None) -> list[bpy.types.Object]:
    """Articulated louver-ribbed thermal radiator panel with manifold boom & glowing heat-pipe edge."""
    objs: list[bpy.types.Object] = []
    cx = loc[0] + side_x * span_x * 0.5
    # Structural manifold boom + edge framing rails
    objs.append(add_beveled_box(f"{prefix}_Boom", (span_x, 0.08, 0.07), (cx, loc[1], loc[2]),
                                mats["armor_light"], bevel=0.012, segments=2, parent=parent))
    for y_end, tag in ((-length_y * 0.46, "Aft"), (length_y * 0.46, "Fwd")):
        objs.append(add_beveled_box(f"{prefix}_Rail_{tag}", (span_x * 0.96, 0.05, 0.055),
                                    (cx, loc[1] + y_end, loc[2]), mats["gunmetal"], bevel=0.008, segments=2, parent=parent))
    # Louvered dark carbon-thermal fins
    n_fins = max(5, int(length_y * 4.5))
    for i in range(n_fins):
        fy = loc[1] - length_y * 0.42 + (i / max(1, n_fins - 1)) * (length_y * 0.84)
        objs.append(add_beveled_box(f"{prefix}_Fin_{i}", (span_x * 0.90, 0.09, 0.022),
                                    (cx, fy, loc[2]), mats["radiator"], bevel=0.005, segments=1, parent=parent))
    return objs


def add_truss_bay(prefix: str, loc: tuple[float, float, float], width: float, length: float, height: float,
                  bays: int, mats: dict[str, bpy.types.Material],
                  parent: bpy.types.Object | None = None) -> list[bpy.types.Object]:
    """Open industrial space-frame girder bay along +Y with corner longerons & X-bracing."""
    objs: list[bpy.types.Object] = []
    hx, hy, hz = width * 0.5, length * 0.5, height * 0.5
    thick = max(0.032, min(width, height) * 0.085)
    for sx in (-1.0, 1.0):
        for sz in (-1.0, 1.0):
            objs.append(add_beveled_box(
                f"{prefix}_Long_{int(sx)}_{int(sz)}", (thick, length, thick),
                (loc[0] + sx * hx, loc[1], loc[2] + sz * hz), mats["gunmetal"], bevel=thick * 0.2, segments=2, parent=parent,
            ))
    step = length / max(1, bays)
    for b in range(bays + 1):
        yb = loc[1] - hy + b * step
        for sz in (-1.0, 1.0):
            objs.append(add_beveled_box(
                f"{prefix}_CrossH_{b}_{int(sz)}", (width + thick, thick * 0.8, thick * 0.8),
                (loc[0], yb, loc[2] + sz * hz), mats["armor_slate"], bevel=thick * 0.15, segments=1, parent=parent,
            ))
        for sx in (-1.0, 1.0):
            objs.append(add_beveled_box(
                f"{prefix}_CrossV_{b}_{int(sx)}", (thick * 0.8, thick * 0.8, height + thick),
                (loc[0] + sx * hx, yb, loc[2]), mats["armor_slate"], bevel=thick * 0.15, segments=1, parent=parent,
            ))
        if b < bays:
            ym = yb + step * 0.5
            diag_len = math.hypot(step, height)
            ang = math.degrees(math.atan2(height, step)) * (1.0 if b % 2 == 0 else -1.0)
            for sx in (-1.0, 1.0):
                objs.append(add_beveled_box(
                    f"{prefix}_Diag_{b}_{int(sx)}", (thick * 0.6, diag_len, thick * 0.6),
                    (loc[0] + sx * hx, ym, loc[2]), mats["armor_dark"],
                    rot_deg=(ang, 0.0, 0.0), bevel=thick * 0.12, segments=1, parent=parent,
                ))
    return objs


def add_docking_collar(prefix: str, loc: tuple[float, float, float], radius: float,
                       mats: dict[str, bpy.types.Material], axis: str = "Y",
                       parent: bpy.types.Object | None = None) -> list[bpy.types.Object]:
    """Beveled mechanical docking ring with 6 capture petals and alignment beacons."""
    objs: list[bpy.types.Object] = []
    objs.append(add_torus(f"{prefix}_Ring", radius, radius * 0.12, loc, mats["armor_light"],
                          axis=axis, segs=36, ring_segs=14, parent=parent))
    objs.append(add_torus(f"{prefix}_SealGlow", radius * 0.88, radius * 0.045, loc, mats["glow_cyan"],
                          axis=axis, segs=32, ring_segs=10, parent=parent))
    for k in range(6):
        ang = (k / 6.0) * math.tau
        ca, sa = math.cos(ang), math.sin(ang)
        if axis == "Y":
            ploc = (loc[0] + ca * radius * 0.96, loc[1] + radius * 0.14, loc[2] + sa * radius * 0.96)
            prot = (0.0, math.degrees(ang), 0.0)
            psz = (radius * 0.22, radius * 0.26, radius * 0.12)
        else:
            ploc = (loc[0] + ca * radius * 0.96, loc[1] + sa * radius * 0.96, loc[2] + radius * 0.14)
            prot = (0.0, 0.0, math.degrees(ang))
            psz = (radius * 0.22, radius * 0.12, radius * 0.26)
        objs.append(add_beveled_box(f"{prefix}_Petal_{k}", psz, ploc, mats["gunmetal"],
                                    rot_deg=prot, bevel=radius * 0.02, segments=2, parent=parent))
    return objs


def add_sensor_mast(prefix: str, loc: tuple[float, float, float], scale: float,
                    mats: dict[str, bpy.types.Material],
                    parent: bpy.types.Object | None = None) -> list[bpy.types.Object]:
    """Parabolic LIDAR dish, optical turret & whip comms antennas."""
    objs: list[bpy.types.Object] = []
    objs.append(add_beveled_box(f"{prefix}_Pylon", (0.12 * scale, 0.34 * scale, 0.34 * scale),
                                loc, mats["armor_dark"], bevel=0.016 * scale, segments=2, parent=parent))
    dish_prof = [(0.0, 0.03 * scale), (0.05 * scale, 0.14 * scale), (0.12 * scale, 0.24 * scale), (0.14 * scale, 0.23 * scale)]
    objs.append(add_lathe_profile(f"{prefix}_Dish", dish_prof, mats["armor_light"],
                                  (loc[0], loc[1] + 0.12 * scale, loc[2] + 0.22 * scale),
                                  axis="Y", segs=24, parent=parent))
    objs.append(add_lathe_profile(f"{prefix}_Feed", [(0.0, 0.012 * scale), (0.18 * scale, 0.026 * scale)],
                                  mats["copper_coil"], (loc[0], loc[1] + 0.16 * scale, loc[2] + 0.22 * scale),
                                  axis="Y", segs=12, parent=parent))
    for sx in (-0.09, 0.09):
        objs.append(add_lathe_profile(f"{prefix}_Whip_{int(sx*100)}", [(0.0, 0.008 * scale), (0.65 * scale, 0.004 * scale)],
                                      mats["gunmetal"], (loc[0] + sx * scale, loc[1] - 0.08 * scale, loc[2] + 0.14 * scale),
                                      axis="Z", segs=8, parent=parent))
    return objs


def add_socket(name: str, loc: tuple[float, float, float],
               parent: bpy.types.Object | None = None) -> bpy.types.Object:
    """Create a named glTF Empty hardpoint socket in native 1:1 Blender meters (+Y fwd, +X stbd, +Z up)."""
    emp = bpy.data.objects.new(name, None)
    emp.location = Vector(loc)
    emp.empty_display_type = "PLAIN_AXES"
    emp.empty_display_size = 0.5
    bpy.context.scene.collection.objects.link(emp)
    if parent is not None:
        emp.parent = parent
    return emp


def sim_to_blender(vec: tuple[float, float, float] | list[float]) -> tuple[float, float, float]:
    """Convert canonical Python sim offset (+X fwd, +Y port, +Z up) to Blender (+Y fwd, +X stbd, +Z up)."""
    return (-float(vec[1]), float(vec[0]), float(vec[2]))


def _measure_world_bounds(objs: list[bpy.types.Object]) -> tuple[Vector, Vector]:
    lo = Vector((1e18, 1e18, 1e18))
    hi = Vector((-1e18, -1e18, -1e18))
    for obj in objs:
        if obj.type != "MESH" or obj.data is None:
            continue
        mw = obj.matrix_world
        for v in obj.data.vertices:
            wp = mw @ v.co
            lo.x = min(lo.x, wp.x)
            lo.y = min(lo.y, wp.y)
            lo.z = min(lo.z, wp.z)
            hi.x = max(hi.x, wp.x)
            hi.y = max(hi.y, wp.y)
            hi.z = max(hi.z, wp.z)
    return lo, hi


def _reproject_object_uvs(obj: bpy.types.Object, uv_tile_m: float) -> None:
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    apply_box_uvs(bm, uv_tile_m)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()


def bake_objects_to_1to1_meters(
    objs: list[bpy.types.Object],
    target_extent: float,
    axis: str = "Y",
    uv_tile_m: float = 5.0,
    center_axes: tuple[bool, bool, bool] = (True, True, True),
    align_max_y: float | None = None,
) -> tuple[Vector, Vector]:
    """Uniformly rescale & bake vertices natively to 1:1 physical meters (scale=1.0) with meter-scaled UVs."""
    mesh_objs = [o for o in objs if o.type == "MESH"]
    if not mesh_objs:
        return Vector((0, 0, 0)), Vector((0, 0, 0))
    bpy.context.view_layer.update()
    lo, hi = _measure_world_bounds(mesh_objs)
    size = hi - lo
    if axis == "longest":
        raw_extent = max(size.x, size.y, size.z)
    elif axis == "Z":
        raw_extent = size.z
    elif axis == "X":
        raw_extent = size.x
    else:
        raw_extent = size.y
    factor = target_extent / max(1e-4, raw_extent)

    cx = (lo.x + hi.x) * 0.5 if center_axes[0] else 0.0
    cy = (lo.y + hi.y) * 0.5 if center_axes[1] else 0.0
    cz = (lo.z + hi.z) * 0.5 if center_axes[2] else 0.0

    # Bake every object's transform into local mesh vertices, apply uniform 1:1 scale & centering cleanly
    for obj in mesh_objs:
        mw = obj.matrix_world.copy()
        obj.matrix_world = Matrix.Identity(4)
        me = obj.data
        for v in me.vertices:
            wp = mw @ v.co
            nx = (wp.x - cx) * factor
            ny = (wp.y - cy) * factor
            nz = (wp.z - cz) * factor
            v.co = Vector((nx, ny, nz))
        me.update()

    if align_max_y is not None:
        _, hi2 = _measure_world_bounds(mesh_objs)
        dy = align_max_y - hi2.y
        for obj in mesh_objs:
            me = obj.data
            for v in me.vertices:
                v.co.y += dy
            me.update()

    for obj in mesh_objs:
        _reproject_object_uvs(obj, uv_tile_m)

    bpy.context.view_layer.update()
    return _measure_world_bounds(mesh_objs)


def _join_mesh_objects(objs: list[bpy.types.Object], name: str,
                       parent: bpy.types.Object | None = None) -> bpy.types.Object:
    mesh_objs = [o for o in objs if o.type == "MESH"]
    bpy.ops.object.select_all(action="DESELECT")
    for o in mesh_objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = mesh_objs[0]
    if len(mesh_objs) > 1:
        bpy.ops.object.join()
    joined = bpy.context.view_layer.objects.active
    joined.name = name
    if parent is None:
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    else:
        joined.parent = parent
    return joined


def _tri_count(obj: bpy.types.Object) -> int:
    deps = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(deps)
    me = ev.to_mesh()
    me.calc_loop_triangles()
    n = len(me.loop_triangles)
    ev.to_mesh_clear()
    return n


def build_lod_triplet(objs: list[bpy.types.Object], base_name: str,
                      target_lod0_min: int, target_lod1: int, target_lod2: int,
                      parent: bpy.types.Object | None = None,
                      target_lod0_max: int | None = None) -> tuple[bpy.types.Object, int, int, int]:
    """Join parts into LOD0 (clamped cleanly to hero budget) and decimate valid LOD1/LOD2."""
    lod0 = _join_mesh_objects(objs, f"{base_name}_LOD0", parent=parent)
    max_t0 = target_lod0_max if target_lod0_max is not None else max(target_lod0_min * 2, 44000)
    t0 = _tri_count(lod0)
    if t0 < target_lod0_min:
        sub = lod0.modifiers.new(name="HeroSmooth", type="SUBSURF")
        sub.levels = 1
        sub.render_levels = 1
        sub.subdivision_type = "SIMPLE"
        bpy.ops.object.select_all(action="DESELECT")
        lod0.select_set(True)
        bpy.context.view_layer.objects.active = lod0
        bpy.ops.object.modifier_apply(modifier=sub.name)
        t0 = _tri_count(lod0)
    if t0 > max_t0:
        mod0 = lod0.modifiers.new(name="LOD0Trim", type="DECIMATE")
        mod0.decimate_type = "COLLAPSE"
        mod0.ratio = max(0.25, float(max_t0 - 600) / float(t0))
        mod0.use_collapse_triangulate = True
        bpy.ops.object.select_all(action="DESELECT")
        lod0.select_set(True)
        bpy.context.view_layer.objects.active = lod0
        bpy.ops.object.modifier_apply(modifier=mod0.name)
        t0 = _tri_count(lod0)
    lod0.data.validate(verbose=False)

    def _make_decimated(src: bpy.types.Object, lname: str, target_tris: int) -> tuple[bpy.types.Object, int]:
        dup = src.copy()
        dup.data = src.data.copy()
        dup.name = lname
        bpy.context.scene.collection.objects.link(dup)
        if parent is not None:
            dup.parent = parent
        ratio = max(0.03, min(0.95, float(target_tris) / max(1.0, float(t0))))
        mod = dup.modifiers.new(name="LODDecimate", type="DECIMATE")
        mod.decimate_type = "COLLAPSE"
        mod.ratio = ratio
        mod.use_collapse_triangulate = True
        bpy.ops.object.select_all(action="DESELECT")
        dup.select_set(True)
        bpy.context.view_layer.objects.active = dup
        bpy.ops.object.modifier_apply(modifier=mod.name)
        dup.data.validate(verbose=False)
        return dup, _tri_count(dup)

    lod1, t1 = _make_decimated(lod0, f"{base_name}_LOD1", target_lod1)
    lod2, t2 = _make_decimated(lod0, f"{base_name}_LOD2", target_lod2)
    return lod0, t0, t1, t2


def build_asteroid_mesh(seed: int, mat: bpy.types.Material) -> tuple[int, int, int]:
    """Sculpt a high-poly displaced cratered Belt asteroid with LOD0/LOD1/LOD2."""
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=4, radius=1.0)
    rng_seed = seed * 137 + 19
    # Deterministic ellipsoidal eccentricity + ridge planes + 14 impact craters
    sx = 0.82 + ((seed * 37) % 100) / 220.0
    sy = 0.78 + ((seed * 53) % 100) / 200.0
    sz = 0.72 + ((seed * 71) % 100) / 230.0
    craters = []
    for c in range(14):
        th = ((seed * 17 + c * 97) % 360) * math.pi / 180.0
        ph = math.acos(max(-0.95, min(0.95, (((seed * 29 + c * 61) % 200) / 100.0) - 1.0)))
        cdir = Vector((math.sin(ph) * math.cos(th), math.sin(ph) * math.sin(th), math.cos(ph))).normalized()
        crad = 0.18 + ((seed * 11 + c * 43) % 100) / 380.0
        craters.append((cdir, crad))

    offset_v = Vector((seed * 1.73, seed * 2.31, seed * 0.91))
    for v in bm.verts:
        d = v.co.normalized()
        n1 = noise.noise(d * 2.1 + offset_v)
        n2 = noise.noise(d * 5.3 + offset_v * 1.7) * 0.42
        n3 = abs(noise.noise(d * 9.7 + offset_v * 2.3)) * 0.16
        disp = 1.0 + n1 * 0.24 + n2 * 0.14 - n3 * 0.08
        for cdir, crad in craters:
            ang_d = d.angle(cdir)
            if ang_d < crad * 1.35:
                u = ang_d / crad
                if u < 1.0:
                    disp -= 0.12 * (1.0 - u * u)
                else:
                    disp += 0.038 * math.exp(-((u - 1.05) / 0.16) ** 2)
        v.co = Vector((d.x * sx, d.y * sy, d.z * sz)) * max(0.45, disp)

    obj = finalize_bmesh(f"Asteroid_{seed:02d}", bm, mat, uv_scale=1.2, smooth=True)
    _, t0, t1, t2 = build_lod_triplet([obj], f"Asteroid_{seed:02d}", 3800, 1200, 360)
    return t0, t1, t2


def export_glb(out_path: Path) -> int:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.export_scene.gltf(
        filepath=str(out_path),
        export_format="GLB",
        use_selection=True,
        export_yup=True,
        export_materials="EXPORT",
        export_normals=True,
        export_texcoords=True,
        export_tangents=False,
    )
    return out_path.stat().st_size
