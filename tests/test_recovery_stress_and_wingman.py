import contextlib
import io
import json
import math
import socket
import tempfile
from pathlib import Path
import unittest

from flight_lab.nl_bridge import validate_translator_actions
from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.shipos import parse_line, parse_phrase
from flight_lab.simulation import Simulation


class RecoveryStressAndWingmanTests(unittest.TestCase):
    def _cmd(self, sim, session, seq, kind, **fields):
        msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": session, "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return session, msg

    def test_field_patch_authority_cap_and_checkpoint_parity(self):
        self.assertEqual(
            parse_line("patch sensors"),
            ("engineering", {"action": "field_patch", "params": {"target": "sensors"}}, "engineering"),
        )
        phr = parse_phrase("field patch radiators")
        self.assertEqual(phr[0]["action"], "field_patch")
        self.assertEqual(phr[0]["params"], {"target": "radiators"})

        sim = Simulation("sector_01", hull_id="lab_courier", epoch="s15fp", solo_mode=False)
        sim.step([self._cmd(sim, "h", 1, "claim", seat="helm")])

        # Non-engineering seat denied cleanly
        acks_deny, _ = sim.step([self._cmd(sim, "h", 2, "engineering", action="field_patch", params={"target": "sensors"})])
        self.assertEqual(acks_deny[0]["reason"], "wrong_seat")

        sim.step([self._cmd(sim, "e", 1, "claim", seat="engineering")])
        acks_nom, _ = sim.step([self._cmd(sim, "e", 2, "engineering", action="field_patch", params={"target": "sensors"})])
        self.assertEqual(acks_nom[0]["reason"], "subsystem_already_nominal:sensors")

        # DESTROYED remains exclusive to dock repair; damaged (OFFLINE/DEGRADED) patches up to 0.75
        sim.subsystems.node("drive_a").apply_damage(1.0)
        self.assertEqual(sim.subsystems.node("drive_a").status, "DESTROYED")
        acks_dest, _ = sim.step([self._cmd(sim, "e", 3, "engineering", action="field_patch", params={"target": "drive_a"})])
        self.assertEqual(acks_dest[0]["reason"], "subsystem_destroyed:drive_a")

        sim.subsystems.node("sensors").apply_damage(0.70)
        sim.sensors.health = 0.30
        sim.systems.sensors_online = False
        self.assertEqual(sim.subsystems.node("sensors").status, "OFFLINE")

        acks_ok, _ = sim.step([self._cmd(sim, "e", 4, "engineering", action="field_patch", params={"target": "sensors"})])
        self.assertEqual(acks_ok[0]["status"], "accepted")
        snap_mid = sim.snapshot()
        self.assertIsInstance(snap_mid["active_patch"], dict)
        self.assertEqual(snap_mid["active_patch"]["target"], "sensors")

        # Midpoint check: still active after 45 ticks
        for _ in range(45):
            sim.step()
        self.assertGreater(sim.snapshot()["active_patch"]["ticks_left"], 0)

        # Finish remaining ticks and confirm 0.75 cap + coupled online restoration
        done_events = []
        for _ in range(46):
            _, ev = sim.step()
            done_events.extend(ev)
        self.assertTrue(any(e["reason"] == "field_patch_complete" for e in done_events))
        self.assertIsNone(sim.snapshot()["active_patch"])
        self.assertEqual(sim.subsystems.node("sensors").status, "NOMINAL")
        self.assertAlmostEqual(sim.subsystems.node("sensors").health, 0.75, places=6)
        self.assertTrue(sim.systems.sensors_online)
        self.assertAlmostEqual(sim.sensors.health, 0.75, places=6)

        # Checkpoint serialization preserves in-progress active_patch cleanly
        sim.subsystems.node("radiators").apply_damage(0.60)
        sim.systems.radiator_health = 0.40
        sim.step([self._cmd(sim, "e", 5, "engineering", action="field_patch", params={"target": "radiators"})])
        sim.step([self._cmd(sim, "h", 3, "input")])  # safe stationary rest for checkpoint export
        ckpt = sim.export_checkpoint()
        restored = Simulation.from_checkpoint(ckpt)
        self.assertIsNotNone(restored.snapshot()["active_patch"])
        for _ in range(95):
            restored.step()
        self.assertIsNone(restored.snapshot()["active_patch"])
        self.assertAlmostEqual(restored.subsystems.node("radiators").health, 0.75, places=6)

    def test_expanse_gloc_envelope_hysteresis_and_checkpoint_parity(self):
        sim = Simulation("sector_01", hull_id="corvette_escort", epoch="s15gloc", solo_mode=False)
        sim.step([
            self._cmd(sim, "h", 1, "claim", seat="helm"),
            self._cmd(sim, "e", 1, "claim", seat="engineering"),
        ])
        sim.step([self._cmd(sim, "h", 2, "input")])
        sim.step([self._cmd(sim, "h", 3, "arm")])
        sim.step([self._cmd(sim, "e", 2, "engineering", action="radiator_mode", params={"mode": "COOL_PURGE"})])

        # Light combat fuel load yields ~2.55 G vs 2.2 G max_safe_g, pushing crew_stress across 0.99 G-LOC latch
        sim.systems.main_fuel_kg = 40.0
        sim.systems.crew_stress = 0.975
        saw_stress_alert = False
        saw_gloc_event = False
        for seq in range(4, 180):
            _, ev = sim.step([self._cmd(sim, "h", seq, "input", throttle=1.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])])
            if any(a["code"] == "g_stress_high" for a in sim.snapshot()["alerts"]):
                saw_stress_alert = True
            if sim.snapshot()["g_loc_active"] or any(e["reason"] == "g_loc" for e in ev):
                saw_gloc_event = True
                break

        snap_gloc = sim.snapshot()
        self.assertTrue(saw_stress_alert)
        self.assertTrue(saw_gloc_event)
        self.assertTrue(snap_gloc["g_loc_active"])
        self.assertLessEqual(snap_gloc["available"], 0.25 + 1e-6)
        self.assertIn("g_loc", snap_gloc["reasons"])

        # Cut throttle and wait for crew_stress recovery below 0.65 hysteresis
        sim.step([self._cmd(sim, "h", 300, "input")])
        for _ in range(420):
            sim.step()
            if not sim.snapshot()["g_loc_active"]:
                break
        snap_rec = sim.snapshot()
        self.assertFalse(snap_rec["g_loc_active"])
        self.assertLessEqual(snap_rec["crew_stress"], 0.65)
        self.assertNotIn("g_loc", snap_rec["reasons"])
        self.assertGreater(snap_rec["available"], 0.9)

        # Stationary checkpoint serialization preserves crew_stress & g_loc_active cleanly
        sim_ckpt = Simulation("sector_01", hull_id="corvette_escort", epoch="s15glckpt", solo_mode=True)
        sim_ckpt.systems.crew_stress = 0.99
        sim_ckpt.systems.g_loc_active = True
        restored = Simulation.from_checkpoint(sim_ckpt.export_checkpoint())
        self.assertTrue(restored.snapshot()["g_loc_active"])
        self.assertAlmostEqual(restored.snapshot()["crew_stress"], 0.99, places=6)

    def test_wingman_orders_guards_execution_and_human_yield(self):
        self.assertEqual(
            parse_line("wingman mule_tug escort vanguard"),
            ("ops", {"action": "fleet_order", "params": {"ship_id": "mule_tug", "order": "ESCORT", "target_id": "vanguard"}}, "ops"),
        )
        # Validate LLM bridge schema whitelist includes Sprint 15 actions
        validated = validate_translator_actions([
            {"kind": "engineering", "action": "field_patch", "params": {"target": "sensors"}},
            {"kind": "ops", "action": "fleet_order", "params": {"ship_id": "mule_tug", "order": "ESCORT"}},
        ])
        self.assertEqual(len(validated), 2)

        # Cross-faction order strictly denied in PvP scenario
        pvp = Simulation("skirmish_pvp_01", epoch="s15pvp", solo_mode=False)
        pvp.step([self._cmd(pvp, "o", 1, "claim", seat="ops")])
        acks_xf, _ = pvp.step([self._cmd(pvp, "o", 2, "ops", action="fleet_order", params={"ship_id": "opfor_corvette", "order": "ESCORT"})])
        self.assertEqual(acks_xf[0]["reason"], "wrong_faction")

        # Co-op allied wingman standing order
        coop = Simulation("fleet_coop_01", epoch="s15coop", solo_mode=False)
        coop.step([
            self._cmd(coop, "h", 1, "claim", seat="helm"),
            self._cmd(coop, "o", 1, "claim", seat="ops"),
        ])
        acks_self, _ = coop.step([self._cmd(coop, "o", 2, "ops", action="fleet_order", params={"ship_id": "vanguard", "order": "ESCORT"})])
        self.assertEqual(acks_self[0]["reason"], "cannot_order_self")

        tug = coop.ships["mule_tug"]
        fuel_before = tug.systems.main_fuel_kg
        rcs_before = tug.systems.rcs_fuel_kg
        acks_ord, _ = coop.step([self._cmd(coop, "o", 3, "ops", action="fleet_order", params={"ship_id": "mule_tug", "order": "ESCORT", "target_id": "vanguard"})])
        self.assertEqual(acks_ord[0]["status"], "accepted")
        self.assertEqual(tug.fleet_order, "ESCORT")

        for _ in range(420):
            coop.step()
        self.assertGreater(math.sqrt(sum(v * v for v in tug.motion.velocity)), 0.5)
        self.assertLess(tug.systems.main_fuel_kg, fuel_before)
        self.assertLess(tug.systems.rcs_fuel_kg, rcs_before)

        # Claiming helm on mule_tug automatically yields wingman autopilot back to MANUAL
        coop.step([self._cmd(coop, "w", 1, "select_ship", ship_id="mule_tug")])
        _, ev_claim = coop.step([self._cmd(coop, "w", 2, "claim", seat="helm")])
        self.assertEqual(tug.fleet_order, "MANUAL")
        self.assertTrue(any(e["reason"] == "fleet_order_yielded" for e in ev_claim))

        acks_busy, _ = coop.step([self._cmd(coop, "o", 4, "ops", action="fleet_order", params={"ship_id": "mule_tug", "order": "ESCORT"})])
        self.assertEqual(acks_busy[0]["reason"], "wingman_helm_claimed")

        # Server trace + deterministic replay parity for Sprint 15 ShipOS commands
        trace = io.StringIO()
        sim_srv = Simulation("fleet_coop_01", epoch="s15rep", solo_mode=True)
        with contextlib.ExitStack() as stack:
            server = stack.enter_context(FlightServer(sim_srv, trace=trace))
            cli = stack.enter_context(socket.create_connection(server.address, timeout=2))
            server._poll(0.1)
            sid = next(iter(server.peers))
            seq = 0
            # Trip sensors via authentic wire engineering command so sensors transition OFFLINE cleanly
            seq += 1
            cli.sendall((json.dumps({"v": 2, "type": "engineering", "epoch": sim_srv.epoch, "session": sid, "seq": seq, "seen_tick": sim_srv.tick, "action": "breaker", "params": {"target": "sensors", "action": "trip"}}) + "\n").encode())
            server._poll(0.05)
            server._advance(seq / 60.0, 0.0)
            for line in ["patch sensors", "wingman mule_tug escort vanguard", "wingman mule_tug manual"]:
                seq += 1
                msg = {"v": 2, "type": "shipos", "epoch": sim_srv.epoch, "session": sid, "seq": seq, "seen_tick": sim_srv.tick, "line": line}
                cli.sendall((json.dumps(msg) + "\n").encode())
                server._poll(0.05)
                server._advance(seq / 60.0, 0.0)
            for idx in range(seq + 1, seq + 10):
                server._advance(idx / 60.0, 0.0)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "s15_trace.jsonl"
            p.write_text(trace.getvalue(), encoding="utf-8")
            summary = replay(p, return_summary=True)
            self.assertGreater(summary["ticks"], 5)


if __name__ == "__main__":
    unittest.main()
