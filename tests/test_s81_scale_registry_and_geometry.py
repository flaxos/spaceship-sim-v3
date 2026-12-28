"""Sprint 81 (ADR-075) tests: 1:1 Hull Geometry Specs, Scale Registry, Locked Hull Track ID & Wire Budget."""
from __future__ import annotations

import copy
import json
import unittest

from flight_lab.hulls.schema import VALID_HULLS, load_hull, validate_hull
from flight_lab.scale_registry import (
    BRIDGE_INTERIOR_DIMS_M,
    EXTERIOR_CAMERA_FAR_M,
    EXTERIOR_CAMERA_NEAR_M,
    EXTERIOR_SHADOW_MAX_DIST_M,
    INTERIOR_CAMERA_FAR_M,
    INTERIOR_CAMERA_NEAR_M,
    STRUCTURE_GEOMETRY,
    all_hull_geometries,
    export_scale_registry,
    hull_geometry,
    orbit_camera_distance_m,
    structure_geometry,
    visual_station_berth_offset_m,
)
from flight_lab.simulation import Simulation


class Sprint81ScaleRegistryAndGeometryTests(unittest.TestCase):
    EXPECTED_LENGTHS_M = {
        "zephyr_racer": 24.0,
        "kestrel_recon": 28.0,
        "lab_courier": 32.0,
        "morrigan_patrol": 36.0,
        "horizon_scout": 38.0,
        "corvette_escort": 46.0,
        "umbra_stealth": 52.0,
        "heavy_tug": 58.0,
        "kepler_research": 64.0,
        "helios_yacht": 68.0,
        "belter_ferry": 86.0,
        "sol_clipper": 92.0,
        "bastion_gunship": 108.0,
        "halberd_destroyer": 136.0,
        "canton_ice_hauler": 185.0,
        "aegis_cruiser": 185.0,
    }

    def test_all_six_hull_manifests_have_canonical_1to1_geometry(self):
        self.assertEqual(set(VALID_HULLS), set(self.EXPECTED_LENGTHS_M))
        all_geom = all_hull_geometries()
        for hid, exp_len in self.EXPECTED_LENGTHS_M.items():
            manifest = load_hull(hid)
            g = manifest["geometry"]
            self.assertAlmostEqual(g["dimensions_m"][0], exp_len, places=2)
            self.assertGreater(g["dimensions_m"][1], 0.0)
            self.assertGreater(g["dimensions_m"][2], 0.0)
            self.assertGreaterEqual(g["bounding_radius_m"], exp_len * 0.5)
            # Nose dock collar at +L/2, drive bell at -L/2
            self.assertAlmostEqual(g["dock_collar_offset_m"][0], exp_len * 0.5, places=2)
            self.assertAlmostEqual(g["drive_bell_offset_m"][0], -exp_len * 0.5, places=2)
            self.assertIn(hid, all_geom)

        self.assertEqual(hull_geometry("kestrel_recon")["bridge_class"], "SMALL_CANOPY")
        self.assertEqual(hull_geometry("corvette_escort")["bridge_class"], "MEDIUM_DECK")
        self.assertEqual(hull_geometry("bastion_gunship")["bridge_class"], "LARGE_CIC")
        self.assertEqual(hull_geometry("heavy_tug")["bridge_class"], "LARGE_CIC")

    def test_hull_schema_rejects_invalid_geometry(self):
        base = load_hull("corvette_escort")

        bad_missing = copy.deepcopy(base)
        del bad_missing["geometry"]
        with self.assertRaises(ValueError):
            validate_hull(bad_missing)

        bad_dim = copy.deepcopy(base)
        bad_dim["geometry"]["dimensions_m"] = [0.0, 12.0, 12.0]
        with self.assertRaises(ValueError):
            validate_hull(bad_dim)

        bad_bcls = copy.deepcopy(base)
        bad_bcls["geometry"]["bridge_class"] = "TINY_POD"
        with self.assertRaises(ValueError):
            validate_hull(bad_bcls)

        bad_muz = copy.deepcopy(base)
        bad_muz["geometry"]["muzzle_offsets_m"] = {"railgun": [[1.0, 2.0]]}
        with self.assertRaises(ValueError):
            validate_hull(bad_muz)

    def test_scale_registry_structures_bridges_and_depth_invariants(self):
        self.assertEqual(structure_geometry("belt_station")["dimensions_m"], [640.0, 260.0, 260.0])
        self.assertEqual(structure_geometry("belt_station")["collar_diameter_m"], 18.0)
        self.assertEqual(structure_geometry("freighter_hull")["dimensions_m"][0], 185.0)
        self.assertEqual(structure_geometry("wreck_hulk")["dimensions_m"][0], 42.0)
        self.assertEqual(structure_geometry("salvage_pod")["dimensions_m"][0], 14.0)
        self.assertEqual(structure_geometry("nav_beacon")["dimensions_m"][2], 10.0)
        self.assertEqual(set(BRIDGE_INTERIOR_DIMS_M), {"SMALL_CANOPY", "MEDIUM_DECK", "LARGE_CIC"})

        # Orbit camera distance scales proportionally with ship length (Bastion > Tug > Meridian > Kestrel)
        self.assertGreater(orbit_camera_distance_m("bastion_gunship"), orbit_camera_distance_m("heavy_tug"))
        self.assertGreater(orbit_camera_distance_m("heavy_tug"), orbit_camera_distance_m("corvette_escort"))
        self.assertGreater(orbit_camera_distance_m("corvette_escort"), orbit_camera_distance_m("kestrel_recon"))
        self.assertAlmostEqual(orbit_camera_distance_m("corvette_escort"), 66.7, places=1)

        # Visual berth collar flush offset matches ship nose collar (+half length)
        self.assertAlmostEqual(visual_station_berth_offset_m("corvette_escort"), 23.0, places=2)
        self.assertAlmostEqual(visual_station_berth_offset_m("heavy_tug"), 29.0, places=2)
        self.assertAlmostEqual(visual_station_berth_offset_m("bastion_gunship"), 54.0, places=2)
        self.assertAlmostEqual(visual_station_berth_offset_m("corvette_escort", station_collar_at_origin=False), 343.0, places=2)

        reg = export_scale_registry()
        self.assertEqual(reg["depth_layers"]["exterior_near_m"], EXTERIOR_CAMERA_NEAR_M)
        self.assertEqual(reg["depth_layers"]["exterior_far_m"], EXTERIOR_CAMERA_FAR_M)
        self.assertEqual(reg["depth_layers"]["exterior_shadow_max_m"], EXTERIOR_SHADOW_MAX_DIST_M)
        self.assertEqual(reg["depth_layers"]["interior_near_m"], INTERIOR_CAMERA_NEAR_M)
        self.assertEqual(reg["depth_layers"]["interior_far_m"], INTERIOR_CAMERA_FAR_M)
        self.assertEqual(set(reg["structures"]), set(STRUCTURE_GEOMETRY))

    def test_locked_ship_track_exposes_hull_id_with_fow_and_zero_sandbox_bloat(self):
        # 1. Idle sector_sandbox_v2 Wire snapshot stays <= 15,000 B
        sandbox = Simulation("sector_sandbox_v2", epoch="s81_idle")
        sandbox.step([])
        snap_idle = sandbox.snapshot_for(sandbox.primary_ship_id)
        encoded = json.dumps(snap_idle, separators=(",", ":")).encode("utf-8")
        self.assertLessEqual(len(encoded), 15_000, f"Idle sector_sandbox_v2 snapshot exceeded 15 KB: {len(encoded)} B")

        # 2. In knife_fight_01, LOCKED track on corsair_raider exposes hull_id == 'corvette_escort'
        kf = Simulation("knife_fight_01", epoch="s81_fow", solo_mode=True)
        kf.ships["vanguard"].sensors.set_mode("ACTIVE")
        kf.step([])
        tr_locked = kf.snapshot_for("vanguard")["tracks"].get("corsair_raider", {})
        self.assertEqual(tr_locked.get("lock_quality"), "LOCKED")
        self.assertEqual(tr_locked.get("hull_id"), kf.ships["corsair_raider"].systems.hull_id)
        self.assertEqual(tr_locked.get("hull_id"), "morrigan_patrol")

        # 3. Fog-of-War: when corsair_raider drops to COARSE/far passive track, hull_id is NOT leaked
        kf.ships["vanguard"].sensors.set_mode("PASSIVE")
        kf.ships["corsair_raider"].motion.position = (16000.0, 0.0, 0.0)
        kf.ships["corsair_raider"].delivered = 0.0
        kf.ships["corsair_raider"].sensors.set_mode("PASSIVE")
        kf.step([])
        tr_far = kf.snapshot_for("vanguard")["tracks"].get("corsair_raider", {})
        if tr_far and tr_far.get("lock_quality") != "LOCKED":
            self.assertNotIn("hull_id", tr_far)


if __name__ == "__main__":
    unittest.main()
