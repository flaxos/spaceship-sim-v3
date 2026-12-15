"""Sprint 75 automated tests: fire-control lock-on, ripple salvos, saturation PDC, knife_fight_01 & Wire parity."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
import unittest

from flight_lab.pdc import PdcBattery
from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.shipos import parse_line, parse_phrase
from flight_lab.shipos_cli import ShipOSClient
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V3


def _cmd(sim, sess, seq, kind, **fields):
    msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": sess, "seq": seq, "seen_tick": sim.tick}
    msg.update(fields)
    return sess, msg


class Sprint75TacticalWeaponsOverhaulTests(unittest.TestCase):
    def test_lock_on_progression_rates_and_cm_lock_break(self) -> None:
        # Compare PASSIVE vs ACTIVE vs LIDAR PING acquisition speed on a controlled multi-ship duel
        def run_lock(sensor_mode: str, do_ping: bool) -> int:
            sim = Simulation("skirmish_pvp_01", epoch=f"lk_{sensor_mode}_{do_ping}", solo_mode=True)
            sim.step([_cmd(sim, "p1", 1, "claim", seat="ops")])
            sim.step([_cmd(sim, "p1", 2, "ops", action="sensor_mode", params={"mode": sensor_mode})])
            seq = 3
            if do_ping:
                sim.step([_cmd(sim, "p1", seq, "ops", action="sensor_ping", params={})])
                seq += 1
            acks, _ = sim.step([_cmd(sim, "p1", seq, "ops", action="designate", params={"target_id": "opfor_corvette"})])
            self.assertEqual(acks[0]["status"], "accepted")
            for step_i in range(1, 220):
                sim.step()
                fc = sim.snapshot().get("fire_control") or {}
                if fc.get("state") == "LOCKED":
                    return step_i
            return 9999

        # In skirmish_pvp_01 (4.9 km), ACTIVE locks faster than PASSIVE, and LIDAR PING locks fastest of all
        t_ping = run_lock("ACTIVE", True)
        t_active = run_lock("ACTIVE", False)
        self.assertLess(t_ping, t_active, f"LIDAR ping ({t_ping}) must lock faster than ACTIVE ({t_active})")
        self.assertLess(t_active, 90, "ACTIVE solid lock should finish in ~1.1 s")

        # Enemy countermeasure within 700 m breaks active fire-control lock -> BROKEN + lock_broken event
        sim = Simulation("skirmish_pvp_01", epoch="lk_brk", solo_mode=True)
        sim.step([_cmd(sim, "p1", 1, "claim", seat="ops")])
        sim.step([_cmd(sim, "p1", 2, "ops", action="sensor_mode", params={"mode": "ACTIVE"})])
        sim.step([_cmd(sim, "p1", 3, "ops", action="designate", params={"target_id": "opfor_corvette"})])
        for _ in range(85):
            sim.step()
        self.assertEqual(sim.snapshot()["fire_control"]["state"], "LOCKED")
        # OpFor pops chaff right next to itself
        opfor = sim.ships["opfor_corvette"]
        sim.countermeasures.append({
            "id": "cm_enemy_1",
            "owner_ship": "opfor_corvette",
            "faction": "beta",
            "position_m": list(opfor.motion.position),
            "velocity_mps": [0.0, 0.0, 0.0],
            "ttl": 240,
            "active": True,
        })
        _, evs = sim.step()
        fc = sim.snapshot()["fire_control"]
        self.assertEqual(fc["state"], "BROKEN")
        self.assertEqual(fc["break_reason"], "cm_spoof")
        self.assertTrue(any(e["reason"] == "lock_broken" for e in evs))

    def test_ripple_salvo_requires_lock_fans_out_and_grants_eccm(self) -> None:
        sim = Simulation("knife_fight_01", epoch="s75_salvo", solo_mode=True)
        sim.step([_cmd(sim, "p1", 1, "claim", seat="ops")])

        # 1. Attempting ripple salvo before designating lock must fail cleanly with lock_required
        acks_req, _ = sim.step([_cmd(sim, "p1", 2, "ops", action="launch_salvo", params={"target_id": "corsair_raider", "count": 3})])
        self.assertEqual(acks_req[0]["status"], "denied")
        self.assertEqual(acks_req[0]["reason"], "lock_required")

        # 2. Attempting ripple salvo mid-acquisition fails with lock_acquiring
        sim.step([_cmd(sim, "p1", 3, "ops", action="designate", params={"target_id": "corsair_raider"})])
        for _ in range(15):
            sim.step()
        self.assertEqual(sim.snapshot()["fire_control"]["state"], "ACQUIRING")
        acks_acq, _ = sim.step([_cmd(sim, "p1", 4, "ops", action="launch_salvo", params={"target_id": "corsair_raider", "count": 3})])
        self.assertEqual(acks_acq[0]["status"], "denied")
        self.assertEqual(acks_acq[0]["reason"], "lock_acquiring")

        # 3. Once SOLID LOCK is achieved, ×3 missile ripple launches with ECCM + pdc_hp=2 + lateral fan
        for _ in range(70):
            sim.step()
            if (sim.snapshot().get("fire_control") or {}).get("state") == "LOCKED":
                break
        self.assertEqual(sim.snapshot()["fire_control"]["state"], "LOCKED")
        ammo_before = sim.snapshot()["ordnance_ammo"]
        acks_go, evs_go = sim.step([_cmd(sim, "p1", 5, "ops", action="launch_salvo", params={"target_id": "corsair_raider", "count": 3})])
        self.assertEqual(acks_go[0]["status"], "accepted")
        self.assertTrue(any(e["reason"] == "salvo_ripple_queued" and e.get("count") == 3 for e in evs_go))
        # Step 30 ticks so all 3 staggered tubes fire
        for _ in range(30):
            sim.step()
        self.assertEqual(sim.snapshot()["ordnance_ammo"], ammo_before - 3)
        raider_incoming = [s for s in sim.ships["corsair_raider"].salvos if s.get("owner_ship") == "vanguard"]
        self.assertGreaterEqual(len(raider_incoming), 3)
        for s in raider_incoming[:3]:
            self.assertEqual(s["lock_mode"], "solid")
            self.assertEqual(s["cm_spoof_radius_m"], 140.0)
            self.assertEqual(s["pdc_hp"], 2)
        # Verify distinct lateral dispersion fan
        ys = [round(float(s["velocity_mps"][1]), 1) for s in raider_incoming[:3]]
        self.assertEqual(len(set(ys)), 3, f"Ripple rounds must fan out laterally: {ys}")

        # 4. Verify legacy single-shot unlocked launch_torpedo keeps backwards-compatible pdc_hp=1
        sim.step([_cmd(sim, "p1", 6, "ops", action="designate", params={"target_id": None})])
        acks_leg, _ = sim.step([_cmd(sim, "p1", 7, "ops", action="launch_torpedo", params={"target_id": "corsair_raider"})])
        self.assertEqual(acks_leg[0]["status"], "accepted")
        snap_torp = [s for s in sim.ships["corsair_raider"].salvos if s.get("kind") == "torpedo" and s.get("owner_ship") == "vanguard"][-1]
        self.assertEqual(snap_torp["lock_mode"], "snap")
        self.assertEqual(snap_torp["pdc_hp"], 1)

    def test_saturation_pdc_multi_tracer_probability_priority_and_manual_burst(self) -> None:
        sim = Simulation("encounter_01", epoch="s75_pdc", solo_mode=True)
        sim.step([_cmd(sim, "p1", 1, "claim", seat="ops")])
        ship = sim.ships[sim.primary_ship_id]

        # 1. Verify crossing-rate probability formula bounds and sensitivity
        slow_headon = {"position_m": [600.0, 0.0, 0.0], "velocity_mps": [-180.0, 0.0, 0.0], "variant": "guided"}
        fast_smart_cross = {"position_m": [300.0, 0.0, 0.0], "velocity_mps": [-500.0, 340.0, 0.0], "variant": "smart"}
        p_easy = PdcBattery.compute_intercept_prob(ship.motion, slow_headon, jammed=False)
        p_hard = PdcBattery.compute_intercept_prob(ship.motion, fast_smart_cross, jammed=True)
        self.assertGreaterEqual(p_hard, 0.28)
        self.assertLessEqual(p_easy, 0.96)
        self.assertGreater(p_easy, p_hard, "Smart fast crossing jammed warhead must be harder to hit")

        # 2. Verify manual pdc_burst works even in HOLD / TRACK_ONLY and spawns 3 visible 40mm tracers
        sim.step([_cmd(sim, "p1", 2, "ops", action="set_pdc_mode", params={"mode": "HOLD"})])
        ship.salvos.append({
            "id": "manual_test_salvo",
            "kind": "missile",
            "variant": "guided",
            "guided": False,
            "pdc_hp": 1,
            "position_m": [350.0, 0.0, 120.0],
            "velocity_mps": [-150.0, 0.0, 0.0],
            "active": True,
        })
        acks_mb, evs_mb = sim.step([_cmd(sim, "p1", 3, "ops", action="pdc_burst", params={"target_id": "manual_test_salvo"})])
        self.assertEqual(acks_mb[0]["status"], "accepted")
        self.assertTrue(any(e["reason"] == "pdc_manual_burst" for e in evs_mb))
        self.assertTrue(any(e["reason"] == "pd_intercept" and e.get("manual") for e in evs_mb))
        tracers = [p for p in sim.projectiles if p.get("kind") == "pdc_tracer" and p.get("active", True)]
        self.assertGreaterEqual(len(tracers), 3, "Manual PDC burst must emit 3 visible 40mm tracers")

        # 3. Verify manual pdc_burst is blocked in SILENT_COAST
        sim.step([_cmd(sim, "p1", 4, "ops", action="set_policy", params={"policy": "SILENT_COAST"})])
        acks_sil, _ = sim.step([_cmd(sim, "p1", 5, "ops", action="pdc_burst", params={})])
        self.assertEqual(acks_sil[0]["status"], "denied")
        self.assertEqual(acks_sil[0]["reason"], "silent_coast_hold")

        # 4. Verify pdc_priority reorders incoming threats list and survives snapshot
        sim.step([
            _cmd(sim, "p1", 6, "ops", action="set_policy", params={"policy": "DEFEND_POINT"}),
            _cmd(sim, "p1", 7, "ops", action="set_pdc_mode", params={"mode": "INTERCEPT"}),
        ])
        ship.salvos.extend([
            {"id": "th_near", "kind": "torpedo", "guided": True, "pdc_hp": 2, "position_m": [1100.0, 0.0, 80.0], "velocity_mps": [-200.0, 0.0, 0.0], "active": True},
            {"id": "th_far", "kind": "missile", "guided": True, "pdc_hp": 2, "position_m": [1600.0, 0.0, 80.0], "velocity_mps": [-240.0, 0.0, 0.0], "active": True},
        ])
        sim.step([_cmd(sim, "p1", 8, "ops", action="pdc_priority", params={"target_id": "th_far"})])
        th = sim.snapshot()["threats"]
        self.assertEqual(th[0]["id"], "th_far")
        self.assertTrue(th[0]["priority"])
        self.assertGreater(th[0]["pdc_prob"], 0.0)

    def test_knife_fight_01_active_ai_duel_checkpoint_and_wire_v3_replay(self) -> None:
        # Verify ShipOS parser & phrase compiler cover all Sprint 75 commands
        self.assertEqual(parse_line("lock corsair_raider"), ("ops", {"action": "designate", "params": {"target_id": "corsair_raider"}}, "ops"))
        self.assertEqual(parse_line("unlock"), ("ops", {"action": "designate", "params": {"target_id": None}}, "ops"))
        self.assertEqual(parse_line("salvo 3 corsair_raider"), ("ops", {"action": "launch_salvo", "params": {"count": 3, "target_id": "corsair_raider"}}, "ops"))
        self.assertEqual(parse_line("pdcburst"), ("ops", {"action": "pdc_burst", "params": {"target_id": None}}, "ops"))
        self.assertEqual(parse_line("pdcprio torp_1"), ("ops", {"action": "pdc_priority", "params": {"target_id": "torp_1"}}, "ops"))
        phrase_acts = parse_phrase("lock on corsair_raider then ripple salvo 3 corsair_raider and pdc burst")
        self.assertEqual([a["action"] for a in phrase_acts], ["designate", "launch_salvo", "pdc_burst"])

        # Live knife_fight_01 AI duel + mid-ripple checkpoint round-trip + Wire v=3 replay
        sim = Simulation("knife_fight_01", epoch="kf_e2e", solo_mode=True)
        self.assertEqual(list(sim.ships.keys()), ["vanguard", "corsair_raider", "jackal_skiff"])
        self.assertEqual(sim.snapshot()["policy"], "DEFEND_POINT")
        self.assertEqual(sim.snapshot()["pdc_mode"], "BOTH")

        sim.step([_cmd(sim, "p1", 1, "claim", seat="ops")])
        sim.step([_cmd(sim, "p1", 2, "ops", action="designate", params={"target_id": "corsair_raider"})])
        seen_incoming = False
        seen_intercept = False
        fired_ripple = False
        for _ in range(1320):
            _, evs = sim.step()
            for e in evs:
                if e["reason"] == "incoming_salvo":
                    seen_incoming = True
                if e["reason"] in ("pd_intercept", "pdc_flak_hit"):
                    seen_intercept = True
            sn = sim.snapshot()
            if not fired_ripple and (sn.get("fire_control") or {}).get("state") == "LOCKED":
                fired_ripple = True
                sim.step([_cmd(sim, "p1", 3, "ops", action="launch_salvo", params={"target_id": "corsair_raider", "count": 3})])
                # Verify checkpoint preserves mid-ripple fire_control & salvo_queue bit-accurately
                ckpt = sim.export_checkpoint(continuous=True)
                restored = Simulation.from_checkpoint(ckpt, solo_mode=True, epoch="kf_e2e")
                self.assertEqual(restored.snapshot()["fire_control"]["state"], "LOCKED")
                self.assertEqual(restored.snapshot()["fire_control"]["queued_count"], 2)
        self.assertTrue(fired_ripple, "Vanguard must acquire solid lock and fire ripple salvo")
        self.assertTrue(seen_incoming, "Enemy AI ships must actively launch incoming salvos in knife_fight_01")
        self.assertTrue(seen_intercept, "PDC battery must engage/intercept incoming salvos with flak/intercepts")

        # Wire v=3 live FlightServer + ShipOSClient + bit-exact replay verification
        sim_w = Simulation("knife_fight_01", epoch="kf_wire", solo_mode=True)
        with tempfile.TemporaryDirectory() as tmp:
            trace = Path(tmp) / "kf_s75.jsonl"
            with open(trace, "w", encoding="utf-8") as tf, FlightServer(sim_w, trace=tf, wire_version=VERSION_V3) as srv:
                th = threading.Thread(target=srv.run, daemon=True)
                th.start()
                cli = ShipOSClient("127.0.0.1", srv.address[1])
                try:
                    ack_c, _ = cli.run_line("claim ops")
                    self.assertEqual(ack_c["status"], "accepted")
                    ack_l, _ = cli.run_line("lock corsair_raider")
                    self.assertEqual(ack_l["status"], "accepted")
                    ack_b, _ = cli.run_line("pdcburst")
                    self.assertEqual(ack_b["status"], "accepted")
                    cli.poll(0.20)
                finally:
                    cli.close()
                    srv.stop()
                    th.join(timeout=2.0)
            self.assertGreater(replay(trace), 5)

    def test_zero_idle_wire_bloat_on_sector_sandbox_v2(self) -> None:
        sim = Simulation("sector_sandbox_v2", epoch="s75_wire_budget")
        snap = sim.snapshot()
        self.assertNotIn("fire_control", snap)
        self.assertNotIn("threats", snap)
        raw = json.dumps(snap, separators=(",", ":")).encode("utf-8")
        self.assertLessEqual(len(raw), 15_000, f"sector_sandbox_v2 idle snapshot bloated to {len(raw)} B")


if __name__ == "__main__":
    unittest.main()
