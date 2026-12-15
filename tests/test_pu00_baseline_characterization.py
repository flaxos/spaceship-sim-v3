"""PU-00 Baseline Characterization Tests (read-only against legacy Simulation behavior).

Reproduces and documents the four persistence/restore gaps identified in
docs/persistent/PERSISTENT_UNIVERSE_PROGRAMME.md plus access-control fallback
and hull endurance baselines on post-Phase-20 main. These tests characterize
existing legacy scenario behavior ONLY; they do not alter gameplay and must
never be used to force a defect to persist inside the new Persistent Universe
runtime (PU-01+).
"""
from copy import deepcopy
import json
import math
import unittest

from flight_lab.hulls.schema import VALID_HULLS, load_hull
from flight_lab.motion import norm, sub
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V2


def _cmd(sim: Simulation, session: str, seq: int, kind: str, **params):
    return session, dict(
        v=VERSION_V2, type=kind, epoch=sim.epoch, session=session, seq=seq, seen_tick=sim.tick, **params
    )


class PU00BaselineCharacterizationTests(unittest.TestCase):
    def test_probe_1_legacy_manifest_restore_omits_arbitrary_extra_ship_id(self) -> None:
        sim = Simulation("fleet_coop_01", seed=5, epoch="pu00_p1", solo_mode=True)
        ckpt = json.loads(json.dumps(sim.export_checkpoint(continuous=True)))
        self.assertEqual(sorted(ckpt["ships"].keys()), ["mule_tug", "vanguard"])

        # Inject a dynamically spawned third ship record not present in the scenario manifest
        extra = deepcopy(ckpt["ships"]["mule_tug"])
        extra["ship_id"] = "dyn_freighter_99"
        ckpt["ships"]["dyn_freighter_99"] = extra

        restored = Simulation.from_checkpoint(ckpt, solo_mode=True, epoch="pu00_p1_r")
        # Legacy scenario restore constructs ships from manifest first and silently ignores unknown IDs
        self.assertEqual(sorted(restored.ships.keys()), ["mule_tug", "vanguard"])
        self.assertNotIn("dyn_freighter_99", restored.ships)

    def test_probe_2_legacy_last_berth_fault_repeats_after_tick_1200_restore(self) -> None:
        sim = Simulation("last_berth_01", seed=0, epoch="pu00_p2", solo_mode=True)
        for _ in range(1200):
            sim.step()
        # Tick 1200 triggers the scheduled +120 K thermal spike in last_berth_01
        self.assertTrue(any(f["triggered"] for f in sim.faults))
        ckpt = json.loads(json.dumps(sim.export_checkpoint(continuous=True)))

        # Original advances one more tick (1201)
        sim.step()
        orig_temp_1201 = sim.primary_ship.systems.drive_temp_k

        # Restored rebuilds manifest faults with triggered=False and fires the thermal spike a second time!
        restored = Simulation.from_checkpoint(ckpt, solo_mode=True, epoch="pu00_p2_r")
        self.assertFalse(any(f["triggered"] for f in restored.faults))
        restored.step()
        restored_temp_1201 = restored.primary_ship.systems.drive_temp_k
        self.assertGreater(restored_temp_1201 - orig_temp_1201, 100.0)

    def test_probe_3_legacy_mule_tug_subsystem_seed_changes_on_restore(self) -> None:
        sim = Simulation("fleet_coop_01", seed=5, epoch="pu00_p3", solo_mode=True)
        orig_seed = sim.ships["mule_tug"].subsystems.rng_seed if hasattr(sim.ships["mule_tug"].subsystems, "rng_seed") else sim.ships["mule_tug"].subsystems.seed
        ckpt = json.loads(json.dumps(sim.export_checkpoint(continuous=True)))
        restored = Simulation.from_checkpoint(ckpt, solo_mode=True, epoch="pu00_p3_r")
        rest_seed = restored.ships["mule_tug"].subsystems.rng_seed if hasattr(restored.ships["mule_tug"].subsystems, "rng_seed") else restored.ships["mule_tug"].subsystems.seed
        self.assertEqual(orig_seed, 36)
        self.assertEqual(rest_seed, 5)
        self.assertNotEqual(orig_seed, rest_seed)

    def test_probe_4_legacy_continuous_goto_restore_vs_direct_disconnect(self) -> None:
        # Path A: claim, neutralize, arm, engage GOTO_TARGET, advance 40 ticks, continuous save/restore (resume_armed=False)
        sim = Simulation("fleet_coop_01", seed=5, epoch="pu00_p4a", solo_mode=True)
        sim.step([_cmd(sim, "p1", 1, "claim", seat="helm")])
        sim.step([_cmd(sim, "p1", 2, "input", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])])
        sim.step([_cmd(sim, "p1", 3, "arm", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])])
        sim.step([_cmd(sim, "p1", 4, "assist", mode="GOTO_TARGET", target_id=None)])
        for _ in range(40):
            sim.step()
        ckpt = json.loads(json.dumps(sim.export_checkpoint(continuous=True)))
        restored = Simulation.from_checkpoint(ckpt, solo_mode=True, epoch="pu00_p4a_r", resume_armed=False)
        self.assertIsNone(restored.primary_ship.pilot.owner)
        self.assertFalse(restored.primary_ship.pilot.armed)
        fuel_before = restored.primary_ship.systems.main_fuel_kg
        pos_before = restored.primary_ship.motion.position
        peak_delivered = 0.0
        for _ in range(25):
            restored.step()
            peak_delivered = max(peak_delivered, restored.primary_ship.delivered)
        self.assertGreater(peak_delivered, 0.1)
        self.assertLess(restored.primary_ship.systems.main_fuel_kg, fuel_before)
        self.assertGreater(norm(sub(restored.primary_ship.motion.position, pos_before)), 1.0)

        # Path B: direct disconnect cuts pilot and aborts unapproved assist to MANUAL
        sim_b = Simulation("fleet_coop_01", seed=5, epoch="pu00_p4b", solo_mode=True)
        sim_b.step([_cmd(sim_b, "p1", 1, "claim", seat="helm")])
        sim_b.step([_cmd(sim_b, "p1", 2, "input", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])])
        sim_b.step([_cmd(sim_b, "p1", 3, "arm", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])])
        sim_b.step([_cmd(sim_b, "p1", 4, "assist", mode="GOTO_TARGET", target_id=None)])
        for _ in range(40):
            sim_b.step()
        sim_b.step(disconnected=["p1"])
        self.assertEqual(sim_b.primary_ship.assist.mode, "MANUAL")
        self.assertEqual(sim_b.primary_ship.delivered, 0.0)

    def test_legacy_unknown_ship_snapshot_fallback_and_hull_endurance_audit(self) -> None:
        sim = Simulation("fleet_coop_01", seed=5, epoch="pu00_fb", solo_mode=True)
        # Legacy Simulation.snapshot_for silently falls back to primary_ship on unknown IDs
        # (PU-04 persistent access control MUST forbid this fallback and return 404/not_visible!)
        fb = sim.snapshot_for("nonexistent_secret_ship_xyz")
        self.assertEqual(fb["ship_id"], sim.primary_ship_id)

        # Audit ideal unloaded main-drive endurance & Tsiolkovsky delta-v across all 6 hulls
        self.assertEqual(len(VALID_HULLS), 6)
        for hid in VALID_HULLS:
            h = load_hull(hid)
            m_dry = float(h["dry_mass_kg"])
            m_main = float(h["main_fuel_cap_kg"])
            m_rcs = float(h["rcs_fuel_cap_kg"])
            f_max = float(h["main_max_n"])
            ve = float(h["main_ve"])
            mdot = f_max / ve
            burn_s = m_main / mdot
            dv_mps = ve * math.log((m_dry + m_rcs + m_main) / (m_dry + m_rcs))
            self.assertGreater(burn_s, 150.0, hid)
            self.assertLess(burn_s, 600.0, hid)
            self.assertGreater(dv_mps, 4000.0, hid)


if __name__ == "__main__":
    unittest.main()
