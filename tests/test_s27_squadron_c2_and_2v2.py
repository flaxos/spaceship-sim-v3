import json
from pathlib import Path
import tempfile
import unittest

from flight_lab.fleet_c2 import estimate_torpedo_flight_ticks, evaluate_datalink
from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V3


def _cmd(sim, sess, seq, msg_type, **fields):
    msg = {"v": 2, "type": msg_type, "epoch": sim.epoch, "session": sess, "seq": seq, "seen_tick": sim.tick}
    if msg_type in ("input", "arm"):
        msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
    msg.update(fields)
    return sess, msg


class Sprint27SquadronC2And2v2Tests(unittest.TestCase):
    def test_c2_datalink_optical_radio_relay_and_occluded_redaction(self):
        sim = Simulation("squadron_2v2_01", epoch="c2dl", solo_mode=False)
        roci = sim.ships["rocinante"]
        morr = sim.ships["morrigan_a"]

        # Unoccluded -> OPTICAL_LASER instant
        self.assertEqual(evaluate_datalink(roci, morr, sim)["mode"], "OPTICAL_LASER")

        # Put morrigan_a behind vesta_spire (2200, 950, 0) from rocinante (0,0,0), with belt_nav_relay clear
        morr.motion.position = (4400.0, 1900.0, 0.0)
        rel = evaluate_datalink(roci, morr, sim)
        self.assertEqual(rel["mode"], "RADIO_RELAY")
        self.assertEqual(rel["relay_id"], "belt_nav_relay")
        self.assertGreaterEqual(rel["delay_ticks"], 18)

        sim.step([_cmd(sim, "rc", 1, "select_ship", ship_id="rocinante")])
        sim.step([_cmd(sim, "rc", 2, "claim", seat="command")])
        acks, _ = sim.step([
            _cmd(sim, "rc", 3, "c2_order", target_ship="morrigan_a", kind="WAYPOINT", position_m=[4100.0, 1800.0, 0.0]),
        ])
        self.assertEqual(acks[0]["status"], "accepted")
        order = sim.fleet_c2.orders[-1]
        self.assertEqual(order["link_mode"], "RADIO_RELAY")
        self.assertEqual(order["status"], "QUEUED")
        delay = int(order["deliver_tick"]) - int(order["issued_tick"])
        for _ in range(delay + 2):
            sim.step()
        self.assertEqual(sim.fleet_c2.orders[-1]["status"], "ACCEPTED")
        self.assertEqual(morr.assist.mode, "PLOT_COURSE")

        # Clear relay -> OCCLUDED redacts telemetry until LOS opens
        sim_occ = Simulation("squadron_2v2_01", epoch="c2occ", solo_mode=False)
        sim_occ.contacts = [c for c in sim_occ.contacts if c["id"] != "belt_nav_relay"]
        sim_occ.ships["morrigan_a"].motion.position = (4400.0, 1900.0, 0.0)
        snap_occ = sim_occ.snapshot_for("rocinante")
        self.assertEqual(snap_occ["datalink_allies"]["morrigan_a"]["link_mode"], "OCCLUDED")
        self.assertIsNone(snap_occ["datalink_allies"]["morrigan_a"]["position_m"])
        self.assertIsNone(snap_occ["datalink_allies"]["morrigan_a"]["fuel_kg"])

        sim_occ.step([_cmd(sim_occ, "rc", 1, "select_ship", ship_id="rocinante")])
        sim_occ.step([_cmd(sim_occ, "rc", 2, "claim", seat="command")])
        sim_occ.step([_cmd(sim_occ, "rc", 3, "c2_order", target_ship="morrigan_a", kind="HOLD_ELLIPSE", position_m=[4400.0, 1900.0, 0.0])])
        self.assertEqual(sim_occ.fleet_c2.orders[-1]["status"], "QUEUED")
        for _ in range(5):
            sim_occ.step()
        self.assertEqual(sim_occ.fleet_c2.orders[-1]["status"], "QUEUED")
        # Move into direct LOS -> delivers automatically next tick
        sim_occ.ships["morrigan_a"].motion.position = (400.0, -400.0, 0.0)
        sim_occ.step()
        self.assertEqual(sim_occ.fleet_c2.orders[-1]["status"], "ACCEPTED")

    def test_staggered_dual_ship_tot_salvo_convergence(self):
        sim = Simulation("squadron_2v2_01", epoch="c2tot", solo_mode=False)
        roci = sim.ships["rocinante"]
        morr = sim.ships["morrigan_a"]
        op = sim.ships["opfor_lead"]
        roci.motion.position = (1600.0, 0.0, 0.0)
        morr.motion.position = (3200.0, -400.0, 0.0)
        roci.sensors.set_mode("ACTIVE")
        morr.sensors.set_mode("ACTIVE")
        op.sensors.set_mode("ACTIVE")

        t_r = estimate_torpedo_flight_ticks(roci, op.motion.position, op.motion.velocity, sim.gravity_sources)
        t_m = estimate_torpedo_flight_ticks(morr, op.motion.position, op.motion.velocity, sim.gravity_sources)
        self.assertGreater(t_r - t_m, 100)

        sim.step([_cmd(sim, "rc", 1, "select_ship", ship_id="rocinante")])
        sim.step([_cmd(sim, "rc", 2, "claim", seat="command")])
        tot_s = round(max(t_r, t_m) / 60.0 + 1.0, 2)
        sim.step([
            _cmd(sim, "rc", 3, "c2_order", target_ship="morrigan_a", kind="TOT_SALVO", target_id="opfor_lead", tot_s=tot_s),
            _cmd(sim, "rc", 4, "c2_order", target_ship="rocinante", kind="TOT_SALVO", target_id="opfor_lead", tot_s=tot_s),
        ])
        launch_ticks = {}
        impact_ticks = []
        for _ in range(900):
            _, evs = sim.step()
            for ev in evs:
                if ev.get("reason") == "torpedo_launched":
                    launch_ticks[ev["ship_id"]] = sim.tick
                if ev.get("reason") == "salvo_impact" and ev.get("ship_id") == "opfor_lead":
                    impact_ticks.append(sim.tick)
        self.assertGreater(launch_ticks["morrigan_a"] - launch_ticks["rocinante"], 100)
        self.assertEqual(len(impact_ticks), 2)
        self.assertLessEqual(abs(impact_ticks[1] - impact_ticks[0]) / 60.0, 0.5)

    def test_human_helm_non_override_agency_and_shipos_c2(self):
        sim = Simulation("squadron_2v2_01", epoch="c2hum", solo_mode=False)
        morr = sim.ships["morrigan_a"]

        sim.step([
            _cmd(sim, "rc", 1, "select_ship", ship_id="rocinante"),
            _cmd(sim, "mh", 1, "select_ship", ship_id="morrigan_a"),
        ])
        sim.step([
            _cmd(sim, "rc", 2, "claim", seat="command"),
            _cmd(sim, "mh", 2, "claim", seat="helm"),
        ])
        sim.step()
        sim.step([_cmd(sim, "mh", 3, "input")])
        sim.step([_cmd(sim, "mh", 4, "arm")])

        # Issuing FLANK_ARC must NOT touch human Helm stick or assist mode; stays PROPOSED
        acks, _ = sim.step([
            _cmd(sim, "rc", 3, "shipos", line="c2 morrigan_a flank 2200,-600,0 250"),
        ])
        self.assertEqual(acks[0]["status"], "accepted")
        self.assertEqual(morr.assist.mode, "MANUAL")
        snap_m = sim.snapshot_for("morrigan_a")
        self.assertEqual(len(snap_m["c2_pending_for_me"]), 1)
        oid = snap_m["c2_pending_for_me"][0]["order_id"]
        self.assertEqual(snap_m["c2_pending_for_me"][0]["kind"], "FLANK_ARC")

        # Human explicitly ACCEPTS via ShipOS
        acks, _ = sim.step([_cmd(sim, "mh", 5, "shipos", line=f"c2 accept {oid}")])
        self.assertEqual(acks[0]["status"], "accepted")
        self.assertEqual(morr.assist.mode, "PLOT_COURSE")
        self.assertTrue(morr.assist.plotted_course["via_waypoints_m"])
        self.assertEqual(sim.snapshot_for("morrigan_a")["c2_pending_for_me"], [])

        # Manual input takeover overrides active C2 nav order cleanly
        sim.step([_cmd(sim, "mh", 6, "input", throttle=0.25)])
        self.assertEqual(sim.fleet_c2.orders[-1]["status"], "OVERRIDDEN")
        self.assertEqual(morr.assist.mode, "MANUAL")

        # Second order explicitly OVERRIDDEN by human Helm
        sim.step([_cmd(sim, "rc", 4, "c2_order", target_ship="morrigan_a", kind="WAYPOINT", position_m=[900.0, -300.0, 0.0])])
        oid2 = sim.snapshot_for("morrigan_a")["c2_pending_for_me"][0]["order_id"]
        sim.step([_cmd(sim, "mh", 7, "c2_response", order_id=oid2, decision="OVERRIDE")])
        self.assertEqual(sim.fleet_c2.orders[-1]["status"], "OVERRIDDEN")
        self.assertEqual(morr.assist.mode, "MANUAL")

    def test_squadron_2v2_fow_isolation_checkpoint_and_live_v3_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            trace_path = Path(tmp) / "s27_v3.jsonl"
            sim = Simulation("squadron_2v2_01", epoch="s27v3", solo_mode=False)
            with trace_path.open("w", encoding="utf-8") as tf, FlightServer(sim, port=0, trace=tf, wire_version=VERSION_V3) as srv:
                self.assertEqual(srv.version, VERSION_V3)
                sim.step([
                    _cmd(sim, "a_cmd", 1, "select_ship", ship_id="rocinante"),
                    _cmd(sim, "b_cmd", 1, "select_ship", ship_id="opfor_lead"),
                ])
                sim.step([
                    _cmd(sim, "a_cmd", 2, "claim", seat="command"),
                    _cmd(sim, "b_cmd", 2, "claim", seat="command"),
                ])
                sim.step([
                    _cmd(sim, "a_cmd", 3, "c2_order", target_ship="morrigan_a", kind="HOLD_ELLIPSE", position_m=[400.0, -400.0, 0.0]),
                    _cmd(sim, "b_cmd", 3, "c2_order", target_ship="opfor_wing", kind="WAYPOINT", position_m=[4100.0, -320.0, 0.0]),
                ])
                snap_a = sim.snapshot_for("rocinante")
                snap_b = sim.snapshot_for("opfor_lead")
                self.assertEqual(set(snap_a["datalink_allies"].keys()), {"morrigan_a"})
                self.assertEqual(set(snap_b["datalink_allies"].keys()), {"opfor_wing"})
                self.assertTrue(all(o["faction"] == "alpha" for o in snap_a["c2_orders"]))
                self.assertTrue(all(o["faction"] == "beta" for o in snap_b["c2_orders"]))

                ckpt = sim.export_checkpoint(continuous=True)
                restored = Simulation.from_checkpoint(ckpt, solo_mode=False)
                self.assertEqual(len(restored.fleet_c2.orders), len(sim.fleet_c2.orders))
                self.assertEqual(restored.fleet_c2.orders[0]["kind"], sim.fleet_c2.orders[0]["kind"])

            # Verify live FlightServer Wire v=3 trace write from clean tick-0 state -> replay()
            trace_v3 = Path(tmp) / "s27_live_v3.jsonl"
            sim_live = Simulation("squadron_2v2_01", epoch="s27live", solo_mode=False)
            with trace_v3.open("w", encoding="utf-8") as tf2, FlightServer(sim_live, port=0, trace=tf2, wire_version=VERSION_V3) as srv2:
                srv2._step_once(
                    0.0, 0.0, (),
                    [_cmd(sim_live, "a_cmd", 1, "select_ship", ship_id="rocinante")],
                    [], set(), False,
                )
                srv2._step_once(
                    0.02, 0.0, (),
                    [_cmd(sim_live, "a_cmd", 2, "claim", seat="command")],
                    [], set(), False,
                )
                srv2._step_once(
                    0.04, 0.0, (),
                    [_cmd(sim_live, "a_cmd", 3, "c2_order", target_ship="morrigan_a", kind="WAYPOINT", position_m=[600.0, -350.0, 0.0])],
                    [], set(), False,
                )
            self.assertEqual(replay(trace_v3), sim_live.tick)


if __name__ == "__main__":
    unittest.main()
