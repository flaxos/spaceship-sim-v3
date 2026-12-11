from pathlib import Path
import socket
import tempfile
import threading
import unittest

from flight_lab.compartments import COMPARTMENT_IDS, VACUUM_THRESHOLD_KPA
from flight_lab.docking import Berth
from flight_lab.nl_bridge import HttpJsonTranslator, summarize_bridge_context, validate_translator_actions
from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.shipos import format_status, parse_line, parse_phrase
from flight_lab.shipos_cli import ShipOSClient
from flight_lab.simulation import DT, Simulation
from flight_lab.wire import VERSION_V3, LineBuffer, apply_v3_frame
from tools.agy_crew_agent import validate_crew_command


def _cmd(sim, seq, kind, sess="s", **fields):
    msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": sess, "seq": seq, "seen_tick": sim.tick}
    if kind in ("input", "arm"):
        msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
    msg.update(fields)
    return sess, msg


def _step(sim, ticks):
    for _ in range(ticks):
        sim.step()


class Sprint22CompartmentsVacAndJuiceTests(unittest.TestCase):
    def test_pressurized_spall_and_fire_vs_combat_vacuum(self):
        sim_press = Simulation("tutorial_01", seed=17, ceiling=1.0, solo_mode=True)
        sim_vac = Simulation("tutorial_01", seed=17, ceiling=1.0, solo_mode=True)
        sim_press.step([_cmd(sim_press, 1, "claim", sess="press", seat="helm"), _cmd(sim_press, 2, "claim", sess="press", seat="engineering")])
        sim_vac.step([_cmd(sim_vac, 1, "claim", sess="vac", seat="helm"), _cmd(sim_vac, 2, "claim", sess="vac", seat="engineering")])

        # Vent ship-wide to combat vacuum before taking penetration hit.
        acks, _ = sim_vac.step([_cmd(sim_vac, 3, "shipos", sess="vac", line="vent all")])
        self.assertEqual(acks[0]["status"], "accepted")
        _step(sim_vac, 180)
        self.assertTrue(sim_vac.compartments.get("bridge").is_vacuum())
        self.assertLess(sim_vac.compartments.get("bridge").pressure_kpa, 5.0)

        sim_press.primary_ship.apply_incoming_hit(sim_press.tick, 0.35, targeted=True, preferred_subsystem="sensors")
        sim_vac.primary_ship.apply_incoming_hit(sim_vac.tick, 0.35, targeted=True, preferred_subsystem="sensors")

        hp_press = sim_press.subsystems.node("sensors").health
        hp_vac = sim_vac.subsystems.node("sensors").health
        self.assertLess(hp_press, hp_vac)
        self.assertAlmostEqual(hp_vac, 0.65, places=4)
        self.assertAlmostEqual(hp_press, 0.65 - 0.35 * 0.22, places=4)
        self.assertGreater(sim_press.compartments.get("bridge").fire_level, 0.35)
        self.assertEqual(sim_vac.compartments.get("bridge").fire_level, 0.0)

    def test_fire_chokes_below_15kpa_and_bulkhead_hatch_isolates_neighbors(self):
        sim = Simulation("tutorial_01", seed=21, ceiling=1.0, solo_mode=True)
        sim.step([_cmd(sim, 1, "claim", sess="p1", seat="helm"), _cmd(sim, 2, "claim", sess="p1", seat="engineering")])

        # Isolate bridge bulkhead before igniting bridge fire via penetration hit.
        acks_h, _ = sim.step([_cmd(sim, 3, "shipos", sess="p1", line="hatch bridge seal")])
        self.assertEqual(acks_h[0]["status"], "accepted")
        sim.primary_ship.apply_incoming_hit(sim.tick, 0.30, targeted=True, preferred_subsystem="sensors")
        self.assertGreater(sim.compartments.get("bridge").fire_level, 0.35)
        self.assertEqual(sim.compartments.get("ops_deck").pressure_kpa, 101.3)

        # Venting bridge drops below 15 kPa, extinguishing fire while sealed bulkhead keeps ops_deck pressurized.
        acks_v, _ = sim.step([_cmd(sim, 4, "shipos", sess="p1", line="vent bridge")])
        self.assertEqual(acks_v[0]["status"], "accepted")
        _step(sim, 220)
        bridge = sim.compartments.get("bridge")
        ops_deck = sim.compartments.get("ops_deck")
        self.assertLess(bridge.pressure_kpa, VACUUM_THRESHOLD_KPA)
        self.assertEqual(bridge.fire_level, 0.0)
        self.assertAlmostEqual(ops_deck.pressure_kpa, 101.3, places=1)

        # Unsealing bridge hatch immediately causes pressure bleed from adjacent ops_deck.
        sim.step([_cmd(sim, 5, "shipos", sess="p1", line="hatch bridge open")])
        _step(sim, 90)
        self.assertLess(sim.compartments.get("ops_deck").pressure_kpa, 95.0)

    def test_dc_team_and_field_patch_vacuum_efficiency_penalties(self):
        sim_p = Simulation("tutorial_01", seed=31, ceiling=1.0, solo_mode=True)
        sim_v = Simulation("tutorial_01", seed=31, ceiling=1.0, solo_mode=True)
        sim_p.step([_cmd(sim_p, 1, "claim", sess="sp", seat="helm"), _cmd(sim_p, 2, "claim", sess="sp", seat="engineering")])
        sim_v.step([_cmd(sim_v, 1, "claim", sess="sv", seat="helm"), _cmd(sim_v, 2, "claim", sess="sv", seat="engineering")])

        # Vent ship_v to vacuum first, then apply identical damage to cargo_bay breach & radiators.
        sim_v.step([_cmd(sim_v, 3, "shipos", sess="sv", line="vent all")])
        _step(sim_v, 180)
        for sim in (sim_p, sim_v):
            sim.compartments.get("cargo_bay").breach_rate = 0.60
            sim.subsystems.node("radiators").health = 0.40
            sim.subsystems.node("radiators").status = "DEGRADED"

        acks_p, _ = sim_p.step([_cmd(sim_p, 3, "shipos", sess="sp", line="dc cargo_bay"), _cmd(sim_p, 4, "shipos", sess="sp", line="patch radiators")])
        acks_v, _ = sim_v.step([_cmd(sim_v, 4, "shipos", sess="sv", line="dc cargo_bay"), _cmd(sim_v, 5, "shipos", sess="sv", line="patch radiators")])
        self.assertTrue(all(a["status"] == "accepted" for a in acks_p + acks_v))

        _step(sim_p, 92)
        _step(sim_v, 92)
        self.assertLess(sim_p.compartments.get("cargo_bay").breach_rate, sim_v.compartments.get("cargo_bay").breach_rate)
        self.assertIsNone(sim_p.systems.active_patch)
        self.assertGreaterEqual(sim_p.subsystems.node("radiators").health, 0.75)
        self.assertIsNotNone(sim_v.systems.active_patch)

        _step(sim_v, 45)
        self.assertIsNone(sim_v.systems.active_patch)
        self.assertGreaterEqual(sim_v.subsystems.node("radiators").health, 0.75)

    def test_g_juice_protection_stim_toxicity_gloc_and_dock_recovery(self):
        sim_no = Simulation("tutorial_01", seed=41, ceiling=1.0, solo_mode=True)
        sim_ju = Simulation("tutorial_01", seed=41, ceiling=1.0, solo_mode=True)
        sim_no.step([_cmd(sim_no, 1, "claim", sess="no", seat="helm")])
        sim_ju.step([_cmd(sim_ju, 1, "claim", sess="ju", seat="helm")])

        acks, _ = sim_ju.step([_cmd(sim_ju, 2, "shipos", sess="ju", line="juice")])
        self.assertEqual(acks[0]["status"], "accepted")
        self.assertEqual(sim_ju.systems.juice_doses, 2)
        self.assertGreater(sim_ju.systems.effective_max_safe_g(), 2.50)

        for _ in range(180):
            sim_no.systems.step_after_forces(DT, 0.5, 0.0, accel_g=2.50)
            sim_ju.systems.step_after_forces(DT, 0.5, 0.0, accel_g=2.50)
        self.assertGreater(sim_no.systems.crew_stress, 0.12)
        self.assertAlmostEqual(sim_ju.systems.crew_stress, 0.0, places=5)

        # Two more rapid injections drive stim_load >= 0.99 -> stim overdose G-LOC.
        sim_ju.step([_cmd(sim_ju, 3, "shipos", sess="ju", line="juice")])
        self.assertFalse(sim_ju.systems.g_loc_active)
        sim_ju.step([_cmd(sim_ju, 4, "shipos", sess="ju", line="juice")])
        self.assertEqual(sim_ju.systems.juice_doses, 0)
        self.assertGreaterEqual(sim_ju.systems.stim_load, 0.99)
        self.assertTrue(sim_ju.systems.g_loc_active)

        ok, err = sim_ju.systems.inject_juice()
        self.assertFalse(ok)
        self.assertEqual(err, "juice_empty")

        # Resting at 0G allows stim_load and crew_stress to metabolize <= 0.65 and clear G-LOC cleanly.
        for _ in range(1200):
            sim_ju.systems.step_after_forces(DT, 0.0, 0.0, accel_g=0.0)
        self.assertLessEqual(sim_ju.systems.stim_load, 0.65)
        self.assertLessEqual(sim_ju.systems.crew_stress, 0.65)
        self.assertFalse(sim_ju.systems.g_loc_active)

        # Docked repair service clears compartment damage and refills G-juice doses.
        sim_ju.compartments.get("magazine").breach_rate = 0.45
        sim_ju.compartments.get("magazine").fire_level = 0.50
        if sim_ju.primary_ship.docking.berth is None:
            sim_ju.primary_ship.docking.berth = Berth(
                id="test_berth",
                position_m=sim_ju.motion.position,
                velocity_mps=sim_ju.motion.velocity,
                forward_world=(1.0, 0.0, 0.0),
                up_world=(0.0, 1.0, 0.0),
            )
        sim_ju.primary_ship.docking.state = "HARD_LATCH"
        svc_err = sim_ju.primary_ship.sector.start_service("repair", sim_ju.primary_ship.docking)
        self.assertEqual(svc_err["kind"], "repair")
        _step(sim_ju, 190)
        self.assertEqual(sim_ju.systems.juice_doses, sim_ju.systems.juice_doses_cap)
        self.assertFalse(sim_ju.systems.g_loc_active)
        self.assertEqual(sim_ju.systems.stim_load, 0.0)
        self.assertEqual(sim_ju.compartments.get("magazine").breach_rate, 0.0)
        self.assertEqual(sim_ju.compartments.get("magazine").fire_level, 0.0)
        self.assertAlmostEqual(sim_ju.compartments.get("magazine").pressure_kpa, 101.3, places=1)

    def test_authority_shipos_nl_bridge_crew_agent_checkpoint_and_v3_wire(self):
        sim = Simulation("tutorial_01", seed=51, ceiling=1.0, solo_mode=False)
        sim.step([
            _cmd(sim, 1, "claim", sess="helm_s", seat="helm"),
            _cmd(sim, 1, "claim", sess="eng_s", seat="engineering"),
        ])

        # Helm cannot operate deck valves when engineering seat is held by another session,
        # while crash-couch G-Juice injection works for any held bridge crew station.
        acks_bad, _ = sim.step([_cmd(sim, 2, "shipos", sess="helm_s", line="vent all")])
        self.assertEqual(acks_bad[0]["status"], "denied")
        self.assertEqual(acks_bad[0]["reason"], "wrong_seat")

        acks_juice, _ = sim.step([_cmd(sim, 3, "shipos", sess="helm_s", line="juice")])
        self.assertEqual(acks_juice[0]["status"], "accepted")
        self.assertEqual(sim.systems.juice_doses, 2)

        self.assertEqual(parse_line("vent engineering")[1]["action"], "vent_comp")
        self.assertEqual(parse_line("hatch ops_deck seal")[1]["params"], {"target": "ops_deck", "sealed": True})
        self.assertEqual(parse_line("dc magazine")[1]["action"], "dc_send")
        self.assertEqual(parse_line("juice")[1]["action"], "inject_juice")
        acts = parse_phrase("combat vacuum then seal bridge hatch and send dc to cargo_bay then inject juice")
        self.assertEqual([a["action"] for a in acts], ["vent_comp", "hatch_seal", "dc_send", "inject_juice"])
        validated = validate_translator_actions([
            {"kind": "engineering", "action": "vent_comp", "params": {"target": "bridge", "vent": True}},
            {"kind": "engineering", "action": "inject_juice", "params": {}},
        ])
        self.assertIsNone(validated[1]["required_seat"])
        self.assertIn("vent_comp", HttpJsonTranslator.SYSTEM_PROMPT)
        validate_crew_command("engineering", "vent cargo_bay")
        validate_crew_command("engineering", "juice")
        with self.assertRaises(ValueError):
            validate_crew_command("ops", "vent cargo_bay")

        snap = sim.snapshot()
        ctx = summarize_bridge_context(snap)
        self.assertIn("compartments", ctx)
        self.assertEqual(len(ctx["compartments"]["decks"]), len(COMPARTMENT_IDS))
        status_txt = format_status(snap)
        self.assertIn("ATMO", status_txt)
        self.assertIn("JUICE", status_txt)

        # Continuous checkpoint round-trip parity.
        sim.step([_cmd(sim, 2, "shipos", sess="eng_s", line="vent drive_bay")])
        sim.step([_cmd(sim, 3, "shipos", sess="eng_s", line="hatch drive_bay seal")])
        sim.step([_cmd(sim, 4, "shipos", sess="eng_s", line="dc drive_bay")])
        _step(sim, 40)
        state = sim.export_checkpoint(continuous=True)
        sim2 = Simulation.from_checkpoint(state, solo_mode=False, resume_armed=True)
        self.assertAlmostEqual(
            sim2.compartments.get("drive_bay").pressure_kpa,
            sim.compartments.get("drive_bay").pressure_kpa,
            places=5,
        )
        self.assertTrue(sim2.compartments.get("drive_bay").hatch_sealed)
        self.assertTrue(sim2.compartments.get("drive_bay").dc_team)
        self.assertEqual(sim2.systems.juice_doses, sim.systems.juice_doses)

        # Wire v=3 server snapshot exposes compartments and juice cleanly.
        sim3 = Simulation("tutorial_01", seed=51, solo_mode=True)
        with FlightServer(sim3, port=0, wire_version=VERSION_V3) as srv:
            port = srv.address[1]
            with socket.create_connection(("127.0.0.1", port), timeout=5.0) as sock:
                sock.settimeout(2.0)
                buf = LineBuffer()
                frames = []
                while len(frames) < 2:
                    srv._poll(0.02)
                    try:
                        data = sock.recv(16384)
                    except TimeoutError:
                        data = b""
                    if data:
                        for rec, _ in buf.feed(data):
                            frames.append(rec)
                hello, key0 = frames[0], frames[1]
                client_snap = apply_v3_frame(None, key0, hello["static_meta"])
                self.assertIn("compartments", client_snap)
                self.assertEqual(len(client_snap["compartments"]["decks"]), 6)
                self.assertEqual(client_snap["juice_doses"], 3)

        # Live Wire v=3 ShipOSClient commands + deterministic replay() parity.
        with tempfile.TemporaryDirectory() as tmp:
            trace_path = Path(tmp) / "s22_comp_juice.jsonl"
            srv_sim = Simulation("tutorial_01", seed=61, epoch="wire22", solo_mode=True)
            with trace_path.open("w", encoding="utf-8") as tf, FlightServer(srv_sim, port=0, trace=tf, wire_version=VERSION_V3) as srv:
                th = threading.Thread(target=srv.run, kwargs={"max_ticks": 120}, daemon=True)
                th.start()
                cli = ShipOSClient("127.0.0.1", srv.address[1])
                try:
                    c1, _ = cli.run_line("claim helm")
                    c2, _ = cli.run_line("claim engineering")
                    self.assertEqual((c1["status"], c2["status"]), ("accepted", "accepted"))
                    for line in ("hatch bridge seal", "vent bridge", "dc bridge", "juice"):
                        ack, _ = cli.run_line(line)
                        self.assertEqual(ack["status"], "accepted", f"Command {line!r} failed: {ack}")
                    self.assertEqual(cli.latest["juice_doses"], 2)
                    self.assertTrue(cli.latest["juice_active"])
                    self.assertEqual(cli.latest["compartments"]["dc_deck"], "bridge")
                finally:
                    cli.close()
                    th.join(timeout=5.0)
            self.assertEqual(replay(trace_path), 120)
