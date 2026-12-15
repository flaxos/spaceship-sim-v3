"""High-poly hard-surface 1:1 meter builders for all 6 hulls, stations, cargo pods, wrecks, beacons, asteroids & 3-class bridges (ADR-076).

Canonical coordinate convention:
- Blender build space: 1.0 unit = 1.0 meter; +Y forward (nose), +X starboard, +Z dorsal.
- glTF 2.0 (export_yup=True) maps into Godot space cleanly: -Z forward (nose), +X starboard, +Y dorsal.
"""
from __future__ import annotations

import math
import bpy
from mathutils import Vector

from flight_lab.scale_registry import STRUCTURE_GEOMETRY, hull_geometry

from .mesh_kit import (
    add_beveled_box,
    add_docking_collar,
    add_epstein_bell,
    add_lathe_profile,
    add_lofted_hull,
    add_pdc_turret_pod,
    add_radiator_wing,
    add_railgun_assembly,
    add_rcs_quad_blister,
    add_sensor_mast,
    add_socket,
    add_torus,
    add_truss_bay,
    bake_objects_to_1to1_meters,
    build_asteroid_mesh,
    build_lod_triplet,
    sim_to_blender,
)


def _hull_armor_ribs(prefix: str, y_positions: list[float], half_w: float, half_h: float,
                     mat: bpy.types.Material, parent: bpy.types.Object | None = None) -> list[bpy.types.Object]:
    objs: list[bpy.types.Object] = []
    for i, yp in enumerate(y_positions):
        objs.append(add_beveled_box(
            f"{prefix}_RibTop_{i}", (half_w * 1.48, 0.16, 0.08),
            (0.0, yp, half_h + 0.03), mat, bevel=0.018, segments=2, parent=parent,
        ))
        objs.append(add_beveled_box(
            f"{prefix}_RibBot_{i}", (half_w * 1.42, 0.16, 0.08),
            (0.0, yp, -half_h - 0.03), mat, bevel=0.018, segments=2, parent=parent,
        ))
        for s, tag in ((-1.0, "L"), (1.0, "R")):
            objs.append(add_beveled_box(
                f"{prefix}_Strake_{i}_{tag}", (0.09, 0.42, half_h * 0.92),
                (s * (half_w + 0.02), yp, 0.0), mat, bevel=0.018, segments=2, parent=parent,
            ))
    return objs


def _emit_hull_sockets(hull_id: str) -> None:
    """Attach canonical named glTF hardpoint sockets directly from flight_lab.scale_registry."""
    spec = hull_geometry(hull_id)
    add_socket("Socket_BridgeEye", sim_to_blender(spec["bridge_eye_offset_m"]))
    add_socket("Socket_DockCollar", sim_to_blender(spec["dock_collar_offset_m"]))
    add_socket("Socket_DriveBell", sim_to_blender(spec["drive_bell_offset_m"]))
    add_socket("Socket_TetherWinch", sim_to_blender(spec["tether_hardpoint_m"]))
    muzzles = spec.get("muzzle_offsets_m", {})
    for idx, m in enumerate(muzzles.get("railgun", [])):
        nm = "Socket_RailMuzzle" if idx == 0 else f"Socket_RailMuzzle_{idx}"
        add_socket(nm, sim_to_blender(m))
    for idx, m in enumerate(muzzles.get("pdc", [])):
        add_socket(f"Socket_PdcMount_{idx}", sim_to_blender(m))


def build_corvette(mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """UCS Meridian-class 46 m fast attack escort corvette (+Y forward, +X starboard, +Z dorsal)."""
    objs: list[bpy.types.Object] = []
    # 12-sided chamfered chisel spine loft
    objs.append(add_lofted_hull("Corv_Spine", [
        (-1.88, 0.48, 0.46, 0.45),
        (-1.55, 0.62, 0.56, 0.42),
        (-0.65, 0.66, 0.60, 0.40),
        (0.55, 0.62, 0.54, 0.42),
        (1.45, 0.50, 0.42, 0.45),
        (2.35, 0.34, 0.28, 0.48),
        (2.86, 0.18, 0.16, 0.55),
    ], mats["armor_slate"], sides=12, bevel=0.022))

    # MCRN-red prow armor cowling, elevated midship flight deckhouse & ventral keel
    objs.append(add_lofted_hull("Corv_ProwCowling", [
        (1.15, 0.54, 0.44, 0.40),
        (1.95, 0.40, 0.32, 0.42),
        (2.74, 0.22, 0.18, 0.50),
    ], mats["mcrn_red"], sides=10, bevel=0.018))
    objs.append(add_beveled_box("Corv_UpperDeck", (0.66, 1.95, 0.24), (0.0, -0.08, 0.54),
                                mats["armor_dark"], bevel=0.04, segments=3, taper_y=0.72))
    # Forward recessed armored bridge viewport strip (aligned cleanly with real bridge_eye_offset_m!)
    objs.append(add_beveled_box("Corv_BridgeCitadel", (0.52, 0.48, 0.16), (0.0, 0.92, 0.56),
                                mats["armor_light"], bevel=0.025, segments=2))
    objs.append(add_beveled_box("Corv_BridgeGlass", (0.38, 0.08, 0.065), (0.0, 1.15, 0.57),
                                mats["glow_cyan"], bevel=0.008))
    objs.append(add_beveled_box("Corv_VentralKeel", (0.52, 2.50, 0.20), (0.0, -0.05, -0.54),
                                mats["armor_dark"], bevel=0.035, segments=3, taper_y=0.75))

    # Side armored missile sponsons + recessed VLS torpedo doors + 2 flank rotary PDC pods
    for s, tag in ((-1.0, "L"), (1.0, "R")):
        objs.append(add_beveled_box(f"Corv_Sponson_{tag}", (0.38, 1.55, 0.42),
                                    (s * 0.72, -0.35, -0.04), mats["armor_dark"], bevel=0.04, segments=3, taper_y=0.80))
        objs.append(add_beveled_box(f"Corv_ArmorPlate_{tag}", (0.10, 1.85, 0.30),
                                    (s * 0.68, 0.45, 0.14), mats["armor_light"], bevel=0.02, segments=2))
        for k, y_vls in enumerate((0.25, 0.62)):
            objs.append(add_beveled_box(f"Corv_VLS_{tag}_{k}", (0.14, 0.24, 0.12),
                                        (s * 0.52, y_vls, 0.44), mats["mcrn_red"], bevel=0.014, segments=2))
        objs.extend(add_pdc_turret_pod(f"Corv_PDC_Flank_{tag}", (s * 0.78, 0.35, 0.26), mats, scale=0.72))
        objs.extend(add_rcs_quad_blister(f"Corv_RCS_Fwd_{tag}", (s * 0.46, 1.85, 0.0), mats, side_x=s, scale=0.85))
        objs.extend(add_rcs_quad_blister(f"Corv_RCS_Aft_{tag}", (s * 0.86, -1.25, 0.0), mats, side_x=s, scale=0.95))
        objs.extend(add_radiator_wing(f"Corv_RadMount_{tag}", (s * 0.78, -0.95, 0.06), 0.36, 0.95, mats, side_x=s))

    # Recessed 12 m spinal railgun cleanly along forward prow BELOW the bridge eye sightline!
    objs.extend(_hull_armor_ribs("Corv", [-1.25, -0.55, 0.15, 0.85], 0.58, 0.50, mats["armor_light"]))
    objs.extend(add_railgun_assembly("Corv_Rail", (0.0, 1.72, 0.38), 1.48, mats))
    objs.extend(add_pdc_turret_pod("Corv_PDC_Dorsal", (0.0, -0.78, 0.64), mats, scale=0.88))
    objs.extend(add_pdc_turret_pod("Corv_PDC_Ventral", (0.0, 0.45, -0.62), mats, scale=0.88, flip_z=True))
    objs.extend(add_sensor_mast("Corv_Mast", (0.0, -0.25, 0.66), 0.72, mats))
    # Nose docking collar (meets 18 m station collar nose-in!) + starboard boarding airlock
    objs.extend(add_docking_collar("Corv_NoseCollar", (0.0, 2.84, 0.0), 0.21, mats, axis="Y"))
    objs.extend(add_docking_collar("Corv_Airlock", (0.64, 0.92, -0.14), 0.20, mats, axis="X"))
    objs.extend(add_epstein_bell("Corv_Drive", (0.0, -1.96, 0.0), 0.92, mats))

    # Navigation strips & recessed bow strobes
    objs.append(add_beveled_box("Corv_NavStrip_Fwd", (0.06, 0.62, 0.045), (0.0, 2.48, 0.24), mats["glow_cyan"], bevel=0.008))
    objs.append(add_beveled_box("Corv_Strobe_L", (0.05, 0.18, 0.05), (-0.90, -0.55, 0.16), mats["glow_amber"], bevel=0.006))
    objs.append(add_beveled_box("Corv_Strobe_R", (0.05, 0.18, 0.05), (0.90, -0.55, 0.16), mats["glow_cyan"], bevel=0.006))

    target_len = float(hull_geometry("corvette_escort")["dimensions_m"][0])
    bake_objects_to_1to1_meters(objs, target_len, axis="Y", uv_tile_m=4.8)
    _, t0, t1, t2 = build_lod_triplet(objs, "Corvette", 20000, 7200, 1800)
    _emit_hull_sockets("corvette_escort")
    return t0, t1, t2


def build_bastion_gunship(mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """Bastion 108 m heavy siege gunship with twin 28 m railguns, 4 heavy PDCs & twin Epstein drives."""
    objs: list[bpy.types.Object] = []
    objs.append(add_lofted_hull("Bast_Core", [
        (-2.15, 0.86, 0.66, 0.38),
        (-1.20, 1.02, 0.74, 0.36),
        (0.40, 0.98, 0.70, 0.36),
        (1.65, 0.82, 0.58, 0.40),
        (2.70, 0.60, 0.44, 0.44),
        (3.14, 0.38, 0.28, 0.50),
    ], mats["armor_dark"], sides=12, bevel=0.028))
    objs.append(add_lofted_hull("Bast_ProwArmor", [
        (1.30, 0.88, 0.62, 0.38),
        (2.45, 0.66, 0.48, 0.42),
        (3.08, 0.44, 0.32, 0.48),
    ], mats["mcrn_red"], sides=10, bevel=0.022))

    # Heavy broadside armored torpedo wings + twin 28 m spinal/gimbal railguns
    for s, tag in ((-1.0, "L"), (1.0, "R")):
        objs.append(add_beveled_box(f"Bast_Broadside_{tag}", (0.72, 2.35, 0.48),
                                    (s * 1.18, -0.25, 0.0), mats["armor_slate"], bevel=0.045, segments=3, taper_y=0.84))
        objs.append(add_beveled_box(f"Bast_Shoulder_{tag}", (0.48, 1.55, 0.28),
                                    (s * 0.96, 0.95, 0.34), mats["armor_light"], bevel=0.03, segments=2))
        for k, y_v in enumerate((-0.85, -0.35, 0.15, 0.65)):
            objs.append(add_beveled_box(f"Bast_VLS_{tag}_{k}", (0.24, 0.28, 0.14),
                                        (s * 1.24, y_v, 0.28), mats["mcrn_red"], bevel=0.015, segments=2))
        objs.extend(add_railgun_assembly(f"Bast_Rail_{tag}", (s * 0.44, 1.48, 0.72), 2.55, mats))
        objs.extend(add_pdc_turret_pod(f"Bast_PDC_Side_{tag}", (s * 1.48, -0.15, 0.24), mats, scale=0.92))
        objs.extend(add_rcs_quad_blister(f"Bast_RCS_Fwd_{tag}", (s * 0.78, 2.15, 0.0), mats, side_x=s, scale=1.05))
        objs.extend(add_rcs_quad_blister(f"Bast_RCS_Aft_{tag}", (s * 1.48, -1.45, 0.0), mats, side_x=s, scale=1.15))
        objs.extend(add_epstein_bell(f"Bast_Drive_{tag}", (s * 0.48, -2.28, 0.0), 0.92, mats))
        objs.extend(add_radiator_wing(f"Bast_Rad_{tag}", (s * 1.42, -0.85, -0.05), 0.46, 1.35, mats, side_x=s))

    objs.extend(_hull_armor_ribs("Bast", [-1.55, -0.75, 0.05, 0.85, 1.65], 0.90, 0.66, mats["armor_light"]))
    objs.extend(add_pdc_turret_pod("Bast_PDC_Dorsal", (0.0, -0.80, 0.76), mats, scale=1.05))
    objs.extend(add_pdc_turret_pod("Bast_PDC_Ventral", (0.0, 0.35, -0.72), mats, scale=1.05, flip_z=True))
    objs.extend(add_sensor_mast("Bast_Mast", (0.0, 0.05, 0.78), 1.05, mats))
    objs.extend(add_docking_collar("Bast_NoseCollar", (0.0, 3.16, 0.0), 0.26, mats, axis="Y"))
    objs.append(add_beveled_box("Bast_BridgeCitadel", (0.96, 0.88, 0.38), (0.0, 1.98, 0.56), mats["armor_dark"], bevel=0.04))
    objs.append(add_beveled_box("Bast_BridgeSlit", (0.76, 0.14, 0.09), (0.0, 2.42, 0.56), mats["glow_amber"], bevel=0.01))

    target_len = float(hull_geometry("bastion_gunship")["dimensions_m"][0])
    bake_objects_to_1to1_meters(objs, target_len, axis="Y", uv_tile_m=8.0)
    _, t0, t1, t2 = build_lod_triplet(objs, "Bastion", 26000, 8200, 2100)
    _emit_hull_sockets("bastion_gunship")
    return t0, t1, t2


def build_heavy_tug(mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """Industrial 58 m Belt salvage & tender tug with open space-frame chassis, fuel drums & 8 m grapple claws."""
    objs: list[bpy.types.Object] = []
    objs.append(add_lofted_hull("Tug_Core", [
        (-1.65, 0.68, 0.54, 0.36),
        (-0.20, 0.76, 0.58, 0.36),
        (1.25, 0.72, 0.54, 0.38),
    ], mats["armor_slate"], sides=10, bevel=0.025))
    objs.extend(add_truss_bay("Tug_Truss_L", (-1.05, 0.15, 0.0), 0.42, 2.8, 0.48, 5, mats))
    objs.extend(add_truss_bay("Tug_Truss_R", (1.05, 0.15, 0.0), 0.42, 2.8, 0.48, 5, mats))

    objs.append(add_beveled_box("Tug_Bumper", (2.55, 0.68, 0.78), (0.0, 1.55, 0.0), mats["tug_amber"], bevel=0.055, segments=3))
    objs.append(add_beveled_box("Tug_Cab", (1.15, 0.82, 0.46), (0.0, 1.32, 0.54), mats["armor_light"], bevel=0.04, segments=3))
    objs.append(add_beveled_box("Tug_CabGlass", (0.92, 0.12, 0.20), (0.0, 1.72, 0.54), mats["glow_amber"], bevel=0.012))

    tank_prof = [(-0.98, 0.12), (-0.86, 0.34), (-0.70, 0.38), (0.70, 0.38), (0.86, 0.34), (0.98, 0.12)]
    for sx, stag in ((-0.82, "L"), (0.82, "R")):
        for sz, ztag in ((0.46, "Top"), (-0.42, "Bot")):
            objs.append(add_lathe_profile(f"Tug_Tank_{stag}_{ztag}", tank_prof, mats["armor_light"],
                                          (sx, -0.35, sz), axis="Y", segs=24))
            for ry in (-0.52, 0.0, 0.52):
                objs.append(add_torus(f"Tug_Strap_{stag}_{ztag}_{int(ry*100)}", 0.39, 0.025,
                                      (sx, -0.35 + ry, sz), mats["tug_amber"], axis="Y", segs=24, ring_segs=8))
        objs.append(add_beveled_box(f"Tug_ArmBase_{stag}", (0.28, 1.45, 0.28),
                                    (sx * 1.42, 2.25, 0.0), mats["gunmetal"], bevel=0.03, segments=2))
        objs.append(add_beveled_box(f"Tug_ClawTip_{stag}", (0.20, 0.72, 0.22),
                                    (sx * 1.24, 3.05, 0.0), mats["tug_amber"],
                                    rot_deg=(0.0, 0.0, -18.0 if sx > 0 else 18.0), bevel=0.025, segments=2))
        objs.extend(add_rcs_quad_blister(f"Tug_RCS_{stag}", (sx * 1.46, -1.25, 0.0), mats, side_x=1.0 if sx > 0 else -1.0, scale=1.0))
        objs.extend(add_epstein_bell(f"Tug_Drive_{stag}", (sx * 0.56, -1.86, 0.0), 0.78, mats))

    objs.append(add_lathe_profile("Tug_WinchDrum", [(-0.22, 0.26), (0.22, 0.26)], mats["copper_coil"],
                                  (0.0, 1.98, -0.04), axis="X", segs=24))
    objs.extend(add_docking_collar("Tug_UmbilicalPort", (0.0, 1.92, -0.34), 0.26, mats, axis="Y"))
    objs.extend(add_pdc_turret_pod("Tug_PDC", (0.0, -0.65, 0.64), mats, scale=0.88))
    objs.extend(add_sensor_mast("Tug_BeaconMast", (0.0, 1.05, 0.84), 0.78, mats))

    target_len = float(hull_geometry("heavy_tug")["dimensions_m"][0])
    bake_objects_to_1to1_meters(objs, target_len, axis="Y", uv_tile_m=5.6)
    _, t0, t1, t2 = build_lod_triplet(objs, "HeavyTug", 22000, 7400, 1850)
    _emit_hull_sockets("heavy_tug")
    return t0, t1, t2


def build_lab_courier(mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """Hesper 32 m high-TWR blockade runner & orbital courier with whipple fairing & pressurized science bay."""
    objs: list[bpy.types.Object] = []
    objs.append(add_lofted_hull("Cour_Hull", [
        (-1.72, 0.44, 0.36, 0.50),
        (-0.80, 0.58, 0.44, 0.48),
        (0.65, 0.52, 0.40, 0.48),
        (1.65, 0.38, 0.28, 0.52),
        (2.48, 0.20, 0.16, 0.60),
    ], mats["armor_light"], sides=14, bevel=0.02))
    objs.append(add_lofted_hull("Cour_Fairing", [
        (0.95, 0.46, 0.32, 0.48),
        (1.95, 0.30, 0.20, 0.52),
        (2.58, 0.14, 0.12, 0.60),
    ], mats["courier_violet"], sides=12, bevel=0.018))

    # Pressurized ribbed aft/mid science module (kept cleanly aft of bridge eye so forward prow view is crisp!)
    pod_prof = [(-0.82, 0.16), (-0.70, 0.30), (0.58, 0.30), (0.72, 0.16)]
    objs.append(add_lathe_profile("Cour_SciPod", pod_prof, mats["armor_dark"], (0.0, -0.28, 0.46), axis="Y", segs=28))
    for ry in (-0.42, 0.0, 0.42):
        objs.append(add_torus(f"Cour_PodRing_{int(ry*100)}", 0.315, 0.022, (0.0, -0.28 + ry, 0.46),
                              mats["courier_violet"], axis="Y", segs=28, ring_segs=10))

    # Recessed forward sensor boom, side propellant pods, RCS, radiators, PDC & drive bell
    objs.extend(add_truss_bay("Cour_SensorBoom", (0.0, 1.56, 0.28), 0.14, 1.45, 0.12, 5, mats))
    for s, tag in ((-1.0, "L"), (1.0, "R")):
        objs.append(add_lathe_profile(f"Cour_AuxTank_{tag}", [(-0.65, 0.10), (-0.52, 0.20), (0.52, 0.20), (0.65, 0.10)],
                                      mats["armor_slate"], (s * 0.68, -0.65, -0.04), axis="Y", segs=20))
        objs.extend(add_rcs_quad_blister(f"Cour_RCS_Fwd_{tag}", (s * 0.44, 1.50, 0.0), mats, side_x=s, scale=0.76))
        objs.extend(add_rcs_quad_blister(f"Cour_RCS_Aft_{tag}", (s * 0.68, -1.30, 0.0), mats, side_x=s, scale=0.82))
        objs.extend(add_radiator_wing(f"Cour_Rad_{tag}", (s * 0.62, -0.85, 0.10), 0.34, 0.90, mats, side_x=s))

    objs.extend(_hull_armor_ribs("Cour", [-1.05, -0.25, 0.55], 0.52, 0.38, mats["armor_slate"]))
    objs.extend(add_pdc_turret_pod("Cour_PDC", (0.0, -0.75, -0.44), mats, scale=0.82, flip_z=True))
    objs.extend(add_docking_collar("Cour_NoseCollar", (0.0, 2.58, 0.0), 0.18, mats, axis="Y"))
    objs.extend(add_docking_collar("Cour_Dock", (0.0, 0.45, -0.42), 0.22, mats, axis="Z"))
    objs.extend(add_sensor_mast("Cour_Dish", (0.0, 0.25, 0.56), 0.68, mats))
    objs.extend(add_epstein_bell("Cour_Drive", (0.0, -1.84, 0.0), 0.80, mats))
    objs.append(add_beveled_box("Cour_NavGlow", (0.36, 0.10, 0.05), (0.0, 2.38, 0.16), mats["glow_cyan"], bevel=0.008))

    target_len = float(hull_geometry("lab_courier")["dimensions_m"][0])
    bake_objects_to_1to1_meters(objs, target_len, axis="Y", uv_tile_m=4.0)
    _, t0, t1, t2 = build_lod_triplet(objs, "LabCourier", 19000, 6600, 1650)
    _emit_hull_sockets("lab_courier")
    return t0, t1, t2


def build_kestrel_recon(mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """Kestrel 28 m angular stealth recon boat with radar-absorbent chines, swept fins & canopy blister."""
    objs: list[bpy.types.Object] = []
    objs.append(add_lofted_hull("Kest_Spine", [
        (-1.68, 0.38, 0.28, 0.34),
        (-0.70, 0.52, 0.34, 0.34),
        (0.75, 0.44, 0.28, 0.36),
        (1.85, 0.30, 0.18, 0.38),
        (2.85, 0.12, 0.09, 0.42),
    ], mats["armor_dark"], sides=8, bevel=0.016))
    objs.append(add_lofted_hull("Kest_NoseOptics", [
        (1.45, 0.34, 0.20, 0.36),
        (2.45, 0.18, 0.11, 0.40),
        (2.92, 0.09, 0.07, 0.45),
    ], mats["recon_cyan"], sides=8, bevel=0.012))
    # Sleek SMALL_CANOPY fighter cockpit blister positioned right at bridge_eye_offset_m
    objs.append(add_beveled_box("Kest_CanopyGlass", (0.34, 0.62, 0.14), (0.0, 1.05, 0.34),
                                mats["glow_cyan"], bevel=0.025, segments=2, taper_y=0.70))

    for s, tag in ((-1.0, "L"), (1.0, "R")):
        objs.append(add_beveled_box(f"Kest_Wing_{tag}", (1.18, 1.35, 0.09),
                                    (s * 0.84, -0.25, 0.0), mats["armor_slate"],
                                    rot_deg=(0.0, 0.0, -22.0 if s < 0 else 22.0), bevel=0.018, segments=2, taper_y=0.62))
        objs.append(add_beveled_box(f"Kest_Chine_{tag}", (0.28, 2.25, 0.14),
                                    (s * 0.46, 0.25, -0.02), mats["armor_dark"], bevel=0.018, segments=2, taper_y=0.58))
        objs.extend(add_rcs_quad_blister(f"Kest_RCS_{tag}", (s * 1.18, -0.58, 0.0), mats, side_x=s, scale=0.70))
        objs.extend(add_radiator_wing(f"Kest_StealthRad_{tag}", (s * 0.48, -1.05, 0.05), 0.38, 0.80, mats, side_x=s))

    # Aft dorsal stealth fin & passive mast (behind canopy eye for 100% clear canopy sightline!)
    objs.append(add_beveled_box("Kest_SensorFin", (0.08, 0.96, 0.56), (0.0, -0.45, 0.44),
                                mats["recon_cyan"], bevel=0.014, segments=2, taper_y=0.52))
    objs.extend(add_pdc_turret_pod("Kest_PDC", (0.0, -0.35, -0.36), mats, scale=0.76, flip_z=True))
    objs.extend(add_sensor_mast("Kest_Mast", (0.0, -0.15, 0.50), 0.66, mats))
    objs.extend(add_epstein_bell("Kest_Drive", (0.0, -1.78, 0.0), 0.72, mats))
    for s, tag in ((-1.0, "L"), (1.0, "R")):
        objs.append(add_beveled_box(f"Kest_Shroud_{tag}", (0.10, 0.78, 0.58),
                                    (s * 0.50, -1.96, 0.0), mats["armor_dark"], bevel=0.016, segments=2))
    objs.append(add_beveled_box("Kest_Lens", (0.18, 0.12, 0.08), (0.0, 2.86, 0.06), mats["glow_cyan"], bevel=0.008))

    target_len = float(hull_geometry("kestrel_recon")["dimensions_m"][0])
    bake_objects_to_1to1_meters(objs, target_len, axis="Y", uv_tile_m=3.8)
    _, t0, t1, t2 = build_lod_triplet(objs, "Kestrel", 19000, 6500, 1600)
    _emit_hull_sockets("kestrel_recon")
    return t0, t1, t2


def build_morrigan_patrol(mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """Vanguard 36 m fast patrol interceptor with teal prow, recessed spinal rail, twin PDCs & cheek torpedo pods."""
    objs: list[bpy.types.Object] = []
    objs.append(add_lofted_hull("Morr_Body", [
        (-1.76, 0.44, 0.38, 0.44),
        (-0.85, 0.54, 0.46, 0.42),
        (0.55, 0.50, 0.42, 0.42),
        (1.60, 0.38, 0.28, 0.46),
        (2.58, 0.20, 0.15, 0.52),
    ], mats["armor_slate"], sides=12, bevel=0.02))
    objs.append(add_lofted_hull("Morr_Bow", [
        (1.05, 0.46, 0.34, 0.42),
        (1.95, 0.34, 0.24, 0.46),
        (2.64, 0.16, 0.13, 0.54),
    ], mats["morrigan_teal"], sides=10, bevel=0.016))

    for s, tag in ((-1.0, "L"), (1.0, "R")):
        objs.append(add_beveled_box(f"Morr_Wing_{tag}", (0.98, 0.92, 0.14),
                                    (s * 0.88, -0.58, -0.04), mats["armor_dark"], bevel=0.022, segments=2, taper_y=0.72))
        objs.append(add_beveled_box(f"Morr_TorpCheek_{tag}", (0.24, 0.88, 0.26),
                                    (s * 0.56, 0.65, -0.02), mats["morrigan_teal"], bevel=0.024, segments=2))
        objs.extend(add_rcs_quad_blister(f"Morr_RCS_Tip_{tag}", (s * 1.38, -0.62, -0.04), mats, side_x=s, scale=0.80))
        objs.extend(add_rcs_quad_blister(f"Morr_RCS_Fwd_{tag}", (s * 0.44, 1.65, 0.0), mats, side_x=s, scale=0.74))
        objs.extend(add_radiator_wing(f"Morr_Rad_{tag}", (s * 0.62, -1.18, 0.08), 0.34, 0.78, mats, side_x=s))

    objs.extend(_hull_armor_ribs("Morr", [-1.15, -0.35, 0.45], 0.48, 0.40, mats["armor_light"]))
    objs.extend(add_railgun_assembly("Morr_SpinalGun", (0.0, 1.50, 0.34), 1.45, mats))
    objs.extend(add_pdc_turret_pod("Morr_PDC_Dorsal", (0.0, -0.68, 0.48), mats, scale=0.86))
    objs.extend(add_pdc_turret_pod("Morr_PDC_Ventral", (0.0, 0.25, -0.46), mats, scale=0.86, flip_z=True))
    objs.extend(add_sensor_mast("Morr_Mast", (0.0, -0.22, 0.52), 0.72, mats))
    objs.extend(add_docking_collar("Morr_NoseCollar", (0.0, 2.66, 0.0), 0.19, mats, axis="Y"))
    objs.extend(add_epstein_bell("Morr_Drive", (0.0, -1.86, 0.0), 0.82, mats))
    objs.append(add_beveled_box("Morr_Transponder", (0.28, 0.10, 0.05), (0.0, 2.48, 0.18), mats["glow_amber"], bevel=0.006))

    target_len = float(hull_geometry("morrigan_patrol")["dimensions_m"][0])
    bake_objects_to_1to1_meters(objs, target_len, axis="Y", uv_tile_m=4.2)
    _, t0, t1, t2 = build_lod_triplet(objs, "Morrigan", 20000, 6800, 1700)
    _emit_hull_sockets("morrigan_patrol")
    return t0, t1, t2


def build_freighter(mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """Belt 185 m bulk ore/ice hauler with long open girder spine, 6 modular 14 m+ cargo pods & aft drive tower."""
    objs: list[bpy.types.Object] = []
    objs.extend(add_truss_bay("Frt_Spine", (0.0, 0.0, 0.0), 0.72, 5.2, 0.64, 7, mats))
    for idx, y_off in enumerate((-1.35, 0.05, 1.45)):
        cmat = mats["tug_amber"] if idx % 2 == 0 else mats["armor_light"]
        for s, tag in ((-1.0, "L"), (1.0, "R")):
            pmat = cmat if s < 0 else mats["armor_slate"]
            objs.append(add_beveled_box(f"Frt_Pod_{idx}_{tag}", (0.86, 1.10, 0.86),
                                        (s * 0.88, y_off, 0.0), pmat, bevel=0.055, segments=3))
            objs.append(add_beveled_box(f"Frt_Brace_{idx}_{tag}", (0.34, 0.16, 0.22),
                                        (s * 0.42, y_off, 0.0), mats["gunmetal"], bevel=0.015, segments=2))
    objs.append(add_beveled_box("Frt_Bridge", (1.02, 0.96, 0.78), (0.0, 2.85, 0.34), mats["armor_light"], bevel=0.05, segments=3))
    objs.append(add_beveled_box("Frt_BridgeWin", (0.76, 0.10, 0.18), (0.0, 3.33, 0.44), mats["glow_amber"], bevel=0.01))
    objs.extend(add_docking_collar("Frt_Collar", (0.0, 2.95, -0.24), 0.30, mats, axis="Z"))
    objs.extend(add_sensor_mast("Frt_Mast", (0.0, 2.80, 0.86), 0.85, mats))
    objs.extend(add_epstein_bell("Frt_Drive", (0.0, -2.85, 0.0), 1.05, mats))

    target_len = float(STRUCTURE_GEOMETRY["freighter_hull"]["dimensions_m"][0])
    bake_objects_to_1to1_meters(objs, target_len, axis="Y", uv_tile_m=10.0)
    _, t0, t1, t2 = build_lod_triplet(objs, "Freighter", 19000, 6400, 1600)
    add_socket("Socket_DockCollar", (0.0, target_len * 0.5, 0.0))
    add_socket("Socket_DriveBell", (0.0, -target_len * 0.5, 0.0))
    return t0, t1, t2


def build_wreck_hulk(mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """Torn 42 m derelict hull section with sheared girders, ruptured bulkheads & glowing reactor ember."""
    objs: list[bpy.types.Object] = []
    objs.extend(add_truss_bay("Wrk_Truss", (0.0, 0.0, 0.0), 0.82, 3.4, 0.68, 5, mats))
    objs.append(add_beveled_box("Wrk_HullA", (1.18, 1.75, 0.82), (-0.12, -0.75, 0.04),
                                mats["wreck_rust"], rot_deg=(4.0, 10.0, -6.0), bevel=0.04, segments=2))
    objs.append(add_beveled_box("Wrk_HullB", (0.98, 1.35, 0.66), (0.18, 0.95, -0.10),
                                mats["armor_dark"], rot_deg=(-7.0, -14.0, 9.0), bevel=0.035, segments=2))
    for i, (loc, rot) in enumerate([
        ((-0.55, 0.65, 0.32), (12.0, 22.0, 18.0)),
        ((0.48, -0.62, -0.25), (-14.0, -28.0, -16.0)),
        ((0.12, 0.15, 0.48), (6.0, 15.0, -24.0)),
        ((-0.38, -1.25, 0.20), (-18.0, 11.0, 22.0)),
    ]):
        objs.append(add_beveled_box(f"Wrk_Plate_{i}", (1.35, 0.34, 0.10), loc,
                                    mats["wreck_rust"] if i % 2 == 0 else mats["gunmetal"], rot_deg=rot, bevel=0.015, segments=2))
    objs.append(add_beveled_box("Wrk_Ember", (0.44, 0.58, 0.16), (0.14, 0.18, 0.36),
                                mats["glow_amber"], rot_deg=(0.0, 14.0, 0.0), bevel=0.018))
    objs.extend(add_docking_collar("Wrk_BrokenCollar", (-0.18, 1.72, -0.05), 0.34, mats, axis="Y"))

    target_len = float(STRUCTURE_GEOMETRY["wreck_hulk"]["dimensions_m"][0])
    bake_objects_to_1to1_meters(objs, target_len, axis="Y", uv_tile_m=5.0)
    _, t0, t1, t2 = build_lod_triplet(objs, "WreckHulk", 12000, 4200, 1200)
    return t0, t1, t2


def build_salvage_pod(mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """Dedicated 14 m L x 5 m Ø Belt pressurized salvage cargo container with tow ring & bumper skids (ADR-076)."""
    objs: list[bpy.types.Object] = []
    # Native 1:1 meter geometry along Y in [-7.0, +7.0]
    objs.append(add_lofted_hull("Pod_Body", [
        (-6.2, 1.55, 1.55, 0.46),
        (-5.4, 2.20, 2.20, 0.44),
        (5.2, 2.20, 2.20, 0.44),
        (6.0, 1.50, 1.50, 0.46),
    ], mats["armor_light"], sides=12, bevel=0.14, uv_scale=3.2))

    # 4 heavy industrial circumferential shock collars & amber hazard bands
    for idx, yp in enumerate((-4.4, -1.5, 1.5, 4.4)):
        rmat = mats["tug_amber"] if idx in (0, 3) else mats["armor_slate"]
        objs.append(add_torus(f"Pod_Band_{idx}", 2.32, 0.20, (0.0, yp, 0.0),
                              rmat, axis="Y", segs=32, ring_segs=12, uv_scale=3.2))

    # 4 longitudinal protective external crash-frame skid rails + cross gussets
    for sx in (-1.0, 1.0):
        for sz in (-1.0, 1.0):
            objs.append(add_beveled_box(
                f"Pod_Skid_{int(sx)}_{int(sz)}", (0.26, 11.4, 0.26),
                (sx * 1.88, -0.1, sz * 1.88), mats["gunmetal"], bevel=0.05, segments=2, uv_scale=3.2,
            ))

    # Side cargo manifest plate & illuminated salvage transponder strips
    for s, tag in ((-1.0, "L"), (1.0, "R")):
        objs.append(add_beveled_box(f"Pod_Panel_{tag}", (0.14, 5.2, 1.6),
                                    (s * 2.28, 0.0, 0.0), mats["armor_dark"], bevel=0.04, segments=2, uv_scale=3.2))
        objs.append(add_beveled_box(f"Pod_BeaconStrip_{tag}", (0.10, 2.4, 0.22),
                                    (s * 2.38, 0.0, 0.95), mats["glow_amber"], bevel=0.02, uv_scale=3.2))

    # Forward heavy magnetic grapple tow ring & capture collar right at y = +6.5..+7.0 m
    objs.extend(add_docking_collar("Pod_TowCollar", (0.0, 6.20, 0.0), 1.25, mats, axis="Y"))
    objs.append(add_torus("Pod_TowEye", 0.56, 0.14, (0.0, 6.72, 0.0), mats["tug_amber"],
                          axis="X", segs=28, ring_segs=10, uv_scale=2.4))
    # Aft telemetry pressure bulkhead dome & locator strobe
    objs.append(add_lathe_profile(
        "Pod_AftCap", [(-0.80, 0.32), (-0.42, 1.15), (0.0, 1.48)],
        mats["armor_dark"], (0.0, -6.20, 0.0), axis="Y", segs=28, uv_scale=3.2,
    ))
    objs.append(add_beveled_box("Pod_AftStrobe", (0.48, 0.24, 0.48), (0.0, -6.92, 0.0),
                                mats["glow_cyan"], bevel=0.04, uv_scale=2.0))

    target_len = float(STRUCTURE_GEOMETRY["salvage_pod"]["dimensions_m"][0])
    bake_objects_to_1to1_meters(objs, target_len, axis="Y", uv_tile_m=3.2)
    _, t0, t1, t2 = build_lod_triplet(objs, "SalvagePod", 12000, 4200, 1200)
    add_socket("Socket_TowRing", (0.0, target_len * 0.5, 0.0))
    return t0, t1, t2


def build_nav_beacon(mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """High-poly 10 m orbital navigation relay buoy with solar paddles, gyro rings & strobe core."""
    objs: list[bpy.types.Object] = []
    objs.extend(add_truss_bay("Bcn_Spine", (0.0, 0.0, 0.0), 0.56, 3.8, 0.56, 5, mats))
    objs.append(add_lathe_profile("Bcn_Mast", [(-2.6, 0.20), (-1.4, 0.28), (1.4, 0.28), (2.6, 0.18)],
                                  mats["armor_light"], (0.0, 0.0, 0.0), axis="Z", segs=24))
    objs.append(add_lathe_profile("Bcn_Core", [(-0.75, 0.68), (-0.45, 0.96), (0.45, 0.96), (0.75, 0.68)],
                                  mats["glow_beacon"], (0.0, 0.0, 0.0), axis="Z", segs=28))
    objs.append(add_torus("Bcn_HaloOuter", 3.6, 0.16, (0.0, 0.0, 0.0), mats["glow_cyan"], axis="Y", segs=48, ring_segs=14))
    objs.append(add_torus("Bcn_GyroRing", 2.8, 0.14, (0.0, 0.0, 0.0), mats["armor_slate"], axis="Z", segs=44, ring_segs=12))
    for s, tag in ((-1.0, "L"), (1.0, "R")):
        objs.append(add_beveled_box(f"Bcn_Solar_{tag}", (1.85, 0.08, 0.72), (s * 1.95, 0.0, 1.55),
                                    mats["station_solar"], bevel=0.015, segments=2))
        objs.append(add_beveled_box(f"Bcn_SolarBot_{tag}", (1.85, 0.08, 0.72), (s * 1.95, 0.0, -1.55),
                                    mats["station_solar"], bevel=0.015, segments=2))

    target_len = max(float(v) for v in STRUCTURE_GEOMETRY["nav_beacon"]["dimensions_m"])
    bake_objects_to_1to1_meters(objs, target_len, axis="longest", uv_tile_m=2.8)
    _, t0, t1, t2 = build_lod_triplet(objs, "NavBeacon", 14000, 4800, 1250)
    return t0, t1, t2


def build_belt_station(mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """Native 1:1 640 m Tycho/Ceres orbital Belt Station with 260 m Ø rotating CentrifugeDrum & 18 m Ø Docking Bay Collar (ADR-076).

    Axial origin convention:
    - Open 18 m Ø Docking Bay Collar sits at y = 0.0 m (Socket_DockCollar = (0, 0, 0)).
    - Entire 640.0 m station spine & aft depot extend along -Y (y in [-640.0, 0.0], Godot +Z in [0.0, +640.0]).
    - Rotating CentrifugeDrum sits at y = -310.0 m with 260.0 m outer diameter.
    """
    uv_s = 18.0
    static_objs: list[bpy.types.Object] = []

    # 1. Open 18 m Ø Armored Docking Bay Collar right at y = 0.0 m (9.0 m radius -> 18 m Ø!)
    static_objs.extend(add_docking_collar("Sta_DockCollar", (0.0, -1.35, 0.0), 8.2, mats, axis="Y"))
    # Illuminated docking bay approach guide rails & forward pressurized docking hub
    static_objs.append(add_lofted_hull("Sta_DockHub", [
        (-74.0, 18.0, 18.0, 0.44),
        (-28.0, 21.0, 21.0, 0.44),
        (-5.5, 14.5, 14.5, 0.48),
    ], mats["armor_dark"], sides=12, bevel=0.85, uv_scale=uv_s))
    for s, tag in ((-1.0, "L"), (1.0, "R")):
        static_objs.append(add_beveled_box(
            f"Sta_GuideRail_{tag}", (1.6, 56.0, 1.6),
            (s * 11.4, -30.0, 0.0), mats["glow_amber"], bevel=0.22, segments=2, uv_scale=uv_s,
        ))
        static_objs.append(add_beveled_box(
            f"Sta_BayPylon_{tag}", (3.4, 52.0, 5.2),
            (s * 14.5, -34.0, 0.0), mats["armor_slate"], bevel=0.35, segments=2, uv_scale=uv_s,
        ))
        # Forward observation deck illuminated windows
        static_objs.append(add_beveled_box(
            f"Sta_DockWin_{tag}", (0.6, 18.0, 2.2),
            (s * 21.2, -32.0, 6.5), mats["glow_cyan"], bevel=0.08, uv_scale=uv_s,
        ))

    # 2. Colossal 640 m Main Open Space-Frame Structural Spine (y = -616 to -70 -> 546 m truss)
    static_objs.extend(add_truss_bay("Sta_MainSpine", (0.0, -343.0, 0.0), 18.0, 546.0, 18.0, 12, mats))

    # 3. Massive Thermal Radiator Farms, Aft Solar Wings & Cryogenic Propellant Depot
    for s, tag in ((-1.0, "L"), (1.0, "R")):
        # Forward radiator banks ahead of centrifuge drum
        static_objs.extend(add_radiator_wing(f"Sta_RadBank_{tag}", (s * 16.0, -155.0, 0.0), 78.0, 72.0, mats, side_x=s))
        # Huge aft solar wing arrays
        static_objs.append(add_beveled_box(
            f"Sta_SolarWing_{tag}", (126.0, 62.0, 2.4),
            (s * 96.0, -505.0, 0.0), mats["station_solar"], bevel=0.45, segments=2, uv_scale=uv_s,
        ))
        static_objs.append(add_beveled_box(
            f"Sta_SolarBoom_{tag}", (134.0, 5.5, 4.2),
            (s * 86.0, -505.0, 0.0), mats["armor_slate"], bevel=0.35, segments=2, uv_scale=uv_s,
        ))
        # 4 giant industrial cryogenic propellant depot cylinders
        for sz, ztag in ((-24.0, "Dn"), (24.0, "Up")):
            static_objs.append(add_lathe_profile(
                f"Sta_FuelTank_{tag}_{ztag}",
                [(-42.0, 6.5), (-32.0, 14.5), (32.0, 14.5), (42.0, 6.5)],
                mats["armor_light"], (s * 26.0, -505.0, sz), axis="Y", segs=22, uv_scale=uv_s,
            ))

    # Aft armored reactor bulkhead & communications spire reaching exact y = -640.0 m
    static_objs.append(add_beveled_box("Sta_AftCore", (26.0, 38.0, 26.0), (0.0, -598.0, 0.0),
                                       mats["armor_dark"], bevel=1.2, segments=2, uv_scale=uv_s))
    static_objs.extend(add_sensor_mast("Sta_CommsTower", (0.0, -616.0, 14.0), 22.0, mats))
    static_objs.append(add_beveled_box("Sta_AftTailBeacon", (3.2, 22.0, 3.2), (0.0, -629.0, 0.0),
                                       mats["glow_amber"], bevel=0.25, segments=2, uv_scale=uv_s))

    # Align static spine cleanly so max Y == 0.0 m and total axial length == 640.0 m
    bake_objects_to_1to1_meters(
        static_objs,
        float(STRUCTURE_GEOMETRY["belt_station"]["dimensions_m"][0]),
        axis="Y",
        uv_tile_m=18.0,
        center_axes=(True, False, True),
        align_max_y=0.0,
    )
    _, st0, st1, st2 = build_lod_triplet(static_objs, "StationBody", 26000, 6500, 1600)

    # 4. Rotating CentrifugeDrum child hierarchy at y = -310.0 m — exact 260.0 m outer diameter!
    drum_empty = bpy.data.objects.new("CentrifugeDrum", None)
    drum_empty.location = Vector((0.0, -310.0, 0.0))
    bpy.context.scene.collection.objects.link(drum_empty)

    drum_objs: list[bpy.types.Object] = []
    # Main double-deck illuminated habitat torus (major_r=118 m, minor_r=12 m -> 260.0 m outer Ø!)
    drum_objs.append(add_torus("Drum_HabRing", 118.0, 12.0, (0.0, 0.0, 0.0), mats["station_ring"],
                               axis="Y", segs=64, ring_segs=20, uv_scale=16.0))
    drum_objs.append(add_torus("Drum_GuardFwd", 127.5, 2.5, (0.0, 10.5, 0.0), mats["armor_dark"],
                               axis="Y", segs=56, ring_segs=12, uv_scale=16.0))
    drum_objs.append(add_torus("Drum_GuardAft", 127.5, 2.5, (0.0, -10.5, 0.0), mats["armor_dark"],
                               axis="Y", segs=56, ring_segs=12, uv_scale=16.0))
    drum_objs.append(add_lathe_profile("Drum_Hub", [(-20.0, 18.0), (-14.0, 24.0), (14.0, 24.0), (20.0, 18.0)],
                                       mats["armor_light"], (0.0, 0.0, 0.0), axis="Y", segs=32, uv_scale=16.0))
    # 4 pressurized radial elevator spokes spanning the 240 m wheel
    for ang_deg in (0.0, 90.0, 180.0, 270.0):
        drum_objs.append(add_beveled_box(f"Drum_Spoke_{int(ang_deg)}", (8.0, 9.5, 232.0),
                                         (0.0, 0.0, 0.0), mats["armor_slate"],
                                         rot_deg=(0.0, ang_deg, 0.0), bevel=0.75, segments=2, uv_scale=16.0))
    # 16 outer illuminated habitat bay blisters spaced around the 260 m Ø ring
    for k in range(16):
        ang = (k / 16.0) * math.tau
        bx, bz = math.cos(ang) * 118.0, math.sin(ang) * 118.0
        drum_objs.append(add_beveled_box(
            f"Drum_Module_{k}", (16.0, 32.0, 13.0), (bx, 0.0, bz), mats["station_ring"],
            rot_deg=(0.0, math.degrees(ang), 0.0), bevel=0.85, segments=2, uv_scale=16.0,
        ))
    _, dt0, dt1, dt2 = build_lod_triplet(drum_objs, "Drum", 22000, 5000, 1200, parent=drum_empty)

    add_socket("Socket_DockCollar", (0.0, 0.0, 0.0))
    return st0 + dt0, st1 + dt1, st2 + dt2


def build_bridge_hd(kind: str, mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """True 1:1 human-ergonomic 3-class high-poly PBR cockpit/bridge interior (ADR-076).

    Layer 2 camera sits at (0, 0, 0) looking +Y (Godot -Z), near=0.04 m, far=20.0 m.
    Forward sightline |X| < 0.78 m, -0.34 < Z < 0.58 m remains strictly unobstructed.
    - courier  -> SMALL_CANOPY (2.2 m W x 2.6 m L x 1.7 m H fighter/scout canopy)
    - corvette -> MEDIUM_DECK  (4.8 m W x 5.6 m L x 2.6 m H multi-crew flight deck)
    - tug      -> LARGE_CIC    (6.4 m W x 7.4 m L x 3.0 m H deep armored windowless CIC)
    """
    uv_b = 1.2
    if kind == "tug":
        frame_mat = mats["tug_amber"]
        trim_mat = mats["armor_light"]
        glow_mat = mats["glow_amber"]
        p_x, top_z = 1.18, 0.68
    elif kind == "courier":
        frame_mat = mats["courier_violet"]
        trim_mat = mats["armor_slate"]
        glow_mat = mats["glow_cyan"]
        p_x, top_z = 1.04, 0.62
    else:
        frame_mat = mats["armor_slate"]
        trim_mat = mats["mcrn_red"]
        glow_mat = mats["glow_cyan"]
        p_x, top_z = 1.12, 0.64

    objs: list[bpy.types.Object] = []

    # 1. Forward pilot workstation framing (strictly clear of HUD sightline)
    for s, tag in ((-1.0, "L"), (1.0, "R")):
        objs.append(add_beveled_box(f"Canopy_Pillar_{tag}", (0.062, 0.085, 1.02),
                                    (s * p_x, 1.04, 0.16), frame_mat, rot_deg=(0.0, s * 8.0, 0.0), bevel=0.012, segments=3, uv_scale=uv_b))
        objs.append(add_beveled_box(f"Canopy_Gasket_{tag}", (0.025, 0.095, 0.98),
                                    (s * (p_x - 0.03), 1.05, 0.16), mats["gunmetal"], rot_deg=(0.0, s * 8.0, 0.0), bevel=0.005, segments=2, uv_scale=uv_b))
        for zb in (-0.22, 0.18, 0.52):
            objs.append(add_beveled_box(f"Pillar_Bolt_{tag}_{int((zb+1)*10)}", (0.075, 0.032, 0.045),
                                        (s * p_x, 1.01, zb), mats["gunmetal"], bevel=0.006, segments=2, uv_scale=uv_b))
        objs.append(add_beveled_box(f"Side_Bulkhead_{tag}", (0.18, 1.65, 0.56),
                                    (s * (p_x + 0.15), 0.25, -0.34), mats["bridge_frame"], bevel=0.024, segments=3, uv_scale=uv_b))
        objs.append(add_beveled_box(f"Side_Switchbank_{tag}", (0.12, 0.92, 0.16),
                                    (s * (p_x + 0.02), 0.35, -0.14), mats["bridge_deck"],
                                    rot_deg=(0.0, s * 28.0, 0.0), bevel=0.015, segments=2, uv_scale=uv_b))
        objs.append(add_lathe_profile(f"Side_GrabRail_{tag}", [(-0.56, 0.014), (0.56, 0.014)],
                                      trim_mat, (s * (p_x - 0.03), 0.38, -0.02), axis="Y", segs=16, uv_scale=uv_b))
        objs.append(add_beveled_box(f"Deck_Strip_{tag}", (0.018, 1.15, 0.018),
                                    (s * (p_x - 0.05), 0.42, -0.22), glow_mat, bevel=0.004, segments=2, uv_scale=uv_b))
        for bi in range(6):
            by = 0.02 + bi * 0.13
            objs.append(add_beveled_box(f"Breaker_{tag}_{bi}", (0.022, 0.035, 0.022),
                                        (s * (p_x - 0.01), by, -0.08),
                                        glow_mat if bi % 2 == 0 else mats["gunmetal"], bevel=0.004, segments=2, uv_scale=uv_b))

    # Overhead brow, breaker pod, glare shield, console cowl & helm crash-couch
    objs.append(add_beveled_box("Canopy_Brow", (p_x * 2.12, 0.11, 0.068), (0.0, 1.02, top_z),
                                frame_mat, bevel=0.015, segments=3, uv_scale=uv_b))
    objs.append(add_beveled_box("Overhead_BreakerPod", (0.96, 0.36, 0.09), (0.0, 0.62, top_z + 0.05),
                                mats["bridge_frame"], bevel=0.018, segments=3, uv_scale=uv_b))
    for i in range(8):
        bx = -0.35 + i * 0.10
        objs.append(add_beveled_box(f"Overhead_Switch_{i}", (0.024, 0.032, 0.030),
                                    (bx, 0.62, top_z + 0.002), mats["gunmetal"] if i % 3 else glow_mat, bevel=0.004, segments=2, uv_scale=uv_b))
    objs.append(add_beveled_box("Overhead_Spine_L", (0.07, 1.35, 0.06), (-0.54, 0.38, top_z + 0.06), mats["bridge_frame"], bevel=0.012, segments=2, uv_scale=uv_b))
    objs.append(add_beveled_box("Overhead_Spine_R", (0.07, 1.35, 0.06), (0.54, 0.38, top_z + 0.06), mats["bridge_frame"], bevel=0.012, segments=2, uv_scale=uv_b))
    objs.append(add_beveled_box("Overhead_Crossbar", (2.18, 0.11, 0.06), (0.0, 0.12, top_z + 0.07), frame_mat, bevel=0.014, segments=2, uv_scale=uv_b))

    objs.append(add_beveled_box("Glare_Shield_Main", (p_x * 1.96, 0.16, 0.065), (0.0, 1.00, -0.36),
                                trim_mat, bevel=0.018, segments=3, uv_scale=uv_b))
    objs.append(add_beveled_box("Console_Cowl_Center", (1.88, 0.54, 0.16), (0.0, 0.78, -0.56),
                                mats["bridge_frame"], rot_deg=(-18.0, 0.0, 0.0), bevel=0.025, segments=3, uv_scale=uv_b))
    objs.append(add_beveled_box("CrashCouch_Base", (0.64, 0.68, 0.14), (0.0, -0.05, -0.78),
                                mats["bridge_pad"], bevel=0.03, segments=3, uv_scale=uv_b))
    for s, tag in ((-1.0, "L"), (1.0, "R")):
        objs.append(add_beveled_box(f"Couch_Arm_{tag}", (0.10, 0.56, 0.09), (s * 0.38, 0.08, -0.54),
                                    mats["bridge_pad"], bevel=0.02, segments=2, uv_scale=uv_b))
        objs.append(add_lathe_profile(f"Couch_Gimbal_{tag}", [(-0.18, 0.032), (0.18, 0.032)],
                                      mats["gunmetal"], (s * 0.44, -0.04, -0.68), axis="Y", segs=16, uv_scale=uv_b))
        for ci, cz in enumerate((-0.44, -0.38)):
            objs.append(add_lathe_profile(f"Cable_Conduit_{tag}_{ci}", [(-0.65, 0.016), (0.65, 0.016)],
                                          mats["copper_coil"] if ci == 0 else mats["gunmetal"],
                                          (s * (p_x + 0.04), 0.32, cz), axis="Y", segs=14, uv_scale=uv_b))
        objs.append(add_beveled_box(f"Side_MFD_Bezel_{tag}", (0.05, 0.34, 0.24),
                                    (s * (p_x + 0.02), 0.68, -0.18), mats["armor_dark"],
                                    rot_deg=(0.0, s * 18.0, 0.0), bevel=0.012, segments=3, uv_scale=uv_b))

    # 2. True 1:1 Class-Specific Architectural Cabin Enclosures (visible in freelook & peripheral framing!)
    if kind == "courier":
        # SMALL_CANOPY (2.2 m W x 2.6 m L x 1.7 m H): tight scout canopy & rear pressure bulkhead
        objs.append(add_beveled_box("Bridge_DeckFloor", (2.20, 2.60, 0.08), (0.0, -0.10, -0.96),
                                    mats["bridge_deck"], bevel=0.015, segments=2, uv_scale=uv_b))
        objs.append(add_beveled_box("Small_RearBulkhead", (2.20, 0.12, 1.70), (0.0, -1.35, -0.10),
                                    mats["bridge_frame"], bevel=0.02, segments=2, uv_scale=uv_b))
        objs.append(add_beveled_box("Cour_Winglet_L", (0.36, 0.05, 0.05), (-p_x + 0.15, 1.02, top_z - 0.08),
                                    trim_mat, rot_deg=(0.0, 28.0, 0.0), bevel=0.01, segments=2, uv_scale=uv_b))
        objs.append(add_beveled_box("Cour_Winglet_R", (0.36, 0.05, 0.05), (p_x - 0.15, 1.02, top_z - 0.08),
                                    trim_mat, rot_deg=(0.0, -28.0, 0.0), bevel=0.01, segments=2, uv_scale=uv_b))
    elif kind == "corvette":
        # MEDIUM_DECK (4.8 m W x 5.6 m L x 2.6 m H): multi-position flight deck + flanking Eng/Ops consoles!
        objs.append(add_beveled_box("Bridge_DeckFloor", (4.80, 5.60, 0.10), (0.0, -1.40, -1.00),
                                    mats["bridge_deck"], bevel=0.02, segments=2, uv_scale=uv_b))
        objs.append(add_beveled_box("Med_CeilingAft", (4.80, 4.10, 0.12), (0.0, -2.15, 1.54),
                                    mats["bridge_frame"], bevel=0.025, segments=2, uv_scale=uv_b))
        objs.append(add_beveled_box("Med_RearAirlock", (4.80, 0.16, 2.60), (0.0, -4.12, 0.25),
                                    mats["bridge_frame"], bevel=0.025, segments=2, uv_scale=uv_b))
        objs.append(add_beveled_box("Med_AirlockDoor", (1.10, 0.10, 2.00), (0.0, -4.02, 0.02),
                                    mats["armor_slate"], bevel=0.02, segments=2, uv_scale=uv_b))
        for s, tag in ((-1.0, "L"), (1.0, "R")):
            objs.append(add_beveled_box(f"Med_FlankWall_{tag}", (0.16, 4.90, 2.55), (s * 2.36, -1.70, 0.25),
                                        mats["bridge_frame"], bevel=0.02, segments=2, uv_scale=uv_b))
            objs.append(add_beveled_box(f"Med_CrewConsole_{tag}", (0.55, 1.45, 0.82), (s * 1.92, -1.45, -0.52),
                                        mats["armor_dark"], bevel=0.025, segments=2, uv_scale=uv_b))
            objs.append(add_beveled_box(f"Med_CrewScreen_{tag}", (0.06, 1.18, 0.42), (s * 1.66, -1.45, -0.10),
                                        glow_mat, rot_deg=(0.0, -s * 14.0, 0.0), bevel=0.01, uv_scale=uv_b))
            objs.append(add_beveled_box(f"Med_CrewCouch_{tag}", (0.58, 0.62, 0.92), (s * 1.28, -1.55, -0.45),
                                        mats["bridge_pad"], bevel=0.03, segments=2, uv_scale=uv_b))
            objs.append(add_beveled_box(f"Corv_Brace_{tag}", (0.05, 0.65, 0.05), (s * (p_x - 0.05), 0.72, top_z - 0.06),
                                        trim_mat, rot_deg=(12.0, s * 10.0, 0.0), bevel=0.01, segments=2, uv_scale=uv_b))
    else:
        # LARGE_CIC (6.4 m W x 7.4 m L x 3.0 m H): deep armored windowless internal CIC vault!
        objs.append(add_beveled_box("Bridge_DeckFloor", (6.40, 7.40, 0.12), (0.0, -2.10, -1.04),
                                    mats["bridge_deck"], bevel=0.025, segments=2, uv_scale=uv_b))
        objs.append(add_beveled_box("Cic_ArmoredRoof", (6.40, 6.20, 0.18), (0.0, -2.55, 1.88),
                                    mats["armor_dark"], bevel=0.03, segments=2, uv_scale=uv_b))
        objs.append(add_beveled_box("Cic_RearVault", (6.40, 0.24, 3.00), (0.0, -5.68, 0.42),
                                    mats["armor_dark"], bevel=0.03, segments=2, uv_scale=uv_b))
        objs.append(add_beveled_box("Cic_HoloPedestal", (1.65, 1.65, 0.84), (0.0, -2.15, -0.58),
                                    mats["armor_slate"], bevel=0.04, segments=2, uv_scale=uv_b))
        objs.append(add_beveled_box("Cic_HoloGlowRim", (1.42, 1.42, 0.04), (0.0, -2.15, -0.14),
                                    mats["glow_cyan"], bevel=0.01, uv_scale=uv_b))
        for s, tag in ((-1.0, "L"), (1.0, "R")):
            objs.append(add_beveled_box(f"Cic_VaultWall_{tag}", (0.24, 6.90, 3.00), (s * 3.16, -2.25, 0.42),
                                        mats["armor_dark"], bevel=0.03, segments=2, uv_scale=uv_b))
            for ri, ry in enumerate((-4.2, -2.4, -0.6)):
                objs.append(add_beveled_box(f"Cic_WallRib_{tag}_{ri}", (0.28, 0.24, 2.90), (s * 2.98, ry, 0.42),
                                            mats["armor_slate"], bevel=0.02, segments=2, uv_scale=uv_b))
                objs.append(add_beveled_box(f"Cic_Rack_{tag}_{ri}", (0.62, 1.35, 1.45), (s * 2.62, ry - 0.72, -0.22),
                                            mats["bridge_frame"], bevel=0.025, segments=2, uv_scale=uv_b))
                objs.append(add_beveled_box(f"Cic_Screen_{tag}_{ri}", (0.06, 1.10, 0.48), (s * 2.28, ry - 0.72, 0.18),
                                            glow_mat if ri % 2 == 0 else mats["glow_cyan"], bevel=0.01, uv_scale=uv_b))
        objs.append(add_beveled_box("Tug_GantryCenter", (0.055, 0.055, 0.15), (0.0, 1.00, top_z + 0.02), frame_mat, bevel=0.01, segments=2, uv_scale=uv_b))
        objs.append(add_beveled_box("Tug_CageRail", (p_x * 1.9, 0.04, 0.04), (0.0, 1.08, top_z - 0.04), mats["gunmetal"], bevel=0.008, segments=2, uv_scale=uv_b))

    _, t0, t1, t2 = build_lod_triplet(objs, f"Bridge_{kind}", 26500, 7200, 2000, target_lod0_max=52000)
    return t0, t1, t2


def build_asteroid(idx: int, mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    return build_asteroid_mesh(idx, mats["asteroid_rock"])
