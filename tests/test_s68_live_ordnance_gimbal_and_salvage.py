"""Sprint 68 (ADR-072): Live 3D Phase 14-15 ordnance, 12-deg gimbal rail, winch spooling & sandbox salvage custody."""

from __future__ import annotations

import contextlib
import json
import socket
import tempfile
import time
import unittest

from flight_lab.hulls import VALID_HULLS, VALID_LOADOUTS, apply_loadout_to_hull, load_hull
from flight_lab.motion import add, norm, scale
from flight_lab.operations.yard import migrate_preset
from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V2, LineBuffer, send_frame


def _cmd(sim: Simulation, session: str, seq: int, kind: str, **fields) -> tuple[str, dict]:
    msg = {
        "v": VERSION_V2,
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


class Sprint68LiveOrdnanceGimbalAndSalvageTests(unittest.TestCase):
    def test_drydock_3_0_hardpoint_gating_docked_swap_rearm_and_wire_budget(self) -> None:
        # Baseline sector_sandbox_v2 Wire v=2 snapshot must remain <= 15,000 B (0 B overhead)
        sb = Simulation("sector_sandbox_v2", seed=330, epoch="s68_wire")
        self.assertLessEqual(len(send_frame(sb.snapshot())), 15000)
        for _ in range(30):
            sb.step()
        self.assertLessEqual(len(send_frame(sb.snapshot())), 15000)

        for hid in VALID_HULLS:
            hull = load_hull(hid)
            hp = hull["hardpoints"]
            for lid in VALID_LOADOUTS:
                mig = migrate_preset(hull, lid)
                if lid == "gimbal_rail":
                    should_fit = int(hp.get("railguns", 0)) >= 2
                elif lid == "heavy_rail":
                    should_fit = int(hp.get("railguns", 0)) >= 1
                elif lid in ("torp_salvo_rack", "guided_missile_rack", "smart_torp_bay"):
                    should_fit = int(hp.get("torpedo_tubes", 0)) >= 1
                elif lid == "rocket_pod":
                    should_fit = int(hp.get("pd_turrets", 0)) >= 1
                else:
                    should_fit = True

                if should_fit:
                    eff = apply_loadout_to_hull(hull, lid)
                    self.assertEqual(eff["loadout_id"], lid)
                    self.assertEqual(mig["status"], "Recognised")
                else:
                    with self.assertRaisesRegex(ValueError, "loadout_incompatible_hull"):
                        apply_loadout_to_hull(hull, lid)
                    self.assertEqual(mig["status"], "Incompatible hull · retain for review")

        # gimbal_rail is exclusive to twin-rail bastion_gunship
        bastion = Simulation("belt_theater_01", hull_id="bastion_gunship", loadout_id="gimbal_rail", epoch="s68_bg")
        self.assertEqual(bastion.systems.weapon_mount, "TRACKING_GIMBAL")
        self.assertAlmostEqual(bastion.systems.weapon_gimbal_deg, 12.0, places=2)
        with self.assertRaisesRegex(ValueError, "loadout_incompatible_hull"):
            Simulation("belt_theater_01", hull_id="corvette_escort", loadout_id="gimbal_rail")

        # Docked mid-mission swap to rocket_pod requires rearm to load 16 rockets, and standard resets cleanly
        corv = Simulation("belt_theater_01", hull_id="corvette_escort", epoch="s68_swap")
        corv.step([_cmd(corv, "h", 1, "claim", seat="helm"), _cmd(corv, "h", 2, "claim", seat="engineering")])
        berth = corv.primary_ship.docking.berth
        corv.motion.position = add(berth.position_m, (-2.8, 0.0, 0.0))
        corv.motion.velocity = berth.velocity_mps
        corv.step()
        corv.step([_cmd(corv, "h", 3, "dock_latch")])
        self.assertTrue(corv.primary_ship.docking.latched)

        acks_r, _ = corv.step([_cmd(corv, "h", 4, "loadout", loadout_id="rocket_pod")])
        self.assertEqual(acks_r[0]["status"], "accepted")
        self.assertEqual(corv.systems.ordnance_family, "rocket")
        self.assertEqual(corv.systems.ordnance_ammo_cap, 16)
        self.assertEqual(corv.systems.ordnance_ammo, 0)

        corv.step([_cmd(corv, "h", 5, "service", action="rearm", params={})])
        for _ in range(95):
            corv.step()
        self.assertEqual(corv.systems.ordnance_ammo, 16)
        snap_rkt = corv.snapshot()
        self.assertEqual(snap_rkt["ordnance_family"], "rocket")
        self.assertEqual(snap_rkt["ordnance_ammo"], 16)

        corv.step([_cmd(corv, "h", 6, "loadout", loadout_id="standard")])
        self.assertEqual(corv.systems.ordnance_family, "")
        self.assertNotIn("ordnance_family", corv.snapshot())

    def test_bastion_12_deg_tracking_gimbal_railgun_vs_fixed_forward_and_recoil(self) -> None:
        # Target at 9.5 deg off +X nose (x=1800, y=301 -> atan2(301, 1800) = 9.49 deg <= 12.0 deg)
        fixed_sim = Simulation("encounter_01", hull_id="bastion_gunship", loadout_id="standard", epoch="s68_fix")
        gimbal_sim = Simulation("encounter_01", hull_id="bastion_gunship", loadout_id="gimbal_rail", epoch="s68_gmb")
        for sim in (fixed_sim, gimbal_sim):
            sim.gravity_sources = []
            ship = sim.primary_ship
            ship.motion.position = (0.0, 0.0, 0.0)
            ship.motion.velocity = (0.0, 0.0, 0.0)
            ship.motion.q = (1.0, 0.0, 0.0, 0.0)
            hostile = next(c for c in sim.contacts if c.get("hostile"))
            hostile["position_m"] = [1800.0, 301.0, 0.0]
            hostile["velocity_mps"] = [0.0, 0.0, 0.0]
            hostile["ai_profile"] = None
            sim.step([_cmd(sim, "h", 1, "claim", seat="helm"), _cmd(sim, "h", 2, "claim", seat="ops")])
            sim.step([_cmd(sim, "h", 3, "ops", action="sensor_mode", params={"mode": "ACTIVE"})])
            sim.step([_cmd(sim, "h", 4, "ops", action="sensor_ping", params={})])

        self.assertFalse(fixed_sim.snapshot()["boresight_aligned"])
        self.assertTrue(gimbal_sim.snapshot()["boresight_aligned"])

        _, ev_fix = fixed_sim.step([_cmd(fixed_sim, "h", 5, "fire")])
        _, ev_gmb = gimbal_sim.step([_cmd(gimbal_sim, "h", 5, "fire")])
        gmb_ev = next(e for e in ev_gmb if e["reason"] == "railgun_fired")
        self.assertGreater(gmb_ev["gimbal_deg"], 8.5)
        self.assertLessEqual(gmb_ev["gimbal_deg"], 12.0)
        # Recoil on gimbaled shot kicks ship along -Y as well as -X
        self.assertLess(gimbal_sim.primary_ship.motion.velocity[0], 0.0)
        self.assertLess(gimbal_sim.primary_ship.motion.velocity[1], -0.005)
        self.assertAlmostEqual(fixed_sim.primary_ship.motion.velocity[1], 0.0, places=6)

        fix_hits, gmb_hits = [], []
        for _ in range(30):
            _, ef = fixed_sim.step()
            _, eg = gimbal_sim.step()
            fix_hits.extend(e for e in ef if e["reason"] == "target_subsystem_hit")
            gmb_hits.extend(e for e in eg if e["reason"] == "target_subsystem_hit")
        self.assertEqual(len(fix_hits), 0)
        self.assertEqual(len(gmb_hits), 1)

        # Outside 12 deg cone (y=600 at x=1800 -> 18.43 deg > 12 deg) reverts to 0 deg fixed nose and misses
        out_sim = Simulation("encounter_01", hull_id="bastion_gunship", loadout_id="gimbal_rail", epoch="s68_out")
        out_sim.gravity_sources = []
        out_sim.primary_ship.motion.position = (0.0, 0.0, 0.0)
        out_sim.primary_ship.motion.velocity = (0.0, 0.0, 0.0)
        out_sim.primary_ship.motion.q = (1.0, 0.0, 0.0, 0.0)
        h_out = next(c for c in out_sim.contacts if c.get("hostile"))
        h_out["position_m"] = [1800.0, 600.0, 0.0]
        h_out["velocity_mps"] = [0.0, 0.0, 0.0]
        h_out["ai_profile"] = None
        out_sim.step([_cmd(out_sim, "h", 1, "claim", seat="helm"), _cmd(out_sim, "h", 2, "claim", seat="ops")])
        out_sim.step([_cmd(out_sim, "h", 3, "ops", action="sensor_mode", params={"mode": "ACTIVE"})])
        self.assertFalse(out_sim.snapshot()["boresight_aligned"])
        _, ev_out = out_sim.step([_cmd(out_sim, "h", 4, "fire")])
        self.assertEqual(next(e for e in ev_out if e["reason"] == "railgun_fired")["gimbal_deg"], 0.0)

    def test_unguided_rockets_blind_fire_pdc_intercept_guided_missiles_and_smart_torp_retarget(self) -> None:
        # 1. Unguided rockets fire with sensors tripped OFFLINE and ignore CM decoy flares
        rkt_sim = Simulation("encounter_01", hull_id="corvette_escort", loadout_id="rocket_pod", epoch="s68_rkt")
        rkt_sim.gravity_sources = []
        rkt_sim.primary_ship.motion.position = (0.0, 0.0, 0.0)
        rkt_sim.primary_ship.motion.velocity = (0.0, 0.0, 0.0)
        rkt_sim.primary_ship.motion.q = (1.0, 0.0, 0.0, 0.0)
        h_rkt = next(c for c in rkt_sim.contacts if c.get("hostile"))
        h_rkt["position_m"] = [900.0, 0.0, 0.0]
        h_rkt["velocity_mps"] = [0.0, 0.0, 0.0]
        h_rkt["ai_profile"] = None
        rkt_sim.countermeasures.append({
            "id": "cm_test", "owner_ship": h_rkt["id"], "faction": "hostile", "hostile": True,
            "position_m": [450.0, 10.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0], "ttl": 300, "active": True,
        })
        rkt_sim.step([
            _cmd(rkt_sim, "h", 1, "claim", seat="engineering"),
            _cmd(rkt_sim, "h", 2, "claim", seat="ops"),
        ])
        rkt_sim.step([_cmd(rkt_sim, "h", 3, "engineering", action="breaker", params={"target": "sensors", "state": "trip"})])
        self.assertFalse(rkt_sim.systems.sensors_online)

        acks_rf, ev_rf = rkt_sim.step([_cmd(rkt_sim, "h", 4, "shipos", line="rocket")])
        self.assertEqual(acks_rf[0]["status"], "accepted")
        self.assertTrue(any(e["reason"] == "rocket_fired" for e in ev_rf))
        self.assertIn("rocket", rkt_sim.snapshot()["projectile_kinds"])
        rkt_hits = []
        for _ in range(80):
            _, evs = rkt_sim.step()
            self.assertFalse(any(e["reason"] == "cm_spoof" for e in evs))
            rkt_hits.extend(e for e in evs if e["reason"] == "target_subsystem_hit")
        self.assertEqual(len(rkt_hits), 1)

        # 2. Hostile unguided rocket can be intercepted by 40mm PDCs in DEFEND_POINT
        pvp = Simulation("skirmish_pvp_01", epoch="s68_pdc_rkt")
        s_a, s_b = list(pvp.ships.values())[:2]
        s_a.apply_drydock_loadout("rocket_pod", require_docked=False)
        s_a.systems.ordnance_ammo = 8
        s_a.motion.position = (0.0, 0.0, 0.0)
        s_a.motion.velocity = (0.0, 0.0, 0.0)
        s_a.motion.q = (1.0, 0.0, 0.0, 0.0)
        s_b.motion.position = (1200.0, 0.0, 80.0)  # Dorsal arc of s_b
        s_b.motion.velocity = (0.0, 0.0, 0.0)
        s_b.motion.q = (1.0, 0.0, 0.0, 0.0)
        s_b.policy.policy = "DEFEND_POINT"
        s_b.pdc.set_mode("INTERCEPT")
        pvp.step([
            _cmd(pvp, "pa", 1, "select_ship", ship_id=s_a.ship_id),
        ])
        pvp.step([_cmd(pvp, "pa", 2, "claim", seat="ops")])
        pvp.step([_cmd(pvp, "pa", 3, "ops", action="launch_ordnance", params={})])
        pdc_int = []
        for _ in range(95):
            _, evs = pvp.step()
            pdc_int.extend(e for e in evs if e["reason"] == "pd_intercept")
        self.assertGreaterEqual(len(pdc_int), 1)

        # 3. Guided missile vs Smart retargeting torpedo against CM flare at 240 m + mid-flight retarget
        msl_sim = Simulation("sector_sandbox_v2", hull_id="corvette_escort", loadout_id="guided_missile_rack", seed=330, epoch="s68_msl")
        smt_sim = Simulation("sector_sandbox_v2", hull_id="corvette_escort", loadout_id="smart_torp_bay", seed=330, epoch="s68_smt")
        for sim in (msl_sim, smt_sim):
            sim.gravity_sources = []
            sim.primary_ship.motion.position = (0.0, 0.0, 0.0)
            sim.primary_ship.motion.velocity = (0.0, 0.0, 0.0)
            sim.primary_ship.motion.q = (1.0, 0.0, 0.0, 0.0)
            r1 = sim._find_contact("raider_patrol_01")
            r2 = sim._find_contact("syndicate_corsair_02")
            r1["position_m"] = [1600.0, 0.0, 0.0]
            r1["velocity_mps"] = [0.0, 0.0, 0.0]
            r1["ai_profile"] = None
            r1["pd_ammo"] = 0
            r2["position_m"] = [2400.0, 450.0, 0.0]
            r2["velocity_mps"] = [0.0, 0.0, 0.0]
            r2["ai_profile"] = None
            r2["pd_ammo"] = 0
            # Off-axis CM flare at y=240 m (> 110 m smart gate, <= 420 m standard guided gate)
            sim.countermeasures.append({
                "id": "cm_offaxis", "owner_ship": "raider_patrol_01", "faction": "hostile", "hostile": True,
                "position_m": [900.0, 240.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0], "ttl": 500, "active": True,
            })
            sim.step([_cmd(sim, "h", 1, "claim", seat="ops")])
            sim.step([_cmd(sim, "h", 2, "ops", action="sensor_mode", params={"mode": "ACTIVE"})])

        acks_m, ev_m = msl_sim.step([_cmd(msl_sim, "h", 3, "shipos", line="missile raider_patrol_01")])
        self.assertEqual(acks_m[0]["status"], "accepted")
        self.assertTrue(any(e["reason"] == "missile_launched" for e in ev_m))
        msl_spoofed = False
        for _ in range(180):
            _, evs = msl_sim.step()
            if any(e["reason"] == "cm_spoof" for e in evs):
                msl_spoofed = True
                break
        self.assertTrue(msl_spoofed)

        acks_s, ev_s = smt_sim.step([_cmd(smt_sim, "h", 3, "shipos", line="torpedo raider_patrol_01")])
        self.assertEqual(acks_s[0]["status"], "accepted")
        self.assertEqual(next(e for e in ev_s if e["reason"] == "torpedo_launched")["variant"], "smart")
        # Step past the 240 m off-axis flare (unspoofed!), then neutralize raider_patrol_01 mid-flight -> retargets syndicate_corsair_02!
        for _ in range(120):
            _, evs = smt_sim.step()
            self.assertFalse(any(e["reason"] == "cm_spoof" for e in evs))
        r1_smt = smt_sim._find_contact("raider_patrol_01")
        for node in r1_smt["subsystems"].nodes.values():
            node.health = 0.0
            node.status = "DESTROYED"
        r1_smt["hostile"] = False

        retarget_evs, r2_hits = [], []
        for _ in range(360):
            _, evs = smt_sim.step()
            retarget_evs.extend(e for e in evs if e["reason"] == "smart_ordnance_retargeted")
            r2_hits.extend(
                e for e in evs
                if e["reason"] == "target_subsystem_hit" and e.get("target_id") == "syndicate_corsair_02"
            )
            if r2_hits:
                break
        self.assertEqual(len(retarget_evs), 1)
        self.assertEqual(retarget_evs[0]["from_target_id"], "raider_patrol_01")
        self.assertEqual(retarget_evs[0]["target_id"], "syndicate_corsair_02")
        self.assertGreaterEqual(len(r2_hits), 1)

    def test_live_sandbox_winch_spooling_wrong_berth_rejection_collar_receipt_replenish_and_replay(self) -> None:
        # 1. Honest unmutated multi-client TCP FlightServer winch spooling + momentum conservation + bit-exact replay()
        with tempfile.TemporaryDirectory() as tmp:
            trace_path = f"{tmp}/s68_winch_trace.jsonl"
            tcp_sim = Simulation("rescue_01", hull_id="heavy_tug", epoch="s68_tet", solo_mode=False)
            with open(trace_path, "w", encoding="utf-8") as trace_f:
                with contextlib.ExitStack() as stack:
                    server = stack.enter_context(FlightServer(tcp_sim, trace=trace_f))
                    h_sock = stack.enter_context(socket.create_connection(server.address, timeout=2.0))
                    e_sock = stack.enter_context(socket.create_connection(server.address, timeout=2.0))
                    h_sock.setblocking(False)
                    e_sock.setblocking(False)
                    server._poll(0.05)
                    peer_ids = list(server.peers)
                    sessions = {h_sock: peer_ids[0], e_sock: peer_ids[1]}
                    bufs = {h_sock: LineBuffer(), e_sock: LineBuffer()}
                    seqs = {h_sock: 0, e_sock: 0}
                    clock = [time.monotonic()]

                    def drain():
                        server._poll(0.0)
                        acks_out = []
                        for sck in (h_sock, e_sock):
                            while True:
                                try:
                                    chunk = sck.recv(65536)
                                    if not chunk:
                                        break
                                    for rec, _ in bufs[sck].feed(chunk):
                                        if rec.get("type") == "ack":
                                            acks_out.append(rec)
                                except BlockingIOError:
                                    break
                        return acks_out

                    def step_idle():
                        clock[0] += 1.0 / 60.0
                        res = server._advance(clock[0], 0.0)
                        drain()
                        return res

                    def send(sck, kind, **fields):
                        seqs[sck] += 1
                        msg = {
                            "v": VERSION_V2,
                            "type": kind,
                            "epoch": tcp_sim.epoch,
                            "session": sessions[sck],
                            "seq": seqs[sck],
                            "seen_tick": tcp_sim.tick,
                            **fields,
                        }
                        if kind in ("input", "arm"):
                            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
                        sck.sendall((json.dumps(msg) + "\n").encode("utf-8"))
                        clock[0] += 1.0 / 60.0
                        server._poll(0.01)
                        server._advance(clock[0], 0.0)
                        return drain()

                    send(h_sock, "claim", seat="helm")
                    send(e_sock, "claim", seat="engineering")
                    send(h_sock, "input")
                    send(h_sock, "arm")
                    send(h_sock, "assist", mode="GOTO_TARGET", target_id="strander_01")
                    braking_started = False
                    for _ in range(6000):
                        step_idle()
                        s = tcp_sim.snapshot()
                        if not braking_started and s["range_m"] <= 21.0:
                            send(h_sock, "assist", mode="KILL_VELOCITY", target_id="strander_01")
                            braking_started = True
                            s = tcp_sim.snapshot()
                        if 10.0 <= s["range_m"] <= 21.0 and s["speed_mps"] <= 0.45:
                            break
                    self.assertGreaterEqual(tcp_sim.snapshot()["range_m"], 10.0)
                    self.assertLessEqual(tcp_sim.snapshot()["range_m"], 21.0)
                    send(h_sock, "cut")
                    self.assertEqual(send(h_sock, "tether", action="attach", target_id="strander_01")[0]["status"], "accepted")
                    self.assertEqual(tcp_sim.primary_ship.tether.state, "ATTACHED")

                    strander = tcp_sim._find_contact("strander_01")
                    rest0 = tcp_sim.primary_ship.tether.rest_length_m
                    p0 = add(
                        scale(tcp_sim.primary_ship.motion.velocity, tcp_sim.primary_ship.systems.mass_kg),
                        scale(tuple(strander["velocity_mps"]), float(strander["mass_kg"])),
                    )
                    self.assertEqual(send(e_sock, "engineering", action="winch_spool", params={"mode": "reel"})[0]["status"], "accepted")
                    self.assertEqual(tcp_sim.snapshot()["tether_spool"], "REEL")
                    for _ in range(120):
                        step_idle()
                    self.assertLess(tcp_sim.primary_ship.tether.rest_length_m, rest0 - 0.9)
                    self.assertGreater(tcp_sim.primary_ship.tether.peak_tension_n, 2.0)
                    p1 = add(
                        scale(tcp_sim.primary_ship.motion.velocity, tcp_sim.primary_ship.systems.mass_kg),
                        scale(tuple(strander["velocity_mps"]), float(strander["mass_kg"])),
                    )
                    # Total two-body linear momentum conserved during coasting winch reel-in!
                    self.assertLess(norm(add(p1, scale(p0, -1.0))), 1e-4)
                    self.assertEqual(send(e_sock, "tether", action="hold", target_id=None)[0]["status"], "accepted")
                    self.assertEqual(tcp_sim.snapshot()["tether_spool"], "HOLD")

            matched_ticks = replay(trace_path)
            self.assertGreater(matched_ticks, 120)

        # 2. Living Belt Sandbox (sector_sandbox_v2): grapple -> wrong-berth rejection -> checkpoint -> booked collar receipt & replenish
        sim = Simulation("sector_sandbox_v2", hull_id="heavy_tug", seed=330, solo_mode=False, epoch="s68_sb")
        salvage_c = next(c for c in sim.snapshot()["contracts"].values() if c["kind"] == "gravity_salvage")
        cid = salvage_c["id"]
        booked_berth_id = salvage_c["dest_berth"]
        wrong_berth_id = next(b for b in sim.primary_ship.sector.berth_ids if b != booked_berth_id)
        booked_berth = sim._find_contact(booked_berth_id)
        wrong_berth = sim._find_contact(wrong_berth_id)
        wreck = sim._find_contact(salvage_c["target_id"])

        sim.step([
            _cmd(sim, "h", 1, "claim", seat="helm"),
            _cmd(sim, "e", 1, "claim", seat="engineering"),
            _cmd(sim, "o", 1, "claim", seat="ops"),
        ])
        self.assertEqual(sim.step([_cmd(sim, "h", 2, "contract", contract_id=cid)])[0][0]["status"], "accepted")

        # Approach wreck, attach tether, and reel winch in
        sim.primary_ship.motion.position = add(tuple(wreck["position_m"]), (-18.0, 0.0, 0.0))
        sim.primary_ship.motion.velocity = tuple(wreck["velocity_mps"])
        self.assertEqual(sim.step([_cmd(sim, "h", 3, "tether", action="attach", target_id=wreck["id"])])[0][0]["status"], "accepted")
        self.assertEqual(sim.step([_cmd(sim, "e", 2, "tether", action="reel", target_id=None)])[0][0]["status"], "accepted")
        for _ in range(90):
            sim.step()
        self.assertGreater(sim.primary_ship.tether.peak_tension_n, 2.0)

        # Continuous mid-tow checkpoint round-trip preserves tether spool & peak tension
        mid_ckpt = sim.export_checkpoint(continuous=True)
        mid_restored = Simulation.from_checkpoint(mid_ckpt, solo_mode=False, epoch="s68_mid")
        self.assertEqual(mid_restored.primary_ship.tether.state, "ATTACHED")
        self.assertEqual(mid_restored.primary_ship.tether.spool_mode, "REEL")
        self.assertAlmostEqual(mid_restored.primary_ship.tether.rest_length_m, sim.primary_ship.tether.rest_length_m, places=6)
        self.assertAlmostEqual(mid_restored.primary_ship.tether.peak_tension_n, sim.primary_ship.tether.peak_tension_n, places=6)

        # Wrong-berth collar rejection preserves ship custody & posts shared alert naming custodian + booked berth
        wreck["position_m"] = list(add(tuple(wrong_berth["position_m"]), (60.0, 0.0, 0.0)))
        wreck["velocity_mps"] = [0.0, 0.0, 0.0]
        sim.primary_ship.motion.position = add(tuple(wreck["position_m"]), (-12.0, 0.0, 0.0))
        sim.primary_ship.motion.velocity = (0.0, 0.0, 0.0)
        _, rej_evs = sim.step()
        self.assertTrue(any(e["reason"] == "salvage_transfer_rejected" for e in rej_evs))
        rej_alert = next(a for a in sim.primary_ship.alerts if a["code"] == "wrong_receiving_berth")
        self.assertIn(wrong_berth_id, rej_alert["text"])
        self.assertIn(booked_berth_id, rej_alert["text"])
        self.assertIn(sim.primary_ship.ship_id, rej_alert["text"])
        self.assertEqual(sim.primary_ship.sector.active_contract_id, cid)
        self.assertEqual(sim.primary_ship.sector.credits, 0)

        # Explicit Ops deliver_salvage at wrong berth also denies with wrong_receiving_berth
        acks_dlv_bad, _ = sim.step([_cmd(sim, "o", 2, "ops", action="deliver_salvage", params={})])
        self.assertEqual(acks_dlv_bad[0]["status"], "denied")
        self.assertEqual(acks_dlv_bad[0]["reason"], "wrong_receiving_berth")

        # Deliver towed wreck into booked receiving collar -> cargo_received receipt, single credit + rep payout, fresh wreck spawned!
        old_wreck_id = wreck["id"]
        faction = salvage_c["faction"]
        rep_before = int(sim.narrative.reputation.get(faction, 0))
        wreck["position_m"] = list(add(tuple(booked_berth["position_m"]), (75.0, 0.0, 0.0)))
        wreck["velocity_mps"] = [0.4, 0.0, 0.0]
        sim.primary_ship.motion.position = add(tuple(wreck["position_m"]), (-12.0, 0.0, 0.0))
        sim.primary_ship.motion.velocity = (0.0, 0.0, 0.0)
        _, ok_evs = sim.step()
        self.assertTrue(any(e["reason"] == "cargo_received" for e in ok_evs))
        self.assertTrue(any(e["reason"] == "contract_completed" for e in ok_evs))
        snap_done = sim.snapshot()
        self.assertEqual(snap_done["tether_state"], "FREE")
        self.assertEqual(snap_done["credits"], int(salvage_c["reward_credits"]))
        self.assertEqual(int(sim.narrative.reputation.get(faction, 0)), rep_before + 5)
        rcp = snap_done["salvage_receipt"]
        self.assertEqual(rcp["custodian"], booked_berth_id)
        self.assertEqual(rcp["target_id"], old_wreck_id)
        self.assertGreater(rcp["peak_load_n"], 2.0)
        self.assertIsNone(sim._find_contact(old_wreck_id))
        self.assertIsNotNone(sim._find_contact("salvage_pod_01"))

        # Post-delivery checkpoint preserves receipt, archived old wreck removal, and newly spawned salvage_pod_01
        post_ckpt = sim.export_checkpoint(continuous=True)
        post_restored = Simulation.from_checkpoint(post_ckpt, solo_mode=False, epoch="s68_post")
        self.assertIsNone(post_restored._find_contact(old_wreck_id))
        self.assertIsNotNone(post_restored._find_contact("salvage_pod_01"))
        self.assertEqual(post_restored.snapshot()["salvage_receipt"]["custodian"], booked_berth_id)


if __name__ == "__main__":
    unittest.main()
