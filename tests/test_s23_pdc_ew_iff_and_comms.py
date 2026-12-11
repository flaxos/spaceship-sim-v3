from pathlib import Path
import tempfile
import threading
import unittest

from flight_lab.gravity import GravitySource
from flight_lab.nl_bridge import HttpJsonTranslator, summarize_bridge_context, validate_translator_actions
from flight_lab.replay import replay
from flight_lab.sensors import VALID_IFF_MODES
from flight_lab.server import FlightServer
from flight_lab.shipos import format_status, parse_line, parse_phrase
from flight_lab.shipos_cli import ShipOSClient
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V3
from tools.agy_crew_agent import validate_crew_command


def _cmd(sim, seq, kind, sess="s", **fields):
    msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": sess, "seq": seq, "seen_tick": sim.tick}
    if kind in ("input", "arm"):
        msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
    msg.update(fields)
    return sess, msg


class Sprint23PdcEwIffAndCommsTests(unittest.TestCase):
    def test_pdc_ventral_blind_arc_roll_exposure_and_slew_intercept(self):
        # Single dorsal PDC on lab_courier has a ventral (-Z) blind cone until ship rolls 180 deg.
        sim = Simulation("tutorial_01", hull_id="lab_courier", seed=11, solo_mode=True)
        sim.step([_cmd(sim, 1, "claim", seat="helm"), _cmd(sim, 2, "claim", seat="ops")])
        sim.step([_cmd(sim, 3, "ops", action="set_policy", params={"policy": "DEFEND_POINT"})])

        salvo = {
            "id": "salvo_ventral",
            "position_m": [0.0, 0.0, -450.0],
            "velocity_mps": [0.0, 0.0, 0.0],
            "active": True,
        }
        sim.salvos.append(salvo)
        for _ in range(25):
            sim.step()
        snap_blind = sim.snapshot()
        self.assertTrue(snap_blind["pdc_blind_arc"])
        self.assertIn("pdc_blind_arc", snap_blind["reasons"])
        self.assertEqual(snap_blind["policy_intercepts"], 0)
        self.assertTrue(sim.salvos[0]["active"])

        # Roll 180 deg around bow +X so dorsal PDC faces -Z: turret slews (~240 deg/s) and intercepts!
        sim.motion.q = (0.0, 1.0, 0.0, 0.0)
        intercepted = False
        for _ in range(45):
            _, evs = sim.step()
            if any(e.get("reason") == "pd_intercept" and e.get("mount_id") == "dorsal" for e in evs):
                intercepted = True
                break
        self.assertTrue(intercepted)
        self.assertEqual(sim.snapshot()["policy_intercepts"], 1)
        self.assertFalse(any(s["active"] for s in sim.salvos))
        sim.step()
        self.assertEqual(sim.salvos, [])

        # Two-dome corvette_escort covers both hemispheres until DEGRADED takes ventral dome offline.
        esc = Simulation("tutorial_01", hull_id="corvette_escort", seed=12, solo_mode=True)
        self.assertEqual(len(esc.primary_ship.pdc.turrets), 2)
        esc.primary_ship.subsystems.node("pd_turret").status = "DEGRADED"
        self.assertEqual(len(esc.primary_ship.pdc.operational_turrets(esc.subsystems)), 1)

    def test_pdc_strafe_close_range_shreds_hostile_radiators(self):
        sim = Simulation("encounter_01", seed=22, solo_mode=True)
        sim.step([_cmd(sim, 1, "claim", seat="helm"), _cmd(sim, 2, "claim", seat="ops")])
        corsair = sim._find_contact("corsair_01")
        corsair["position_m"] = [900.0, 0.0, 0.0]
        corsair["velocity_mps"] = [0.0, 0.0, 0.0]
        sim.step([_cmd(sim, 3, "ops", action="sensor_mode", params={"mode": "ACTIVE"})])

        # Under HOLD mode at close range, PDC stays silent and leaves target undamaged.
        sim.step([_cmd(sim, 4, "ops", action="set_pdc_mode", params={"mode": "HOLD"})])
        for _ in range(30):
            sim.step()
        self.assertAlmostEqual(corsair["subsystems"].node("radiators").health, 1.0, places=4)

        # Switching to STRAFE launches ballistic pdc_round bursts that damage hostile radiators.
        sim.step([_cmd(sim, 5, "ops", action="set_pdc_mode", params={"mode": "STRAFE"})])
        saw_strafe = False
        for _ in range(90):
            _, evs = sim.step()
            if any(e.get("reason") == "pdc_strafe" for e in evs):
                saw_strafe = True
            if corsair["subsystems"].node("radiators").health < 0.90:
                break
        self.assertTrue(saw_strafe)
        self.assertLess(corsair["subsystems"].node("radiators").health, 1.0)

    def test_em_jammer_bus_cost_emission_spike_and_track_bloat(self):
        sim = Simulation("skirmish_pvp_01", seed=33, solo_mode=False)
        sim.ships["opfor_corvette"].motion.position = [3000.0, 0.0, 0.0]
        sim.step([
            _cmd(sim, 1, "claim", sess="a_o", seat="ops"),
            _cmd(sim, 1, "select_ship", sess="b_o", ship_id="opfor_corvette"),
        ])
        sim.step([
            _cmd(sim, 2, "ops", sess="a_o", action="sensor_mode", params={"mode": "ACTIVE"}),
            _cmd(sim, 2, "claim", sess="b_o", seat="ops"),
        ])

        base_opfor = sim.snapshot_for("opfor_corvette")
        base_track = sim.snapshot_for("rocinante")["tracks"]["opfor_corvette"]
        self.assertEqual(base_track["lock_quality"], "LOCKED")
        self.assertFalse(base_track["jammed"])

        acks, _ = sim.step([_cmd(sim, 3, "ops", sess="b_o", action="set_jammer", params={"enabled": True})])
        self.assertEqual(acks[0]["status"], "accepted")
        sim.step()
        jam_opfor = sim.snapshot_for("opfor_corvette")
        jam_track = sim.snapshot_for("rocinante")["tracks"]["opfor_corvette"]
        self.assertTrue(jam_opfor["jammer_active"])
        self.assertLess(jam_opfor["bus_drive_mw"], base_opfor["bus_drive_mw"])
        self.assertGreaterEqual(jam_opfor["ir_signature_kw"], base_opfor["ir_signature_kw"] + 17.5)
        self.assertEqual(jam_track["lock_quality"], "COARSE")
        self.assertTrue(jam_track["jammed"])
        self.assertGreaterEqual(jam_track["uncertainty_m"], 200.0)

    def test_iff_transponder_deception_and_lidar_ping_or_torch_unmask(self):
        # Merchant transponder holds patrol fire >1200 m at low emissions until ping or close ID.
        enc = Simulation("encounter_01", seed=44, solo_mode=True)
        enc.step([_cmd(enc, 1, "claim", seat="helm"), _cmd(enc, 2, "claim", seat="ops")])
        corsair = enc._find_contact("corsair_01")
        corsair["position_m"] = [2000.0, 0.0, 0.0]
        enc.step([_cmd(enc, 3, "ops", action="set_iff", params={"mode": "MERCHANT", "code": "CERES_TRADER"})])
        for _ in range(110):
            enc.step()
        self.assertEqual(enc.salvos, [])

        # Multi-ship PvP verifies spoofed MERCHANT contact flips to SPOOFED_HOSTILE on LIDAR ping.
        pvp = Simulation("skirmish_pvp_01", seed=45, solo_mode=False)
        pvp.ships["opfor_corvette"].motion.position = [3200.0, 0.0, 0.0]
        pvp.step([
            _cmd(pvp, 1, "claim", sess="a_o", seat="ops"),
            _cmd(pvp, 1, "select_ship", sess="b_o", ship_id="opfor_corvette"),
        ])
        pvp.step([_cmd(pvp, 2, "claim", sess="b_o", seat="ops")])
        pvp.step([_cmd(pvp, 3, "ops", sess="b_o", action="set_iff", params={"mode": "MERCHANT", "code": "HAULER_7"})])
        pvp.step()

        tr_spoof = pvp.snapshot_for("rocinante")["tracks"]["opfor_corvette"]
        self.assertFalse(tr_spoof["hostile"])
        self.assertFalse(tr_spoof["iff_unmasked"])
        self.assertEqual(tr_spoof["classification"], "MERCHANT")
        self.assertEqual(tr_spoof["iff_code"], "HAULER_7")

        pvp.step([_cmd(pvp, 2, "ops", sess="a_o", action="sensor_ping", params={})])
        pvp.step()
        tr_unmasked = pvp.snapshot_for("rocinante")["tracks"]["opfor_corvette"]
        self.assertTrue(tr_unmasked["hostile"])
        self.assertTrue(tr_unmasked["iff_unmasked"])
        self.assertEqual(tr_unmasked["classification"], "SPOOFED_HOSTILE")

    def test_comms_light_delay_planetoid_occlusion_checkpoint_and_v3_replay(self):
        # Delayed fleet_order queues with distance lag, holds under planetoid occlusion past ETA, then delivers cleanly.
        sim = Simulation("fleet_coop_01", seed=55, solo_mode=False, comms_delay=True, comms_scale_mps=600.0)
        sim.ships["vanguard"].motion.position = (0.0, 0.0, 0.0)
        sim.ships["mule_tug"].motion.position = (1800.0, 0.0, 0.0)
        sim._refresh_all_tracks()
        sim.step([_cmd(sim, 1, "claim", sess="ops_v", seat="ops")])
        acks, _ = sim.step([_cmd(sim, 2, "ops", sess="ops_v", action="fleet_order", params={"ship_id": "mule_tug", "order": "ESCORT"})])
        self.assertEqual(acks[0]["status"], "accepted")
        self.assertEqual(sim.ships["mule_tug"].fleet_order, "MANUAL")

        # Obstruct LOS with a planetoid body: packet stays held even past its distance deliver_tick.
        sim.gravity_sources = [GravitySource("relay_rock", position_m=(900.0, 0.0, 0.0), mu=1e8, radius_m=220.0, soi_radius_m=2000.0)]
        for _ in range(200):
            sim.step()
        snap_q = sim.snapshot_for("vanguard")
        self.assertEqual(len(snap_q["pending_comms"]), 1)
        self.assertTrue(snap_q["pending_comms"][0]["occluded"])
        self.assertEqual(snap_q["pending_comms"][0]["eta_ticks"], 0)
        self.assertEqual(sim.ships["mule_tug"].fleet_order, "MANUAL")

        # Continuous checkpoint preserves pending comms queue, PDC, jammer, and IFF state.
        sim.step([_cmd(sim, 3, "ops", sess="ops_v", action="set_pdc_mode", params={"mode": "BOTH"})])
        sim.step([_cmd(sim, 4, "ops", sess="ops_v", action="set_jammer", params={"enabled": True})])
        sim.step([_cmd(sim, 5, "ops", sess="ops_v", action="set_iff", params={"mode": "DARK"})])
        ckpt = sim.export_checkpoint(continuous=True)
        restored = Simulation.from_checkpoint(ckpt, solo_mode=False, resume_armed=True)
        r_snap = restored.snapshot_for("vanguard")
        self.assertTrue(r_snap["comms_delay"])
        self.assertEqual(len(r_snap["pending_comms"]), 1)
        self.assertEqual(r_snap["pdc_mode"], "BOTH")
        self.assertTrue(r_snap["jammer_enabled"])
        self.assertEqual(r_snap["iff_mode"], "DARK")

        # Clearing planetoid LOS delivers delayed C2 order immediately.
        restored.gravity_sources = []
        delivered = False
        for _ in range(10):
            _, evs = restored.step()
            if any(e.get("reason") == "comms_delivered" for e in evs):
                delivered = True
                break
        self.assertTrue(delivered)
        self.assertEqual(restored.ships["mule_tug"].fleet_order, "ESCORT")
        self.assertEqual(restored.snapshot_for("vanguard")["pending_comms"], [])

        # ShipOS, nl_bridge, agy_crew_agent validation parity
        self.assertEqual(parse_line("pdc both")[1]["action"], "set_pdc_mode")
        self.assertEqual(parse_line("jammer on")[1]["params"], {"enabled": True})
        self.assertEqual(parse_line("iff merchant MRCH_9")[1]["params"], {"mode": "MERCHANT", "code": "MRCH_9"})
        acts = parse_phrase("pdc both then jammer on and spoof merchant")
        self.assertEqual([a["action"] for a in acts], ["set_pdc_mode", "set_jammer", "set_iff"])
        self.assertIn("set_pdc_mode", HttpJsonTranslator.SYSTEM_PROMPT)
        validate_translator_actions([
            {"kind": "ops", "action": "set_pdc_mode", "params": {"mode": "BOTH"}},
            {"kind": "ops", "action": "set_jammer", "params": {"enabled": True}},
            {"kind": "ops", "action": "set_iff", "params": {"mode": "MERCHANT"}},
        ])
        self.assertIn("pdc_mode", summarize_bridge_context(restored.snapshot_for("vanguard")))
        self.assertIn("IFF", format_status(restored.snapshot_for("vanguard")))
        validate_crew_command("ops", "pdc strafe")
        validate_crew_command("ops", "jammer on")
        validate_crew_command("ops", "iff merchant")
        self.assertTrue({"DARK", "MERCHANT", "COALITION", "CUSTOM"} <= VALID_IFF_MODES)

        # Live Wire v=3 FlightServer(comms_delay=True) + ShipOSClient + replay() determinism
        with tempfile.TemporaryDirectory() as tmp:
            trace_path = Path(tmp) / "s23_ew_comms.jsonl"
            srv_sim = Simulation("sector_01", seed=66, epoch="wire23", solo_mode=True, comms_delay=True)
            with trace_path.open("w", encoding="utf-8") as tf, FlightServer(srv_sim, port=0, trace=tf, wire_version=VERSION_V3) as srv:
                th = threading.Thread(target=srv.run, kwargs={"max_ticks": 120}, daemon=True)
                th.start()
                cli = ShipOSClient("127.0.0.1", srv.address[1])
                try:
                    c1, _ = cli.run_line("claim ops")
                    self.assertEqual(c1["status"], "accepted")
                    for line in ("pdc both", "jammer on", "iff merchant CARGO_4", "say copy relay"):
                        ack, _ = cli.run_line(line)
                        self.assertEqual(ack["status"], "accepted", f"Command {line!r} failed: {ack}")
                    self.assertEqual(cli.latest["pdc_mode"], "BOTH")
                    self.assertTrue(cli.latest["jammer_active"])
                    self.assertEqual(cli.latest["iff_mode"], "MERCHANT")
                    self.assertEqual(cli.latest["iff_code"], "CARGO_4")
                    self.assertTrue(cli.latest["comms_delay"])
                finally:
                    cli.close()
                    th.join(timeout=5.0)
            self.assertEqual(replay(trace_path), 120)
