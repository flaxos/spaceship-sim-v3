"""High-poly hard-surface builders for all 6 hulls, stations, wrecks, beacons, asteroids & bridges."""
from __future__ import annotations

import math
import bpy
from mathutils import Vector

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
    add_torus,
    add_truss_bay,
    build_asteroid_mesh,
    build_lod_triplet,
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


def build_corvette(mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """Tachi / Rocinante-class fast attack escort frigate (+Y forward, +X starboard, +Z dorsal)."""
    objs: list[bpy.types.Object] = []
    # 12-sided chamfered chisel spine loft
    objs.append(add_lofted_hull("Corv_Spine", [
        (-1.88, 0.48, 0.46, 0.45),
        (-1.55, 0.62, 0.56, 0.42),
        (-0.65, 0.66, 0.60, 0.40),
        (0.55, 0.62, 0.54, 0.42),
        (1.45, 0.50, 0.44, 0.45),
        (2.35, 0.34, 0.30, 0.48),
        (2.82, 0.18, 0.16, 0.55),
    ], mats["armor_slate"], sides=12, bevel=0.022))

    # MCRN red prow armor cowling & dorsal armored deckhouse
    objs.append(add_lofted_hull("Corv_ProwCowling", [
        (1.15, 0.54, 0.48, 0.40),
        (1.95, 0.42, 0.36, 0.42),
        (2.68, 0.24, 0.20, 0.50),
    ], mats["mcrn_red"], sides=10, bevel=0.018))
    objs.append(add_beveled_box("Corv_UpperDeck", (0.64, 2.35, 0.26), (0.0, 0.10, 0.56),
                                mats["armor_dark"], bevel=0.04, segments=3, taper_y=0.72))
    objs.append(add_beveled_box("Corv_VentralKeel", (0.52, 2.50, 0.20), (0.0, -0.05, -0.54),
                                mats["armor_dark"], bevel=0.035, segments=3, taper_y=0.75))

    # Side armored missile sponsons + recessed VLS torpedo doors
    for s, tag in ((-1.0, "L"), (1.0, "R")):
        objs.append(add_beveled_box(f"Corv_Sponson_{tag}", (0.38, 1.55, 0.42),
                                    (s * 0.72, -0.35, -0.04), mats["armor_dark"], bevel=0.04, segments=3, taper_y=0.80))
        objs.append(add_beveled_box(f"Corv_ArmorPlate_{tag}", (0.10, 1.85, 0.30),
                                    (s * 0.68, 0.45, 0.14), mats["armor_light"], bevel=0.02, segments=2))
        for k, y_vls in enumerate((0.25, 0.62)):
            objs.append(add_beveled_box(f"Corv_VLS_{tag}_{k}", (0.14, 0.24, 0.12),
                                        (s * 0.52, y_vls, 0.46), mats["mcrn_red"], bevel=0.014, segments=2))
        objs.extend(add_rcs_quad_blister(f"Corv_RCS_Fwd_{tag}", (s * 0.46, 1.85, 0.0), mats, side_x=s, scale=0.85))
        objs.extend(add_rcs_quad_blister(f"Corv_RCS_Aft_{tag}", (s * 0.86, -1.25, 0.0), mats, side_x=s, scale=0.95))
        objs.extend(add_radiator_wing(f"Corv_RadMount_{tag}", (s * 0.78, -0.95, 0.06), 0.36, 0.95, mats, side_x=s))

    # Ribbed hull frames, fixed spinal railgun, 2 rotary PDC turrets, sensor mast, airlock & Epstein drive bell
    objs.extend(_hull_armor_ribs("Corv", [-1.25, -0.55, 0.15, 0.85], 0.58, 0.52, mats["armor_light"]))
    objs.extend(add_railgun_assembly("Corv_Rail", (0.0, 1.35, 0.74), 2.35, mats))
    objs.extend(add_pdc_turret_pod("Corv_PDC_Dorsal", (0.0, -0.68, 0.66), mats, scale=0.95))
    objs.extend(add_pdc_turret_pod("Corv_PDC_Ventral", (0.0, 0.45, -0.62), mats, scale=0.95, flip_z=True))
    objs.extend(add_sensor_mast("Corv_Mast", (0.0, -0.05, 0.70), 0.85, mats))
    objs.extend(add_docking_collar("Corv_Airlock", (0.64, 0.92, -0.14), 0.22, mats, axis="X"))
    objs.extend(add_epstein_bell("Corv_Drive", (0.0, -1.96, 0.0), 0.92, mats))

    # Navigation strips & recessed bridge optics
    objs.append(add_beveled_box("Corv_NavStrip_Fwd", (0.06, 0.62, 0.05), (0.0, 2.48, 0.28), mats["glow_cyan"], bevel=0.008))
    objs.append(add_beveled_box("Corv_Strobe_L", (0.05, 0.18, 0.05), (-0.90, -0.55, 0.16), mats["glow_amber"], bevel=0.006))
    objs.append(add_beveled_box("Corv_Strobe_R", (0.05, 0.18, 0.05), (0.90, -0.55, 0.16), mats["glow_cyan"], bevel=0.006))

    _, t0, t1, t2 = build_lod_triplet(objs, "Corvette", 20000, 7200, 1800)
    return t0, t1, t2


def build_bastion_gunship(mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """Bastion heavy siege cruiser with twin spinal railguns, 4 rotary PDCs & twin Epstein drives."""
    objs: list[bpy.types.Object] = []
    objs.append(add_lofted_hull("Bast_Core", [
        (-2.15, 0.86, 0.66, 0.38),
        (-1.20, 1.02, 0.74, 0.36),
        (0.40, 0.98, 0.70, 0.36),
        (1.65, 0.82, 0.58, 0.40),
        (2.70, 0.60, 0.44, 0.44),
        (3.12, 0.38, 0.28, 0.50),
    ], mats["armor_dark"], sides=12, bevel=0.028))
    objs.append(add_lofted_hull("Bast_ProwArmor", [
        (1.30, 0.88, 0.62, 0.38),
        (2.45, 0.66, 0.48, 0.42),
        (3.04, 0.44, 0.32, 0.48),
    ], mats["mcrn_red"], sides=10, bevel=0.022))

    # Heavy broadside armored torpedo wings + truss cradles
    for s, tag in ((-1.0, "L"), (1.0, "R")):
        objs.append(add_beveled_box(f"Bast_Broadside_{tag}", (0.72, 2.35, 0.48),
                                    (s * 1.18, -0.25, 0.0), mats["armor_slate"], bevel=0.045, segments=3, taper_y=0.84))
        objs.append(add_beveled_box(f"Bast_Shoulder_{tag}", (0.48, 1.55, 0.28),
                                    (s * 0.96, 0.95, 0.34), mats["armor_light"], bevel=0.03, segments=2))
        for k, y_v in enumerate((-0.85, -0.35, 0.15, 0.65)):
            objs.append(add_beveled_box(f"Bast_VLS_{tag}_{k}", (0.24, 0.28, 0.14),
                                        (s * 1.24, y_v, 0.28), mats["mcrn_red"], bevel=0.015, segments=2))
        objs.extend(add_railgun_assembly(f"Bast_Rail_{tag}", (s * 0.42, 1.45, 0.78), 2.75, mats))
        objs.extend(add_pdc_turret_pod(f"Bast_PDC_Side_{tag}", (s * 1.48, -0.15, 0.24), mats, scale=0.92))
        objs.extend(add_rcs_quad_blister(f"Bast_RCS_Fwd_{tag}", (s * 0.78, 2.15, 0.0), mats, side_x=s, scale=1.05))
        objs.extend(add_rcs_quad_blister(f"Bast_RCS_Aft_{tag}", (s * 1.48, -1.45, 0.0), mats, side_x=s, scale=1.15))
        objs.extend(add_epstein_bell(f"Bast_Drive_{tag}", (s * 0.48, -2.28, 0.0), 0.92, mats))
        objs.extend(add_radiator_wing(f"Bast_Rad_{tag}", (s * 1.42, -0.85, -0.05), 0.46, 1.35, mats, side_x=s))

    objs.extend(_hull_armor_ribs("Bast", [-1.55, -0.75, 0.05, 0.85, 1.65], 0.90, 0.66, mats["armor_light"]))
    objs.extend(add_pdc_turret_pod("Bast_PDC_Dorsal", (0.0, -0.80, 0.76), mats, scale=1.05))
    objs.extend(add_pdc_turret_pod("Bast_PDC_Ventral", (0.0, 0.35, -0.72), mats, scale=1.05, flip_z=True))
    objs.extend(add_sensor_mast("Bast_Mast", (0.0, 0.05, 0.78), 1.05, mats))
    objs.append(add_beveled_box("Bast_BridgeCitadel", (0.96, 0.85, 0.38), (0.0, 2.05, 0.56), mats["armor_dark"], bevel=0.04))
    objs.append(add_beveled_box("Bast_BridgeSlit", (0.76, 0.14, 0.09), (0.0, 2.48, 0.56), mats["glow_amber"], bevel=0.01))

    _, t0, t1, t2 = build_lod_triplet(objs, "Bastion", 26000, 8200, 2100)
    return t0, t1, t2


def build_heavy_tug(mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """Industrial Belt salvage & tender tug with open space-frame chassis, fuel drums & grapple arms."""
    objs: list[bpy.types.Object] = []
    # Core armored engineering spine + exposed truss bays
    objs.append(add_lofted_hull("Tug_Core", [
        (-1.65, 0.68, 0.54, 0.36),
        (-0.20, 0.76, 0.58, 0.36),
        (1.25, 0.72, 0.54, 0.38),
    ], mats["armor_slate"], sides=10, bevel=0.025))
    objs.extend(add_truss_bay("Tug_Truss_L", (-1.05, 0.15, 0.0), 0.42, 2.8, 0.48, 5, mats))
    objs.extend(add_truss_bay("Tug_Truss_R", (1.05, 0.15, 0.0), 0.42, 2.8, 0.48, 5, mats))

    # Heavy forward amber shock bumper & twin hydraulic salvage claws
    objs.append(add_beveled_box("Tug_Bumper", (2.55, 0.68, 0.78), (0.0, 1.55, 0.0), mats["tug_amber"], bevel=0.055, segments=3))
    objs.append(add_beveled_box("Tug_Cab", (1.15, 0.82, 0.46), (0.0, 1.32, 0.54), mats["armor_light"], bevel=0.04, segments=3))
    objs.append(add_beveled_box("Tug_CabGlass", (0.92, 0.12, 0.20), (0.0, 1.72, 0.54), mats["glow_amber"], bevel=0.012))

    # 4 external pressurized propellant/coolant tender tanks with end-domes & collars
    tank_prof = [(-0.98, 0.12), (-0.86, 0.34), (-0.70, 0.38), (0.70, 0.38), (0.86, 0.34), (0.98, 0.12)]
    for sx, stag in ((-0.82, "L"), (0.82, "R")):
        for sz, ztag in ((0.46, "Top"), (-0.42, "Bot")):
            objs.append(add_lathe_profile(f"Tug_Tank_{stag}_{ztag}", tank_prof, mats["armor_light"],
                                          (sx, -0.35, sz), axis="Y", segs=24))
            for ry in (-0.52, 0.0, 0.52):
                objs.append(add_torus(f"Tug_Strap_{stag}_{ztag}_{int(ry*100)}", 0.39, 0.025,
                                      (sx, -0.35 + ry, sz), mats["tug_amber"], axis="Y", segs=24, ring_segs=8))
        # Forward articulated grapple booms
        objs.append(add_beveled_box(f"Tug_ArmBase_{stag}", (0.28, 1.45, 0.28),
                                    (sx * 1.42, 2.25, 0.0), mats["gunmetal"], bevel=0.03, segments=2))
        objs.append(add_beveled_box(f"Tug_ClawTip_{stag}", (0.20, 0.72, 0.22),
                                    (sx * 1.24, 3.05, 0.0), mats["tug_amber"],
                                    rot_deg=(0.0, 0.0, -18.0 if sx > 0 else 18.0), bevel=0.025, segments=2))
        objs.extend(add_rcs_quad_blister(f"Tug_RCS_{stag}", (sx * 1.46, -1.25, 0.0), mats, side_x=1.0 if sx > 0 else -1.0, scale=1.0))
        objs.extend(add_epstein_bell(f"Tug_Drive_{stag}", (sx * 0.56, -1.86, 0.0), 0.78, mats))

    # Central tow winch drum, umbilical docking collar & utility PDC
    objs.append(add_lathe_profile("Tug_WinchDrum", [(-0.22, 0.26), (0.22, 0.26)], mats["copper_coil"],
                                  (0.0, 1.98, -0.04), axis="X", segs=24))
    objs.extend(add_docking_collar("Tug_UmbilicalPort", (0.0, 1.92, -0.34), 0.26, mats, axis="Y"))
    objs.extend(add_pdc_turret_pod("Tug_PDC", (0.0, -0.65, 0.64), mats, scale=0.88))
    objs.extend(add_sensor_mast("Tug_BeaconMast", (0.0, 1.05, 0.84), 0.78, mats))

    _, t0, t1, t2 = build_lod_triplet(objs, "HeavyTug", 22000, 7400, 1850)
    return t0, t1, t2


def build_lab_courier(mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """High-TWR blockade runner & orbital courier with whipple fairing and pressurized science bay."""
    objs: list[bpy.types.Object] = []
    objs.append(add_lofted_hull("Cour_Hull", [
        (-1.72, 0.44, 0.36, 0.50),
        (-0.80, 0.58, 0.44, 0.48),
        (0.65, 0.52, 0.40, 0.48),
        (1.65, 0.38, 0.30, 0.52),
        (2.48, 0.20, 0.16, 0.60),
    ], mats["armor_light"], sides=14, bevel=0.02))
    objs.append(add_lofted_hull("Cour_Fairing", [
        (0.95, 0.46, 0.34, 0.48),
        (1.95, 0.30, 0.22, 0.52),
        (2.58, 0.14, 0.12, 0.60),
    ], mats["courier_violet"], sides=12, bevel=0.018))

    # Pressurized ribbed dorsal science/cargo module
    pod_prof = [(-0.82, 0.16), (-0.70, 0.32), (0.68, 0.32), (0.80, 0.16)]
    objs.append(add_lathe_profile("Cour_SciPod", pod_prof, mats["armor_dark"], (0.0, -0.15, 0.50), axis="Y", segs=28))
    for ry in (-0.45, 0.0, 0.45):
        objs.append(add_torus(f"Cour_PodRing_{int(ry*100)}", 0.335, 0.024, (0.0, -0.15 + ry, 0.50),
                              mats["courier_violet"], axis="Y", segs=28, ring_segs=10))

    # Forward sensor boom, side propellant pods, RCS, radiators, PDC & drive bell
    objs.extend(add_truss_bay("Cour_SensorBoom", (0.0, 1.62, 0.42), 0.14, 1.55, 0.14, 5, mats))
    for s, tag in ((-1.0, "L"), (1.0, "R")):
        objs.append(add_lathe_profile(f"Cour_AuxTank_{tag}", [(-0.65, 0.10), (-0.52, 0.20), (0.52, 0.20), (0.65, 0.10)],
                                      mats["armor_slate"], (s * 0.68, -0.65, -0.04), axis="Y", segs=20))
        objs.extend(add_rcs_quad_blister(f"Cour_RCS_Fwd_{tag}", (s * 0.44, 1.50, 0.0), mats, side_x=s, scale=0.76))
        objs.extend(add_rcs_quad_blister(f"Cour_RCS_Aft_{tag}", (s * 0.68, -1.30, 0.0), mats, side_x=s, scale=0.82))
        objs.extend(add_radiator_wing(f"Cour_Rad_{tag}", (s * 0.62, -0.85, 0.10), 0.34, 0.90, mats, side_x=s))

    objs.extend(_hull_armor_ribs("Cour", [-1.05, -0.25, 0.55], 0.52, 0.40, mats["armor_slate"]))
    objs.extend(add_pdc_turret_pod("Cour_PDC", (0.0, -0.75, -0.44), mats, scale=0.82, flip_z=True))
    objs.extend(add_docking_collar("Cour_Dock", (0.0, 0.45, -0.42), 0.22, mats, axis="Z"))
    objs.extend(add_sensor_mast("Cour_Dish", (0.0, 0.72, 0.58), 0.78, mats))
    objs.extend(add_epstein_bell("Cour_Drive", (0.0, -1.84, 0.0), 0.80, mats))
    objs.append(add_beveled_box("Cour_NavGlow", (0.36, 0.10, 0.05), (0.0, 2.38, 0.16), mats["glow_cyan"], bevel=0.008))

    _, t0, t1, t2 = build_lod_triplet(objs, "LabCourier", 19000, 6600, 1650)
    return t0, t1, t2


def build_kestrel_recon(mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """Stealth angular recon scout with radar-absorbent chines, swept stealth fins & shrouded bell."""
    objs: list[bpy.types.Object] = []
    objs.append(add_lofted_hull("Kest_Spine", [
        (-1.68, 0.38, 0.28, 0.34),
        (-0.70, 0.52, 0.34, 0.34),
        (0.75, 0.44, 0.30, 0.36),
        (1.85, 0.30, 0.20, 0.38),
        (2.85, 0.12, 0.09, 0.42),
    ], mats["armor_dark"], sides=8, bevel=0.016))
    objs.append(add_lofted_hull("Kest_NoseOptics", [
        (1.45, 0.34, 0.22, 0.36),
        (2.45, 0.18, 0.12, 0.40),
        (2.92, 0.09, 0.07, 0.45),
    ], mats["recon_cyan"], sides=8, bevel=0.012))

    # Swept stealth thermal-baffle wings & ventral/dorsal stabilizers
    for s, tag in ((-1.0, "L"), (1.0, "R")):
        objs.append(add_beveled_box(f"Kest_Wing_{tag}", (1.18, 1.35, 0.09),
                                    (s * 0.84, -0.25, 0.0), mats["armor_slate"],
                                    rot_deg=(0.0, 0.0, -22.0 if s < 0 else 22.0), bevel=0.018, segments=2, taper_y=0.62))
        objs.append(add_beveled_box(f"Kest_Chine_{tag}", (0.28, 2.25, 0.14),
                                    (s * 0.46, 0.25, -0.02), mats["armor_dark"], bevel=0.018, segments=2, taper_y=0.58))
        objs.extend(add_rcs_quad_blister(f"Kest_RCS_{tag}", (s * 1.18, -0.58, 0.0), mats, side_x=s, scale=0.70))
        objs.extend(add_radiator_wing(f"Kest_StealthRad_{tag}", (s * 0.48, -1.05, 0.05), 0.38, 0.80, mats, side_x=s))

    # Dorsal stealth fin, IR/EM passive optics head, shrouded drive baffle & ventral PDC
    objs.append(add_beveled_box("Kest_SensorFin", (0.08, 1.05, 0.62), (0.0, 0.45, 0.46),
                                mats["recon_cyan"], bevel=0.014, segments=2, taper_y=0.52))
    objs.extend(add_pdc_turret_pod("Kest_PDC", (0.0, -0.35, -0.36), mats, scale=0.76, flip_z=True))
    objs.extend(add_sensor_mast("Kest_Mast", (0.0, 0.72, 0.56), 0.76, mats))
    objs.extend(add_epstein_bell("Kest_Drive", (0.0, -1.78, 0.0), 0.72, mats))
    # Exhaust IR shroud baffles
    for s, tag in ((-1.0, "L"), (1.0, "R")):
        objs.append(add_beveled_box(f"Kest_Shroud_{tag}", (0.10, 0.78, 0.58),
                                    (s * 0.50, -1.96, 0.0), mats["armor_dark"], bevel=0.016, segments=2))
    objs.append(add_beveled_box("Kest_Lens", (0.18, 0.12, 0.08), (0.0, 2.86, 0.06), mats["glow_cyan"], bevel=0.008))

    _, t0, t1, t2 = build_lod_triplet(objs, "Kestrel", 19000, 6500, 1600)
    return t0, t1, t2


def build_morrigan_patrol(mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """Morrigan-class patrol interceptor with sleek teal prow, twin PDCs, cheek torpedo pods & stub wings."""
    objs: list[bpy.types.Object] = []
    objs.append(add_lofted_hull("Morr_Body", [
        (-1.76, 0.44, 0.38, 0.44),
        (-0.85, 0.54, 0.46, 0.42),
        (0.55, 0.50, 0.42, 0.42),
        (1.60, 0.38, 0.32, 0.46),
        (2.58, 0.20, 0.16, 0.52),
    ], mats["armor_slate"], sides=12, bevel=0.02))
    objs.append(add_lofted_hull("Morr_Bow", [
        (1.05, 0.46, 0.36, 0.42),
        (1.95, 0.34, 0.26, 0.46),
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

    objs.extend(_hull_armor_ribs("Morr", [-1.15, -0.35, 0.45], 0.48, 0.42, mats["armor_light"]))
    objs.extend(add_railgun_assembly("Morr_SpinalGun", (0.0, 1.25, 0.54), 1.95, mats))
    objs.extend(add_pdc_turret_pod("Morr_PDC_Dorsal", (0.0, -0.68, 0.48), mats, scale=0.86))
    objs.extend(add_pdc_turret_pod("Morr_PDC_Ventral", (0.0, 0.25, -0.46), mats, scale=0.86, flip_z=True))
    objs.extend(add_sensor_mast("Morr_Mast", (0.0, -0.02, 0.54), 0.78, mats))
    objs.extend(add_epstein_bell("Morr_Drive", (0.0, -1.86, 0.0), 0.82, mats))
    objs.append(add_beveled_box("Morr_Transponder", (0.28, 0.10, 0.05), (0.0, 2.48, 0.20), mats["glow_amber"], bevel=0.006))

    _, t0, t1, t2 = build_lod_triplet(objs, "Morrigan", 20000, 6800, 1700)
    return t0, t1, t2


def build_freighter(mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """Belt bulk ore/ice hauler with long open girder spine, 6 modular cargo pods & aft drive tower."""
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

    _, t0, t1, t2 = build_lod_triplet(objs, "Freighter", 19000, 6400, 1600)
    return t0, t1, t2


def build_wreck_hulk(mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """Torn derelict hull section with sheared girders, ruptured bulkheads & glowing reactor ember."""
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

    _, t0, t1, t2 = build_lod_triplet(objs, "WreckHulk", 12000, 4200, 1200)
    return t0, t1, t2


def build_nav_beacon(mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """High-poly orbital navigation relay buoy with solar paddles, gyro rings & strobe core."""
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

    _, t0, t1, t2 = build_lod_triplet(objs, "NavBeacon", 14000, 4800, 1250)
    return t0, t1, t2


def build_belt_station(mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """High-poly Tycho/Ceres orbital Belt Station with rotating CentrifugeDrum child hierarchy."""
    # 1. Static station spine, docking bay, solar/radiator farms & fuel depot spheres
    static_objs: list[bpy.types.Object] = []
    static_objs.extend(add_truss_bay("Sta_MainSpine", (0.0, -5.2, 0.0), 1.25, 11.2, 1.25, 9, mats))
    static_objs.append(add_lofted_hull("Sta_DockHub", [
        (-1.2, 1.05, 1.05, 0.44),
        (-0.2, 1.25, 1.25, 0.44),
        (0.35, 1.10, 1.10, 0.48),
    ], mats["armor_dark"], sides=12, bevel=0.03))
    static_objs.extend(add_docking_collar("Sta_DockCollar", (0.0, 0.45, 0.0), 1.85, mats, axis="Y"))
    for s, tag in ((-1.0, "L"), (1.0, "R")):
        static_objs.append(add_beveled_box(f"Sta_GuideRail_{tag}", (0.24, 3.8, 0.24),
                                           (s * 2.18, -1.1, 0.0), mats["glow_amber"], bevel=0.025, segments=2))
        # Large solar & radiator wings aft of centrifuge
        static_objs.append(add_beveled_box(f"Sta_SolarWing_{tag}", (4.2, 1.85, 0.10),
                                           (s * 3.1, -8.8, 0.0), mats["station_solar"], bevel=0.02, segments=2))
        static_objs.extend(add_radiator_wing(f"Sta_RadBank_{tag}", (s * 0.9, -2.4, 0.0), 2.4, 2.2, mats, side_x=s))
        # Industrial propellant tanks around aft depot
        for sz, ztag in ((-1.2, "Dn"), (1.2, "Up")):
            static_objs.append(add_lathe_profile(
                f"Sta_FuelTank_{tag}_{ztag}",
                [(-1.1, 0.25), (-0.85, 0.62), (0.85, 0.62), (1.1, 0.25)],
                mats["armor_light"], (s * 1.45, -8.8, sz), axis="Y", segs=22,
            ))
    static_objs.extend(add_sensor_mast("Sta_CommsTower", (0.0, -10.5, 0.95), 1.8, mats))
    _, st0, st1, st2 = build_lod_triplet(static_objs, "StationBody", 26000, 6500, 1600)

    # 2. Rotating CentrifugeDrum empty parent rotated around axis=Y (Godot Z) at runtime!
    drum_empty = bpy.data.objects.new("CentrifugeDrum", None)
    drum_empty.location = Vector((0.0, -5.2, 0.0))
    bpy.context.scene.collection.objects.link(drum_empty)

    drum_objs: list[bpy.types.Object] = []
    # Main double-deck habitat torus + outer structural guard rings
    drum_objs.append(add_torus("Drum_HabRing", 4.45, 0.62, (0.0, 0.0, 0.0), mats["station_ring"],
                               axis="Y", segs=64, ring_segs=20, uv_scale=1.6))
    drum_objs.append(add_torus("Drum_GuardFwd", 4.95, 0.14, (0.0, 0.42, 0.0), mats["armor_dark"],
                               axis="Y", segs=56, ring_segs=12))
    drum_objs.append(add_torus("Drum_GuardAft", 4.95, 0.14, (0.0, -0.42, 0.0), mats["armor_dark"],
                               axis="Y", segs=56, ring_segs=12))
    drum_objs.append(add_lathe_profile("Drum_Hub", [(-0.85, 0.95), (-0.65, 1.22), (0.65, 1.22), (0.85, 0.95)],
                                       mats["armor_light"], (0.0, 0.0, 0.0), axis="Y", segs=32))
    # 4 radial pressurized elevator spokes + 12 outer habitat bay blisters
    for ang_deg in (0.0, 90.0, 180.0, 270.0):
        drum_objs.append(add_beveled_box(f"Drum_Spoke_{int(ang_deg)}", (0.34, 0.38, 8.6),
                                         (0.0, 0.0, 0.0), mats["armor_slate"],
                                         rot_deg=(0.0, ang_deg, 0.0), bevel=0.035, segments=2))
    for k in range(12):
        ang = (k / 12.0) * math.tau
        bx, bz = math.cos(ang) * 4.45, math.sin(ang) * 4.45
        drum_objs.append(add_beveled_box(
            f"Drum_Module_{k}", (0.76, 1.48, 0.56), (bx, 0.0, bz), mats["station_ring"],
            rot_deg=(0.0, math.degrees(ang), 0.0), bevel=0.04, segments=2,
        ))
    _, dt0, dt1, dt2 = build_lod_triplet(drum_objs, "Drum", 22000, 5000, 1200, parent=drum_empty)
    return st0 + dt0, st1 + dt1, st2 + dt2


def build_bridge_hd(kind: str, mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    """High-poly beveled PBR 3D cockpit bridge interior (25k-50k tris LOD0, Sprint 39 hero grade)."""
    # Camera sits at (0, 0, 0) looking +Y (Godot -Z). Keep |X| < 0.72, -0.34 < Z < 0.58 crystal clear!
    if kind == "tug":
        frame_mat = mats["tug_amber"]
        trim_mat = mats["armor_light"]
        glow_mat = mats["glow_amber"]
        p_x, top_z = 1.18, 0.68
    elif kind == "courier":
        frame_mat = mats["courier_violet"]
        trim_mat = mats["armor_slate"]
        glow_mat = mats["glow_cyan"]
        p_x, top_z = 1.06, 0.62
    else:
        frame_mat = mats["armor_slate"]
        trim_mat = mats["mcrn_red"]
        glow_mat = mats["glow_cyan"]
        p_x, top_z = 1.12, 0.64

    objs: list[bpy.types.Object] = []

    # 1. Sculpted canopy A-pillars, gasket channels, overhead brow & bolted glare shield
    for s, tag in ((-1.0, "L"), (1.0, "R")):
        objs.append(add_beveled_box(f"Canopy_Pillar_{tag}", (0.062, 0.085, 1.02),
                                    (s * p_x, 1.04, 0.16), frame_mat, rot_deg=(0.0, s * 8.0, 0.0), bevel=0.012, segments=3))
        objs.append(add_beveled_box(f"Canopy_Gasket_{tag}", (0.025, 0.095, 0.98),
                                    (s * (p_x - 0.03), 1.05, 0.16), mats["gunmetal"], rot_deg=(0.0, s * 8.0, 0.0), bevel=0.005, segments=2))
        # Structural corner brackets & grab handles
        for zb in (-0.22, 0.18, 0.52):
            objs.append(add_beveled_box(f"Pillar_Bolt_{tag}_{int((zb+1)*10)}", (0.075, 0.032, 0.045),
                                        (s * p_x, 1.01, zb), mats["gunmetal"], bevel=0.006, segments=2))
        # Side armored bulkhead coaming, overhead grab rails & circuit-breaker consoles
        objs.append(add_beveled_box(f"Side_Bulkhead_{tag}", (0.18, 1.65, 0.56),
                                    (s * (p_x + 0.15), 0.25, -0.34), mats["bridge_frame"], bevel=0.024, segments=3))
        objs.append(add_beveled_box(f"Side_Switchbank_{tag}", (0.12, 0.92, 0.16),
                                    (s * (p_x + 0.02), 0.35, -0.14), mats["bridge_deck"],
                                    rot_deg=(0.0, s * 28.0, 0.0), bevel=0.015, segments=2))
        objs.append(add_lathe_profile(f"Side_GrabRail_{tag}", [(-0.56, 0.014), (0.56, 0.014)],
                                      trim_mat, (s * (p_x - 0.03), 0.38, -0.02), axis="Y", segs=16))
        objs.append(add_beveled_box(f"Deck_Strip_{tag}", (0.018, 1.15, 0.018),
                                    (s * (p_x - 0.05), 0.42, -0.22), glow_mat, bevel=0.004, segments=2))
        # Recessed row of physical illuminated status breakers on side console
        for bi in range(6):
            by = 0.02 + bi * 0.13
            objs.append(add_beveled_box(f"Breaker_{tag}_{bi}", (0.022, 0.035, 0.022),
                                        (s * (p_x - 0.01), by, -0.08),
                                        glow_mat if bi % 2 == 0 else mats["gunmetal"], bevel=0.004, segments=2))

    # Overhead canopy header arch, spine ribs, breaker housing & warning housing
    objs.append(add_beveled_box("Canopy_Brow", (p_x * 2.12, 0.11, 0.068), (0.0, 1.02, top_z),
                                frame_mat, bevel=0.015, segments=3))
    objs.append(add_beveled_box("Overhead_BreakerPod", (0.96, 0.36, 0.09), (0.0, 0.62, top_z + 0.05),
                                mats["bridge_frame"], bevel=0.018, segments=3))
    for i in range(8):
        bx = -0.35 + i * 0.10
        objs.append(add_beveled_box(f"Overhead_Switch_{i}", (0.024, 0.032, 0.030),
                                    (bx, 0.62, top_z + 0.002), mats["gunmetal"] if i % 3 else glow_mat, bevel=0.004, segments=2))
    objs.append(add_beveled_box("Overhead_Spine_L", (0.07, 1.35, 0.06), (-0.54, 0.38, top_z + 0.06), mats["bridge_frame"], bevel=0.012, segments=2))
    objs.append(add_beveled_box("Overhead_Spine_R", (0.07, 1.35, 0.06), (0.54, 0.38, top_z + 0.06), mats["bridge_frame"], bevel=0.012, segments=2))
    objs.append(add_beveled_box("Overhead_Crossbar", (2.18, 0.11, 0.06), (0.0, 0.12, top_z + 0.07), frame_mat, bevel=0.014, segments=2))

    # Sculpted curved lower glare shield, deck floor plate & armored MFD console bay cowl
    objs.append(add_beveled_box("Glare_Shield_Main", (p_x * 1.96, 0.16, 0.065), (0.0, 1.00, -0.36),
                                trim_mat, bevel=0.018, segments=3))
    objs.append(add_beveled_box("Console_Cowl_Center", (1.88, 0.54, 0.16), (0.0, 0.78, -0.56),
                                mats["bridge_frame"], rot_deg=(-18.0, 0.0, 0.0), bevel=0.025, segments=3))
    objs.append(add_beveled_box("Bridge_DeckFloor", (2.40, 2.20, 0.08), (0.0, 0.15, -0.96),
                                mats["bridge_deck"], bevel=0.015, segments=2))

    # Ergonomic crash-couch gimbal frame & side conduit cable looms visible in freelook
    objs.append(add_beveled_box("CrashCouch_Base", (0.64, 0.68, 0.14), (0.0, -0.05, -0.78),
                                mats["bridge_pad"], bevel=0.03, segments=3))
    for s, tag in ((-1.0, "L"), (1.0, "R")):
        objs.append(add_beveled_box(f"Couch_Arm_{tag}", (0.10, 0.56, 0.09), (s * 0.38, 0.08, -0.54),
                                    mats["bridge_pad"], bevel=0.02, segments=2))
        objs.append(add_lathe_profile(f"Couch_Gimbal_{tag}", [(-0.18, 0.032), (0.18, 0.032)],
                                      mats["gunmetal"], (s * 0.44, -0.04, -0.68), axis="Y", segs=16))
        for ci, cz in enumerate((-0.44, -0.38)):
            objs.append(add_lathe_profile(f"Cable_Conduit_{tag}_{ci}", [(-0.65, 0.016), (0.65, 0.016)],
                                          mats["copper_coil"] if ci == 0 else mats["gunmetal"],
                                          (s * (p_x + 0.04), 0.32, cz), axis="Y", segs=14))
        objs.append(add_beveled_box(f"Side_MFD_Bezel_{tag}", (0.05, 0.34, 0.24),
                                    (s * (p_x + 0.02), 0.68, -0.18), mats["armor_dark"],
                                    rot_deg=(0.0, s * 18.0, 0.0), bevel=0.012, segments=3))

    # Role-specific accents
    if kind == "tug":
        objs.append(add_beveled_box("Tug_GantryCenter", (0.055, 0.055, 0.15), (0.0, 1.00, top_z + 0.02), frame_mat, bevel=0.01, segments=2))
        objs.append(add_beveled_box("Tug_CageRail", (p_x * 1.9, 0.04, 0.04), (0.0, 1.08, top_z - 0.04), mats["gunmetal"], bevel=0.008, segments=2))
    elif kind == "courier":
        objs.append(add_beveled_box("Cour_Winglet_L", (0.36, 0.05, 0.05), (-p_x + 0.15, 1.02, top_z - 0.08),
                                    trim_mat, rot_deg=(0.0, 28.0, 0.0), bevel=0.01, segments=2))
        objs.append(add_beveled_box("Cour_Winglet_R", (0.36, 0.05, 0.05), (p_x - 0.15, 1.02, top_z - 0.08),
                                    trim_mat, rot_deg=(0.0, -28.0, 0.0), bevel=0.01, segments=2))
    else:
        # Corvette armored bulkhead diagonal reinforcement struts (clear of sightline)
        for s, tag in ((-1.0, "L"), (1.0, "R")):
            objs.append(add_beveled_box(f"Corv_Brace_{tag}", (0.05, 0.65, 0.05), (s * (p_x - 0.05), 0.72, top_z - 0.06),
                                        trim_mat, rot_deg=(12.0, s * 10.0, 0.0), bevel=0.01, segments=2))

    _, t0, t1, t2 = build_lod_triplet(objs, f"Bridge_{kind}", 26500, 7200, 2000, target_lod0_max=48000)
    return t0, t1, t2


def build_asteroid(idx: int, mats: dict[str, bpy.types.Material]) -> tuple[int, int, int]:
    return build_asteroid_mesh(idx, mats["asteroid_rock"])
