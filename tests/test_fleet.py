import copy
import json
import socket
import threading
import time
import unittest

from flight_lab.nl_bridge import translate_intent
from flight_lab.scenarios import load_scenario, validate_manifest
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.wire import LineBuffer, VERSION_V2, send_frame


def _connect_and_handshake(port):
    sock = socket.create_connection(("127.0.0.1", port), timeout=5.0)
    sock.settimeout(2.0)
    buf = LineBuffer()
    records = []
    while len(records) < 2:
        data = sock.recv(8192)
        if not data:
            break
        for rec, _ in buf.feed(data):
            records.append(rec)
    return sock, buf, records[0]


def _recv_until(sock, buf, pred, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        data = sock.recv(8192)
        if not data:
            break
        for rec, _ in buf.feed(data):
            if pred(rec):
                return rec
    raise TimeoutError("timed out waiting for expected server frame")


class FleetAndHorizonTests(unittest.TestCase):
    def _cmd(self, sim, session, seq, kind, **fields):
        msg = {"v": VERSION_V2, "type": kind, "epoch": sim.epoch, "session": session, "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return session, msg

    def test_fleet_manifests_and_duplicate_or_single_faction_rejection(self):
        coop = load_scenario("fleet_coop_01")
        pvp = load_scenario("skirmish_pvp_01")
        self.assertEqual(len(coop["ships"]), 2)
        self.assertEqual(len(pvp["ships"]), 2)

        bad_dup = copy.deepcopy(coop)
        bad_dup["ships"][1]["id"] = bad_dup["ships"][0]["id"]
        with self.assertRaisesRegex(ValueError, "duplicate ship id"):
            validate_manifest(bad_dup)

        bad_pvp = copy.deepcopy(pvp)
        bad_pvp["ships"][1]["faction"] = "alpha"
        with self.assertRaisesRegex(ValueError, "opposing ship factions"):
            validate_manifest(bad_pvp)

    def test_live_server_fow_isolation_independent_watchdogs_and_railgun_pvp(self):
        sim = Simulation("skirmish_pvp_01", epoch="pvp9", solo_mode=False, join_token="fowsec")
        with FlightServer(sim, port=0) as srv:
            th = threading.Thread(target=srv.run, kwargs={"max_ticks": 180}, daemon=True)
            th.start()
            port = srv.address[1]
            sock_a, buf_a, hello_a = _connect_and_handshake(port)
            sock_b, buf_b, hello_b = _connect_and_handshake(port)
            sa, sb = hello_a["session"], hello_b["session"]
            try:
                # Peer A claims rocinante; Peer B auths -> switches to opfor_corvette -> claims helm+ops
                for idx, (s, kind, kw) in enumerate([
                    (sa, "auth", {"token": "fowsec"}),
                    (sa, "claim", {"seat": "helm"}),
                    (sa, "claim", {"seat": "ops"}),
                    (sa, "ops", {"action": "sensor_mode", "params": {"mode": "ACTIVE"}}),
                    (sa, "input", {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]}),
                    (sa, "arm", {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]}),
                ], 1):
                    sock_a.sendall(send_frame({"v": 2, "type": kind, "epoch": sim.epoch, "session": sa, "seq": idx, "seen_tick": 0, **kw}))

                for idx, (kind, kw) in enumerate([
                    ("auth", {"token": "fowsec"}),
                    ("select_ship", {"ship_id": "opfor_corvette"}),
                    ("claim", {"seat": "ops"}),
                    ("ops", {"action": "set_policy", "params": {"policy": "SILENT_COAST", "target_id": None}}),
                    ("shipos", {"line": "say Secret Beta Chat"}),
                ], 1):
                    sock_b.sendall(send_frame({"v": 2, "type": kind, "epoch": sim.epoch, "session": sb, "seq": idx, "seen_tick": 0, **kw}))

                # Wait cleanly until Peer B's SILENT_COAST order is accepted before sampling Peer A snapshots
                _recv_until(sock_b, buf_b, lambda r: r.get("type") == "ack" and r.get("seq") == 4 and r.get("status") == "accepted", timeout=3.0)
                seen_a = []
                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline:
                    data = sock_a.recv(8192)
                    if not data:
                        break
                    for rec, _ in buf_a.feed(data):
                        if rec.get("reason") == "chat" or "Secret Beta Chat" in json.dumps(rec):
                            self.fail(f"Fog-of-War leaked opposing chat event to Peer A: {rec}")
                        if rec["type"] == "snapshot":
                            self.assertNotIn("fleet", rec)
                            self.assertEqual(rec["ship_id"], "rocinante")
                            seen_a.append(rec)
                    if any(s["tracks"].get("opfor_corvette", {}).get("lost") is True and s["tracks"]["opfor_corvette"].get("subsystems") is None for s in seen_a):
                        break
                self.assertTrue(any(
                    s["tracks"].get("opfor_corvette", {}).get("lost") is True
                    and s["tracks"]["opfor_corvette"].get("subsystems") is None
                    for s in seen_a
                ), f"Expected SILENT_COAST opfor_corvette at 4.9 km to drop to lost=True; last={seen_a[-1]['tracks'].get('opfor_corvette') if seen_a else None}")
            finally:
                sock_a.close()
                sock_b.close()
                th.join(timeout=3.0)

        # Verify independent ship step & PvP duel mechanics offline:
        # When opfor_corvette burns torch (high IR), rocinante acquires LOCKED, aligns fixed nose, and mission-kills opfor_corvette -> VICTORY_ALPHA
        pvp = Simulation("skirmish_pvp_01", epoch="duel9", solo_mode=True)
        pvp.step([
            self._cmd(pvp, "ha", 1, "claim", seat="helm"),
            self._cmd(pvp, "ha", 2, "claim", seat="ops"),
            self._cmd(pvp, "hb", 1, "select_ship", ship_id="opfor_corvette"),
            self._cmd(pvp, "hb", 2, "claim", seat="helm"),
        ])
        pvp.step([self._cmd(pvp, "ha", 3, "input"), self._cmd(pvp, "hb", 3, "input")])
        pvp.step([
            self._cmd(pvp, "ha", 4, "arm"),
            self._cmd(pvp, "ha", 5, "ops", action="sensor_mode", params={"mode": "ACTIVE"}),
            self._cmd(pvp, "hb", 4, "arm"),
        ])
        # Independent per-ship wall expiry cuts ONLY opfor_corvette, leaving rocinante armed!
        pvp.step([], wall_expired={"opfor_corvette"})
        self.assertTrue(pvp.ships["rocinante"].pilot.armed)
        self.assertFalse(pvp.ships["opfor_corvette"].pilot.armed)

        # Re-arm opfor_corvette and burn torch briefly -> rocinante detects plume -> ALIGN_TARGET + railgun -> VICTORY_ALPHA
        pvp.step([self._cmd(pvp, "hb", 5, "input")])
        pvp.step([self._cmd(pvp, "hb", 6, "arm")])
        pvp.step([self._cmd(pvp, "hb", 7, "input", throttle=0.5, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])])
        roci_snap = pvp.snapshot_for("rocinante")
        self.assertFalse(roci_snap["tracks"]["opfor_corvette"]["lost"])
        self.assertEqual(roci_snap["tracks"]["opfor_corvette"]["lock_quality"], "LOCKED")
        pvp.step([
            self._cmd(pvp, "ha", 6, "assist", mode="ALIGN_TARGET", target_id="opfor_corvette"),
            self._cmd(pvp, "ha", 7, "ops", action="set_policy", params={"policy": "ENGAGE_AUTHORIZED", "target_id": "opfor_corvette"}),
        ])
        for _ in range(900):
            pvp.step()
            if pvp.finished:
                break
        self.assertTrue(pvp.finished)
        self.assertEqual(pvp.outcome, "VICTORY_ALPHA")

    def test_continuous_mid_burn_checkpoint_and_nl_bridge_guard(self):
        # Continuous checkpoint mid-burn on fleet_coop_01 matches uninterrupted trajectory identically
        unint = Simulation("fleet_coop_01", epoch="cont1", solo_mode=True)
        unint.step([self._cmd(unint, "h", 1, "claim", seat="helm")])
        unint.step([self._cmd(unint, "h", 2, "input")])
        unint.step([self._cmd(unint, "h", 3, "arm")])
        unint.step([self._cmd(unint, "h", 4, "assist", mode="GOTO_TARGET", target_id="raider_corvette")])
        for _ in range(40):
            unint.step()

        ckpt = unint.export_checkpoint(continuous=True)
        resumed = Simulation.from_checkpoint(ckpt, epoch="cont1", solo_mode=True, resume_armed=True)
        for _ in range(25):
            unint.step()
            resumed.step()
        u_snap = unint.snapshot()
        r_snap = resumed.snapshot()
        for idx in range(3):
            self.assertAlmostEqual(u_snap["position_m"][idx], r_snap["position_m"][idx], places=9)
            self.assertAlmostEqual(u_snap["velocity_mps"][idx], r_snap["velocity_mps"][idx], places=9)
        self.assertAlmostEqual(u_snap["main_fuel_kg"], r_snap["main_fuel_kg"], places=9)
        self.assertAlmostEqual(u_snap["drive_temp_k"], r_snap["drive_temp_k"], places=9)

        # Advisory nl_bridge validates allowed translator output cleanly and rejects unsafe actions
        draft = translate_intent(
            1, "flip and set power to 60%", ["helm"], unint.systems,
            translator=lambda _p, _ctx: [
                {"kind": "assist", "params": {"mode": "FLIP_RETROGRADE", "target_id": None}, "summary": "Flip retrograde"},
                {"kind": "engineering", "action": "reactor_cap", "params": {"fraction": 0.6}, "summary": "Cap reactor 60%"},
            ],
        )
        self.assertEqual(draft["advisor"], "nl_bridge")
        self.assertEqual(draft["blocked_seats"], ["engineering"])
        with self.assertRaisesRegex(ValueError, "unsafe_nl_bridge_action"):
            translate_intent(
                2, "hack server", ["helm", "engineering", "ops"], unint.systems,
                translator=lambda _p, _ctx: [{"kind": "eval_shell", "params": {}}],
            )

    def test_s10_audit_fow_lost_hostile_beacon_symmetric_tether_and_shipos_ship(self):
        # 1. LOST non-ship hostile contact must not leak ground-truth live position/velocity into beacon_* / range_m / speed_mps
        fow = Simulation("fleet_coop_01", epoch="fow10", solo_mode=True)
        fow.contacts[1]["position_m"] = [9200.0, 50.0, 0.0]
        fow.contacts[1]["velocity_mps"] = [-22.0, 3.0, 0.0]
        fow.step()
        s_lost = fow.snapshot_for("vanguard")
        self.assertTrue(s_lost["tracks"]["raider_corvette"]["lost"])
        self.assertNotEqual(s_lost["beacon_position_m"], fow.contacts[1]["position_m"])
        self.assertEqual(s_lost["beacon_velocity_mps"], [0.0, 0.0, 0.0])

        # 2. Heavy tug towing allied ShipActor applies equal-and-opposite force to towed ShipActor via Verlet
        coop = Simulation("fleet_coop_01", epoch="tow10", solo_mode=True)
        coop.ships["mule_tug"].motion.position = (12.0, 0.0, 0.0)
        coop.ships["mule_tug"].motion.velocity = (0.0, 0.0, 0.0)
        coop.ships["vanguard"].motion.position = (0.0, 0.0, 0.0)
        coop.ships["vanguard"].motion.velocity = (0.0, 0.0, 0.0)
        coop.step([
            self._cmd(coop, "mt", 1, "select_ship", ship_id="mule_tug"),
            self._cmd(coop, "mt", 2, "claim", seat="helm"),
        ])
        coop.step([self._cmd(coop, "mt", 3, "input")])
        coop.step([self._cmd(coop, "mt", 4, "arm")])
        acks, _ = coop.step([self._cmd(coop, "mt", 5, "tether", action="attach", target_id="vanguard")])
        self.assertEqual(acks[0]["status"], "accepted")
        coop.step([self._cmd(coop, "mt", 6, "input", throttle=0.8, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])])
        for _ in range(45):
            coop.step()
        self.assertGreater(coop.ships["vanguard"].motion.velocity[0], 0.05)
        coop_ckpt = coop.export_checkpoint(continuous=True)
        coop_resumed = Simulation.from_checkpoint(coop_ckpt, epoch="tow10", solo_mode=True, resume_armed=True)
        self.assertAlmostEqual(coop_resumed.ships["mule_tug"].tether.rest_length_m, coop.ships["mule_tug"].tether.rest_length_m, places=9)

        # 3. Single-ship shipos 'ship <id>' resolves exactly once on a shared command tick
        lb = Simulation("last_berth_01", epoch="lb10", solo_mode=True)
        acks, _ = lb.step([
            self._cmd(lb, "p", 1, "claim", seat="helm"),
            self._cmd(lb, "p", 2, "shipos", line="ship unknown_hull"),
            self._cmd(lb, "p", 3, "shipos", line="status"),
        ])
        self.assertEqual(len(acks), 3)
        self.assertEqual(acks[1]["reason"], "release_seats_first")
        self.assertEqual(acks[2]["status"], "accepted")
