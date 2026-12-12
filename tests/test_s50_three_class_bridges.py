"""Sprint 50 (ADR-054) tests: Three-Class Bridge Architecture, Battle-Short Shutters,
Panoramic Synthetic Camera Wall & Authoritative `optics_cam` Degradation / Fallback.
"""
from __future__ import annotations

import unittest

from flight_lab.simulation import Simulation
from flight_lab.systems import HULL_BRIDGE_CLASS, bridge_class_for_hull
from flight_lab.wire import V3_STATIC_SHIP_KEYS, send_frame


def _cmd(sim: Simulation, session: str, seq: int, kind: str, **fields) -> tuple[str, dict]:
    msg = {
        "v": 2,
        "type": kind,
        "epoch": sim.epoch,
        "session": session,
        "seq": seq,
        "seen_tick": sim.tick,
    }
    if kind in ("input", "arm"):
        msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
    msg.update(fields)
    return session, msg


class Sprint50ThreeClassBridgesTests(unittest.TestCase):
    def test_all_six_hulls_map_to_canonical_bridge_classes_and_v3_static_keys(self) -> None:
        self.assertIn("bridge_class", V3_STATIC_SHIP_KEYS)
        expected = {
            "kestrel_recon": "SMALL_CANOPY",
            "corvette_escort": "MEDIUM_DECK",
            "morrigan_patrol": "MEDIUM_DECK",
            "lab_courier": "MEDIUM_DECK",
            "bastion_gunship": "LARGE_CIC",
            "heavy_tug": "LARGE_CIC",
        }
        for hull_id, bcls in expected.items():
            self.assertEqual(HULL_BRIDGE_CLASS[hull_id], bcls)
            self.assertEqual(bridge_class_for_hull(hull_id), bcls)
            sim = Simulation("expanse_transit_01", hull_id=hull_id, epoch=f"s50_{hull_id}")
            snap = sim.snapshot()
            self.assertEqual(snap["bridge_class"], bcls)
            self.assertEqual(snap["optics_status"], "NOMINAL")
            self.assertEqual(snap["cam_wall_mode"], "FWD_OPTICAL")
            self.assertFalse(snap["bridge_shutter_closed"])
            self.assertIn("optics_cam", snap["subsystems"])
            self.assertEqual(snap["subsystems"]["optics_cam"]["status"], "NOMINAL")
            self.assertLessEqual(len(send_frame(snap)), 15000)

    def test_class_specific_shutter_and_cam_wall_rules_via_wire_and_shipos(self) -> None:
        # 1. SMALL_CANOPY (kestrel_recon): rejects shutters and synthetic camera wall
        small = Simulation("expanse_transit_01", hull_id="kestrel_recon", epoch="s50_small")
        small.step([_cmd(small, "h1", 1, "claim", seat="helm")])
        acks, _ = small.step([_cmd(small, "h1", 2, "shipos", line="shutter close")])
        self.assertEqual(acks[0]["status"], "denied")
        self.assertEqual(acks[0]["reason"], "no_bridge_shutters")
        acks, _ = small.step([_cmd(small, "h1", 3, "shipos", line="camwall aft")])
        self.assertEqual(acks[0]["status"], "denied")
        self.assertEqual(acks[0]["reason"], "no_synthetic_wall")

        # 2. MEDIUM_DECK (corvette_escort): accepts Battle-Short Armor Shutters + OLED wall modes
        med = Simulation("expanse_transit_01", hull_id="corvette_escort", epoch="s50_med")
        med.step([_cmd(med, "h1", 1, "claim", seat="helm")])
        acks, _ = med.step([_cmd(med, "h1", 2, "shipos", line="shutter close")])
        self.assertEqual(acks[0]["status"], "accepted")
        self.assertTrue(med.snapshot()["bridge_shutter_closed"])
        acks, _ = med.step([_cmd(med, "h1", 3, "shipos", line="camwall dock")])
        self.assertEqual(acks[0]["status"], "accepted")
        self.assertEqual(med.snapshot()["cam_wall_mode"], "DOCK_CAM")
        acks, _ = med.step([_cmd(med, "h1", 4, "engineering", action="bridge_shutter", params={"closed": False})])
        self.assertEqual(acks[0]["status"], "accepted")
        self.assertFalse(med.snapshot()["bridge_shutter_closed"])

        # 3. LARGE_CIC (bastion_gunship): 100% windowless (rejects shutter) + supports all 4 camera wall modes
        large = Simulation("expanse_transit_01", hull_id="bastion_gunship", epoch="s50_large")
        large.step([_cmd(large, "h1", 1, "claim", seat="helm")])
        acks, _ = large.step([_cmd(large, "h1", 2, "shipos", line="shutter close")])
        self.assertEqual(acks[0]["status"], "denied")
        self.assertEqual(acks[0]["reason"], "bridge_already_windowless")
        for idx, (cmd_arg, expected_mode) in enumerate(
            [("aft", "AFT_RETRO"), ("dock", "DOCK_CAM"), ("synth", "SYNTHETIC_WIRE"), ("fwd", "FWD_OPTICAL")],
            start=3,
        ):
            acks, _ = large.step([_cmd(large, "h1", idx, "shipos", line=f"camwall {cmd_arg}")])
            self.assertEqual(acks[0]["status"], "accepted")
            self.assertEqual(large.snapshot()["cam_wall_mode"], expected_mode)

    def test_optics_cam_degradation_synthetic_fallback_field_patch_and_breaker(self) -> None:
        sim = Simulation("expanse_transit_01", hull_id="bastion_gunship", epoch="s50_opt", solo_mode=False)
        sim.step([
            _cmd(sim, "h1", 1, "claim", seat="helm"),
            _cmd(sim, "e1", 1, "claim", seat="engineering"),
        ])
        sim.step([_cmd(sim, "h1", 2, "shipos", line="camwall aft")])
        self.assertEqual(sim.snapshot()["cam_wall_mode"], "AFT_RETRO")

        # Breaker trip immediately drops optical array offline -> forces SYNTHETIC_WIRE without mission-kill
        acks, _ = sim.step([_cmd(sim, "e1", 2, "shipos", line="breaker optics trip")])
        self.assertEqual(acks[0]["status"], "accepted")
        snap_off = sim.snapshot()
        self.assertEqual(snap_off["optics_status"], "OFFLINE")
        self.assertEqual(snap_off["subsystems"]["optics_cam"]["status"], "OFFLINE")
        self.assertEqual(snap_off["cam_wall_mode"], "SYNTHETIC_WIRE")
        self.assertFalse(sim.subsystems.mission_kill())

        # Breaker reset restores AFT_RETRO cleanly
        acks, _ = sim.step([_cmd(sim, "e1", 3, "shipos", line="breaker optics reset")])
        self.assertEqual(acks[0]["status"], "accepted")
        self.assertEqual(sim.snapshot()["optics_status"], "NOMINAL")
        self.assertEqual(sim.snapshot()["cam_wall_mode"], "AFT_RETRO")

        # Targeted combat hit degrades optics_cam -> DEGRADED -> OFFLINE (automatic SYNTHETIC_WIRE)
        sim.primary_ship.apply_incoming_hit(sim.tick, 0.40, targeted=True, preferred_subsystem="optics_cam")
        sim.step()
        snap_deg = sim.snapshot()
        self.assertEqual(snap_deg["optics_status"], "DEGRADED")
        self.assertEqual(snap_deg["cam_wall_mode"], "AFT_RETRO")

        sim.primary_ship.apply_incoming_hit(sim.tick, 0.35, targeted=True, preferred_subsystem="optics_cam")
        sim.step()
        snap_down = sim.snapshot()
        self.assertEqual(snap_down["optics_status"], "OFFLINE")
        self.assertEqual(snap_down["cam_wall_mode"], "SYNTHETIC_WIRE")
        self.assertFalse(sim.subsystems.mission_kill())

        # Engineering field_patch repairs optics_cam back to NOMINAL & restores AFT_RETRO
        acks, _ = sim.step([_cmd(sim, "e1", 4, "shipos", line="patch optics_cam")])
        self.assertEqual(acks[0]["status"], "accepted")
        for _ in range(95):
            sim.step()
        snap_fixed = sim.snapshot()
        self.assertEqual(snap_fixed["optics_status"], "NOMINAL")
        self.assertGreaterEqual(snap_fixed["subsystems"]["optics_cam"]["health"], 0.75)
        self.assertEqual(snap_fixed["cam_wall_mode"], "AFT_RETRO")

    def test_windowless_large_cic_flies_flip_burn_and_docks_blind_with_optics_offline(self) -> None:
        # Proves UAT-BRG-05 in authoritative simulation: LARGE_CIC remains 100% flyable & dockable on SYNTHETIC_WIRE
        sim = Simulation("sector_sandbox_v2", hull_id="bastion_gunship", epoch="s50_blind")
        sim.step([_cmd(sim, "h1", 1, "claim", seat="helm"), _cmd(sim, "h1", 2, "claim", seat="engineering")])
        sim.step([_cmd(sim, "h1", 3, "shipos", line="breaker optics trip")])
        self.assertEqual(sim.snapshot()["optics_status"], "OFFLINE")
        self.assertEqual(sim.snapshot()["cam_wall_mode"], "SYNTHETIC_WIRE")

        # Arm & burn forward to build velocity, then execute 180-deg FLIP_RETROGRADE while blind
        sim.step([_cmd(sim, "h1", 4, "input")])
        sim.step([_cmd(sim, "h1", 5, "arm")])
        seq = 6
        for _ in range(60):
            sim.step([_cmd(sim, "h1", seq, "input", throttle=1.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])])
            seq += 1
        sim.step([_cmd(sim, "h1", seq, "assist", mode="FLIP_RETROGRADE", target_id=None)])
        seq += 1
        saw_aft = False
        for _ in range(420):
            sim.step()
            ng = sim.snapshot()["nav_guidance"]
            if ng.get("flying_aft") and ng.get("retro_locked"):
                saw_aft = True
                break
        self.assertTrue(saw_aft, "Windowless LARGE_CIC must complete 180-deg flip under OPTICS OFFLINE")
        self.assertEqual(sim.snapshot()["cam_wall_mode"], "SYNTHETIC_WIRE")

        # Position cleanly inside berth_alpha corridor & hard-latch dock while OPTICS remain OFFLINE
        berth = sim.docking.berth
        self.assertIsNotNone(berth)
        sim.primary_ship.motion.position = (
            berth.position_m[0] + berth.forward_world[0] * 1.5,
            berth.position_m[1] + berth.forward_world[1] * 1.5,
            berth.position_m[2] + berth.forward_world[2] * 1.5,
        )
        sim.primary_ship.motion.velocity = berth.velocity_mps
        # Align nose opposite berth forward_world (-1, 0, 0) -> nose (+1, 0, 0) => identity quaternion
        sim.primary_ship.motion.q = (1.0, 0.0, 0.0, 0.0)
        sim.primary_ship.motion.omega_body = (0.0, 0.0, 0.0)
        sim.step()
        acks, _ = sim.step([_cmd(sim, "h1", seq, "dock_latch")])
        self.assertEqual(acks[0]["status"], "accepted")
        self.assertEqual(sim.snapshot()["dock_state"], "HARD_LATCH")
        self.assertEqual(sim.snapshot()["optics_status"], "OFFLINE")

    def test_checkpoint_and_replay_parity_for_shutters_camwall_and_optics(self) -> None:
        sim = Simulation("expanse_transit_01", hull_id="corvette_escort", epoch="s50_chk")
        history = []

        def run(cmds):
            history.append((sim.tick + 1, cmds))
            return sim.step(cmds)

        run([_cmd(sim, "h1", 1, "claim", seat="helm"), _cmd(sim, "h1", 2, "claim", seat="engineering")])
        run([_cmd(sim, "h1", 3, "shipos", line="shutter close")])
        run([_cmd(sim, "h1", 4, "shipos", line="camwall aft")])
        run([_cmd(sim, "h1", 5, "shipos", line="breaker optics trip")])
        for _ in range(10):
            run([])

        snap_before = sim.snapshot()
        self.assertTrue(snap_before["bridge_shutter_closed"])
        self.assertEqual(snap_before["optics_status"], "OFFLINE")
        self.assertEqual(snap_before["cam_wall_mode"], "SYNTHETIC_WIRE")

        # Continuous checkpoint export & restore parity
        blob = sim.export_checkpoint(continuous=True)
        restored = Simulation.from_checkpoint(blob, resume_armed=True)
        snap_restored = restored.snapshot()
        self.assertEqual(snap_restored["bridge_class"], snap_before["bridge_class"])
        self.assertEqual(snap_restored["bridge_shutter_closed"], True)
        self.assertEqual(snap_restored["optics_status"], "OFFLINE")
        self.assertEqual(snap_restored["cam_wall_mode"], "SYNTHETIC_WIRE")

        # Deterministic replay parity
        replayed_sim = Simulation("expanse_transit_01", hull_id="corvette_escort", epoch="s50_chk")
        for _, cmds in history:
            replayed_sim.step(cmds)
        snap_rep = replayed_sim.snapshot()
        self.assertEqual(snap_rep["bridge_shutter_closed"], snap_before["bridge_shutter_closed"])
        self.assertEqual(snap_rep["optics_status"], snap_before["optics_status"])
        self.assertEqual(snap_rep["cam_wall_mode"], snap_before["cam_wall_mode"])
        self.assertEqual(snap_rep["subsystems"]["optics_cam"], snap_before["subsystems"]["optics_cam"])


if __name__ == "__main__":
    unittest.main()
