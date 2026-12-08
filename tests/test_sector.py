import tempfile
from pathlib import Path
import unittest

from flight_lab.simulation import Simulation


class SectorTests(unittest.TestCase):
    def _cmd(self, sim, session, seq, kind, **fields):
        msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": session, "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return session, msg

    def test_cruise_skip_auto_drop_berth_services_contract_and_checkpoint(self):
        sim = Simulation("sector_01", hull_id="lab_courier", epoch="sec1", solo_mode=False)
        sim.step([
            self._cmd(sim, "h", 1, "claim", seat="helm"),
            self._cmd(sim, "e", 1, "claim", seat="engineering"),
        ])
        sim.step([self._cmd(sim, "h", 2, "input")])
        sim.step([self._cmd(sim, "h", 3, "arm")])

        # Safe cruise skip 4x activates while idle & SAS ON
        acks, ev = sim.step([self._cmd(sim, "h", 4, "cruise_skip", rate=4)])
        self.assertEqual(acks[0]["status"], "accepted")
        self.assertEqual(sim.snapshot()["cruise_rate"], 4)

        # Manual input immediately drops cruise_rate back to 1x
        _, ev_drop = sim.step([self._cmd(sim, "h", 5, "input", throttle=0.5, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])])
        self.assertEqual(sim.snapshot()["cruise_rate"], 1)
        self.assertTrue(any(e["reason"] == "cruise_changed" for e in ev_drop))

        # Switch target berth to ceres_relay & accept contested_delivery contract
        acks_b, _ = sim.step([self._cmd(sim, "h", 6, "select_berth", berth_id="ceres_relay")])
        self.assertEqual(acks_b[0]["status"], "accepted")
        self.assertEqual(sim.snapshot()["berth_id"], "ceres_relay")
        acks_c, _ = sim.step([self._cmd(sim, "h", 7, "contract", contract_id="contested_delivery")])
        self.assertEqual(acks_c[0]["status"], "accepted")

        # Mid-flight checkpoint export rejected cleanly; dock services denied while undocked
        with self.assertRaisesRegex(ValueError, "checkpoint_requires_dock_or_safe_rest"):
            sim.export_checkpoint()
        acks_s, _ = sim.step([self._cmd(sim, "e", 2, "service", action="refuel", params={})])
        self.assertEqual(acks_s[0]["reason"], "not_docked")

        # Enter ceres_relay corridor, HARD_LATCH -> contract completes cleanly!
        sim.systems.main_fuel_kg = 50.0
        sim.systems.drive_temp_k = 700.0
        sim.subsystems.node("sensors").apply_damage(0.5)
        sim.motion.position = (41997.5, 0.0, 0.0)
        sim.motion.velocity = (0.05, 0.0, 0.0)
        sim.motion.q = (1.0, 0.0, 0.0, 0.0)
        sim.motion.omega_body = (0.0, 0.0, 0.0)
        sim.step([self._cmd(sim, "h", 8, "input")])
        acks_l, ev_l = sim.step([self._cmd(sim, "h", 9, "dock_latch")])
        self.assertEqual(acks_l[0]["status"], "accepted")
        snap_d = sim.snapshot()
        self.assertEqual(snap_d["dock_state"], "HARD_LATCH")
        self.assertIn("contested_delivery", snap_d["completed_contracts"])

        # Docked timed refuel & repair services advance deterministically
        self.assertEqual(sim.step([self._cmd(sim, "e", 3, "service", action="refuel", params={})])[0][0]["status"], "accepted")
        for _ in range(125):
            sim.step()
        self.assertGreater(sim.snapshot()["main_fuel_kg"], 160.0)
        self.assertEqual(sim.step([self._cmd(sim, "e", 4, "service", action="repair", params={})])[0][0]["status"], "accepted")
        for _ in range(155):
            sim.step()
        self.assertEqual(sim.subsystems.node("sensors").status, "NOMINAL")

        # Export & reload sector checkpoint while docked cleanly preserves state
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "sector_save.json"
            sim.sector_save_path = str(p)
            acks_sv, _ = sim.step([self._cmd(sim, "h", 10, "sector_save")])
            self.assertEqual(acks_sv[0]["status"], "accepted")
            reloaded = Simulation.from_checkpoint(p, solo_mode=False)
            r_snap = reloaded.snapshot()
            self.assertEqual(r_snap["hull_id"], "lab_courier")
            self.assertEqual(r_snap["berth_id"], "ceres_relay")
            self.assertEqual(r_snap["dock_state"], "HARD_LATCH")
            self.assertIn("contested_delivery", r_snap["completed_contracts"])
            self.assertAlmostEqual(r_snap["main_fuel_kg"], sim.snapshot()["main_fuel_kg"])
