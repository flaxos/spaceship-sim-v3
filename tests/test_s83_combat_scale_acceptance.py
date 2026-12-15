"""Sprint 83 (ADR-077) Acceptance Tests: 1:1 Scenario Clearances, Directional Tracers, Wire v=3 & Proof Gates."""
from __future__ import annotations

import glob
import json
import math
from pathlib import Path
import socket
import time
import unittest

from flight_lab.scale_registry import all_hull_geometries
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V3, LineBuffer, apply_v3_frame, send_frame


def _cmd(sim: Simulation, session: str, seq: int, rtype: str, **fields) -> tuple[str, dict]:
    return session, {"v": 2, "type": rtype, "epoch": sim.epoch, "session": session, "seq": seq, "seen_tick": sim.tick, **fields}


class Sprint83CombatScaleAcceptanceTests(unittest.TestCase):
    def test_zero_ship_to_ship_1to1_mesh_overlap_across_all_scenarios(self) -> None:
        hulls = all_hull_geometries()
        manifests = sorted(glob.glob("flight_lab/scenarios/manifests/*.json"))
        self.assertGreaterEqual(len(manifests), 20)
        for mpath in manifests:
            data = json.loads(Path(mpath).read_text(encoding="utf-8"))
            ships = data.get("ships") or ([data["ship"]] if "ship" in data else [])
            for i in range(len(ships)):
                for j in range(i + 1, len(ships)):
                    a, b = ships[i], ships[j]
                    da = hulls[a.get("hull_id", "lab_courier")]["dimensions_m"]
                    db = hulls[b.get("hull_id", "lab_courier")]["dimensions_m"]
                    dx = abs(a["position_m"][0] - b["position_m"][0])
                    dy = abs(a["position_m"][1] - b["position_m"][1])
                    dz = abs(a["position_m"][2] - b["position_m"][2])
                    # AABB separation ensures hulls sit clear wingtip-to-wingtip or bow-to-stern
                    overlap = (
                        dx < 0.5 * (da[0] + db[0])
                        and dy < 0.5 * (da[1] + db[1])
                        and dz < 0.5 * (da[2] + db[2])
                    )
                    self.assertFalse(
                        overlap,
                        f"1:1 ship hull overlap in {data['scenario_id']}: {a.get('id')} vs {b.get('id')} (dx={dx}, dy={dy}, dz={dz})",
                    )

        # Explicitly verify campaign_m07 & campaign_m13 place 58 m Tug abeam 46 m Corvette inside 35 m tether range
        for cid in ("campaign_m07", "campaign_m13"):
            cd = json.loads(Path(f"flight_lab/scenarios/manifests/{cid}.json").read_text(encoding="utf-8"))
            by_id = {s["id"]: s for s in cd["ships"]}
            p_r = by_id["rocinante"]["position_m"]
            p_t = by_id["mule_tug"]["position_m"]
            dist = math.dist(p_r, p_t)
            self.assertLessEqual(dist, 35.0, f"{cid} mule_tug must stay inside 35 m tether range (got {dist:.2f} m)")
            self.assertGreaterEqual(abs(p_r[1] - p_t[1]), 16.0, f"{cid} mule_tug must clear rocinante beam (got dy={abs(p_r[1]-p_t[1])})")

    def test_pdc_muzzle_clearance_directional_vectors_and_idle_wire_budget(self) -> None:
        # 1. Idle sector_sandbox_v2 must remain <= 15,000 B (omitting projectile_dirs/salvo_dirs when empty)
        sb = Simulation("sector_sandbox_v2", seed=33, epoch="s83_sb", solo_mode=True)
        sb_snap = sb.snapshot()
        self.assertNotIn("projectile_dirs", sb_snap)
        self.assertNotIn("salvo_dirs", sb_snap)
        self.assertLessEqual(len(send_frame(sb_snap)), 15000)

        # 2. Active knife_fight_01 emits normalized projectile_dirs/salvo_dirs and spawns PDC tracers clear of 46 m hull
        kf = Simulation("knife_fight_01", seed=83, epoch="s83_kf", solo_mode=True)
        kf.step([
            _cmd(kf, "pilot", 1, "claim", seat="helm"),
            _cmd(kf, "pilot", 2, "claim", seat="ops"),
        ])
        kf.step([
            _cmd(kf, "pilot", 3, "ops", action="designate", params={"target_id": "corsair_raider"}),
            _cmd(kf, "pilot", 4, "ops", action="set_policy", params={"policy": "ENGAGE_AUTHORIZED", "target_id": "corsair_raider"}),
        ])
        for _ in range(70):
            kf.step()
            if kf.primary_ship.fc_state == "LOCKED":
                break
        self.assertEqual(kf.primary_ship.fc_state, "LOCKED")
        kf.step([
            _cmd(kf, "pilot", 5, "ops", action="fire_forward", params={}),
            _cmd(kf, "pilot", 6, "ops", action="pdc_burst", params={"mode": "strafe", "target_id": "corsair_raider"}),
            _cmd(kf, "pilot", 7, "ops", action="launch_salvo", params={"count": 2, "target_id": "corsair_raider"}),
        ])
        snap = kf.snapshot()
        self.assertTrue(snap.get("projectiles"))
        self.assertEqual(len(snap.get("projectile_dirs", [])), len(snap["projectiles"]))
        for d in snap["projectile_dirs"]:
            self.assertAlmostEqual(math.sqrt(sum(x * x for x in d)), 1.0, places=2)
        self.assertTrue(snap.get("salvos"))
        self.assertEqual(len(snap.get("salvo_dirs", [])), len(snap["salvos"]))
        for sd in snap["salvo_dirs"]:
            self.assertAlmostEqual(math.sqrt(sum(x * x for x in sd)), 1.0, places=2)

        # PDC manual burst on bastion_gunship (108 m) spawns purely visual tracers well outside nose/hull
        for p in kf.projectiles:
            if p.get("owner_ship") == "vanguard" and p.get("kind") == "pdc_tracer":
                d_spawn = math.dist(p["position_m"], kf.primary_ship.motion.position)
                self.assertGreaterEqual(d_spawn, 18.0)

        # Wire v=3 lossless delta encode/decode across combat -> idle transition (including __del__ removal)
        with FlightServer(kf, port=0, wire_version=VERSION_V3) as srv:
            sock = socket.create_connection(("127.0.0.1", srv.address[1]), timeout=5.0)
            sock.settimeout(1.0)
            buf = LineBuffer()
            try:
                srv._poll(0.05)
                frames = []
                while len(frames) < 2:
                    srv._poll(0.02)
                    data = sock.recv(32768)
                    if data:
                        frames.extend(rec for rec, _ in buf.feed(data))
                hello, key0 = frames[0], frames[1]
                cur = apply_v3_frame(None, key0, hello["static_meta"])
                self.assertIn("projectile_dirs", cur)
                # Clear combat objects and step so server sends __del__ for projectile_dirs/salvo_dirs
                kf.projectiles.clear()
                kf.outbound_salvos.clear()
                for s in kf.ships.values():
                    s.salvos.clear()
                    s.salvo_queue.clear()
                    s.policy.policy = "SILENT_COAST"
                    s.pdc.mode = "HOLD"
                for _ in range(3):
                    srv._advance(time.monotonic() + 1.0, 0.0)
                    srv._poll(0.02)
                for _ in range(5):
                    try:
                        data = sock.recv(32768)
                    except TimeoutError:
                        break
                    if data:
                        for rec, _ in buf.feed(data):
                            if rec.get("type") in ("snapshot", "snapshot_delta"):
                                cur = apply_v3_frame(cur, rec, hello["static_meta"])
                self.assertNotIn("projectile_dirs", cur)
                self.assertNotIn("salvo_dirs", cur)
            finally:
                sock.close()

    def test_knife_fight_01_skirmish_closes_inside_pdc_range(self) -> None:
        sim = Simulation("knife_fight_01", seed=83, epoch="s83_range", solo_mode=True)
        for _ in range(1800):  # 30s simulated flight
            sim.step()
        raider = sim._find_contact("corsair_raider") or sim.ships.get("corsair_raider")
        skiff = sim._find_contact("jackal_skiff") or sim.ships.get("jackal_skiff")
        self.assertIsNotNone(raider)
        self.assertIsNotNone(skiff)
        r_pos = raider.motion.position if hasattr(raider, "motion") else raider["position_m"]
        s_pos = skiff.motion.position if hasattr(skiff, "motion") else skiff["position_m"]
        d_raider = math.dist(sim.primary_ship.motion.position, r_pos)
        d_skiff = math.dist(sim.primary_ship.motion.position, s_pos)
        # Tuned standoff puts skirmishers within optical-zoom / PDC close action range (~1 km - 2.6 km)
        self.assertLess(min(d_raider, d_skiff), 2600.0)


if __name__ == "__main__":
    unittest.main()
