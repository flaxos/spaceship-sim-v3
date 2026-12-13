"""Sprint 24 integration tests: moving orbital ephemeris, 5-sector Belt theater, 6 hulls & drydock loadouts."""

import tempfile
from pathlib import Path
import threading
import unittest

from flight_lab.fleet import DT
from flight_lab.gravity import GravitySource, circular_orbit_speed, orbital_summary, step_ephemeris
from flight_lab.hulls import VALID_HULLS, VALID_LOADOUTS, load_hull
from flight_lab.motion import add, norm, scale, sub
from flight_lab.nl_bridge import translate_intent
from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.shipos import parse_line
from flight_lab.shipos_cli import ShipOSClient
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V3
from tools.agy_crew_agent import validate_crew_command


class Sprint24EphemerisTheaterAndHullsTests(unittest.TestCase):
    def _cmd(self, sim, session, seq, kind, **fields):
        msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": session, "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return session, msg

    def test_moving_orbital_ephemeris_and_orbit_hold_around_moonlet(self):
        sim = Simulation("belt_theater_01", hull_id="corvette_escort", epoch="s24orb", solo_mode=True)
        sources_0 = {g.id: g for g in sim.gravity_sources}
        prime = sources_0["tycho_prime"]
        moon = sources_0["tycho_moonlet"]
        self.assertEqual(moon.orbit_parent, "tycho_prime")
        self.assertAlmostEqual(moon.position_m[0], prime.position_m[0] + 9500.0, places=3)
        self.assertGreater(moon.velocity_mps[1], 200.0)

        # Analytical determinism check on step_ephemeris
        s_t1 = step_ephemeris(sim.gravity_sources, 10.0)
        s_t1_again = step_ephemeris(sim.gravity_sources, 10.0)
        self.assertEqual(s_t1[1].position_m, s_t1_again[1].position_m)
        self.assertEqual(s_t1[1].velocity_mps, s_t1_again[1].velocity_mps)

        # Place ship in a slightly elliptical orbit around moving tycho_moonlet and capture circular orbit via ORBIT_HOLD
        ship = sim.primary_ship
        r_orb = 1400.0
        v_c = circular_orbit_speed(r_orb, moon.mu)
        ship.motion.position = add(moon.position_m, (r_orb, 0.0, 0.0))
        ship.motion.velocity = add(moon.velocity_mps, (0.0, v_c - 18.0, 0.0))
        sim.step([self._cmd(sim, "h", 1, "claim", seat="helm")])
        sim.step([self._cmd(sim, "h", 2, "input")])
        sim.step([self._cmd(sim, "h", 3, "arm")])
        acks, _ = sim.step([self._cmd(sim, "h", 4, "assist", mode="ORBIT_HOLD", target_id="tycho_moonlet")])
        self.assertEqual(acks[0]["status"], "accepted")

        for _ in range(1800):
            sim.step()
            if ship.assist.phase == "HOLD":
                break
        moon_now = next(g for g in sim.gravity_sources if g.id == "tycho_moonlet")
        self.assertGreater(norm(sub(moon_now.position_m, moon.position_m)), 1000.0)
        summary = orbital_summary(ship.motion.position, ship.motion.velocity, moon_now)
        self.assertLess(summary["energy_j_kg"], 0.0)
        self.assertLess(summary["eccentricity"], 0.08)
        self.assertGreater(summary["periapsis_m"], moon_now.radius_m * 1.25)

    def test_orbiting_station_dock_collar_zero_drift(self):
        sim = Simulation("belt_theater_01", hull_id="corvette_escort", epoch="s24dock", solo_mode=True)
        sim.step([self._cmd(sim, "h", 1, "claim", seat="helm")])
        acks_b, _ = sim.step([self._cmd(sim, "h", 2, "select_berth", berth_id="tycho_drydock")])
        self.assertEqual(acks_b[0]["status"], "accepted")

        berth = sim.primary_ship.docking.berth
        self.assertIsNotNone(berth)
        bpos0 = berth.position_m
        self.assertGreater(norm(berth.velocity_mps), 250.0)

        # Enter moving station docking collar matching orbital velocity and nose alignment
        ship = sim.primary_ship
        ship.motion.position = add(berth.position_m, (-2.8, 0.0, 0.0))
        ship.motion.velocity = berth.velocity_mps
        ship.motion.q = (1.0, 0.0, 0.0, 0.0)
        ship.motion.omega_body = (0.0, 0.0, 0.0)
        sim.step()
        self.assertTrue(ship.docking.last_metrics["corridor_ok"], f"dock metrics: {ship.docking.last_metrics}")
        acks_l, _ = sim.step([self._cmd(sim, "h", 3, "dock_latch")])
        self.assertEqual(acks_l[0]["status"], "accepted")
        self.assertTrue(ship.docking.latched)
        latch_disp = norm(sub(ship.motion.position, berth.position_m))
        self.assertLessEqual(latch_disp, 5.0)

        # Ride orbiting station for 600 ticks (10 seconds); station moves > 2 km along orbit while collar error stays 0.0 m
        for _ in range(600):
            sim.step()
        self.assertTrue(ship.docking.latched)
        self.assertGreater(norm(sub(berth.position_m, bpos0)), 2000.0)
        rel_disp = norm(sub(ship.motion.position, berth.position_m))
        rel_spd = norm(sub(ship.motion.velocity, berth.velocity_mps))
        self.assertAlmostEqual(rel_disp, latch_disp, places=6)
        self.assertAlmostEqual(rel_spd, 0.0, places=6)

    def test_six_hulls_and_gunship_four_pdc_twin_rail(self):
        expected = ("lab_courier", "heavy_tug", "corvette_escort", "kestrel_recon", "morrigan_patrol", "bastion_gunship")
        self.assertGreaterEqual(len(VALID_HULLS), 6)
        for hid in expected:
            self.assertIn(hid, VALID_HULLS)
            h = load_hull(hid)
            self.assertEqual(h["hull_id"], hid)

        # Capability gates for rescue winch vs fast interceptor & heavy gunship
        with self.assertRaisesRegex(ValueError, "tether_winch"):
            Simulation("rescue_01", hull_id="morrigan_patrol")
        rescue_gunship = Simulation("rescue_01", hull_id="bastion_gunship", epoch="s24res")
        self.assertEqual(rescue_gunship.systems.role_class, "gunship")

        kestrel = Simulation("belt_theater_01", hull_id="kestrel_recon", epoch="s24kes")
        morrigan = Simulation("belt_theater_01", hull_id="morrigan_patrol", epoch="s24mor")
        gunship = Simulation("belt_theater_01", hull_id="bastion_gunship", epoch="s24bst")

        self.assertEqual(kestrel.systems.role_class, "recon")
        self.assertEqual(morrigan.systems.role_class, "patrol")
        self.assertGreater(kestrel.systems.bus_split["sensors"], morrigan.systems.bus_split["sensors"])
        self.assertGreater(morrigan.systems.max_safe_g, kestrel.systems.max_safe_g)
        self.assertGreater(gunship.systems.reactor_max_mw, morrigan.systems.reactor_max_mw)

        # Bastion gunship mounts 4 rotary PDC turrets and keeps 2 dorsal mounts online when DEGRADED
        self.assertEqual(len(gunship.primary_ship.pdc.turrets), 4)
        self.assertEqual(len(gunship.primary_ship.pdc.operational_turrets(gunship.subsystems)), 4)
        gunship.subsystems.node("pd_turret").status = "DEGRADED"
        self.assertEqual(len(gunship.primary_ship.pdc.operational_turrets(gunship.subsystems)), 2)

        # Twin-railgun gunship cycles faster (24 -> 23 ticks after fire tick vs 35 -> 34 single-rail)
        gunship.step([self._cmd(gunship, "h", 1, "claim", seat="helm")])
        gunship.step([self._cmd(gunship, "h", 2, "fire")])
        self.assertEqual(gunship.primary_ship.policy.engage_cooldown_ticks, 23)

    def test_drydock_loadout_physics_and_docked_swap(self):
        self.assertEqual(
            set(VALID_LOADOUTS),
            {
                "standard", "aux_fuel_tank", "cargo_pod", "jammer_pod", "heavy_rail", "torp_salvo_rack",
                "rocket_pod", "guided_missile_rack", "smart_torp_bay", "gimbal_rail",
            },
        )
        with self.assertRaisesRegex(ValueError, "loadout_incompatible_hull"):
            Simulation("belt_theater_01", hull_id="heavy_tug", loadout_id="heavy_rail")

        base = Simulation("belt_theater_01", hull_id="corvette_escort", epoch="s24b")
        aux = Simulation("belt_theater_01", hull_id="corvette_escort", loadout_id="aux_fuel_tank", epoch="s24a")
        self.assertEqual(aux.systems.loadout_id, "aux_fuel_tank")
        self.assertAlmostEqual(aux.systems.dry_mass_kg, base.systems.dry_mass_kg + 140.0, places=2)
        self.assertGreater(aux.systems.main_fuel_cap_kg, base.systems.main_fuel_cap_kg)
        self.assertGreater(aux.motion.inertia_diag[1], base.motion.inertia_diag[1])

        # Mid-run loadout swap requires HARD_LATCH, updates caps & railgun damage, and never refills spent fuel
        base.step([self._cmd(base, "h", 1, "claim", seat="helm"), self._cmd(base, "h", 2, "claim", seat="engineering")])
        acks_deny, _ = base.step([self._cmd(base, "h", 3, "loadout", loadout_id="cargo_pod")])
        self.assertEqual(acks_deny[0]["reason"], "not_docked")

        base.systems.main_fuel_kg = 85.0
        berth = base.primary_ship.docking.berth
        base.motion.position = add(berth.position_m, (-2.8, 0.0, 0.0))
        base.motion.velocity = berth.velocity_mps
        base.step()
        self.assertTrue(base.primary_ship.docking.last_metrics["corridor_ok"], f"base dock metrics: {base.primary_ship.docking.last_metrics}")
        base.step([self._cmd(base, "h", 4, "dock_latch")])
        self.assertTrue(base.primary_ship.docking.latched)

        acks_pod, ev_pod = base.step([self._cmd(base, "h", 5, "shipos", line="loadout cargo_pod")])
        self.assertEqual(acks_pod[0]["status"], "accepted")
        self.assertTrue(any(e.get("reason") == "loadout_installed" for e in ev_pod))
        self.assertEqual(base.systems.loadout_id, "cargo_pod")
        self.assertEqual(base.systems.cargo_cap_kg, 600.0)
        self.assertAlmostEqual(base.systems.main_fuel_kg, 85.0, places=3)

        acks_hr, _ = base.step([self._cmd(base, "h", 6, "loadout", loadout_id="heavy_rail")])
        self.assertEqual(acks_hr[0]["status"], "accepted")
        self.assertEqual(base.systems.loadout_id, "heavy_rail")
        self.assertAlmostEqual(base.systems.railgun_damage, 0.85, places=3)
        base.step([self._cmd(base, "h", 7, "undock")])
        base.step([self._cmd(base, "h", 8, "fire")])
        self.assertAlmostEqual(base.projectiles[-1]["damage"], 0.85, places=3)

    def test_five_sector_belt_theater_jump_persistence_checkpoint_and_replay(self):
        # 1. Multi-hop 5-sector loop, corridor/speed guards, damage/resource persistence, and checkpoint restore
        sim = Simulation("belt_theater_01", hull_id="morrigan_patrol", loadout_id="aux_fuel_tank", epoch="s24th", solo_mode=True)
        sim.step([self._cmd(sim, "h", 1, "claim", seat="helm"), self._cmd(sim, "h", 2, "claim", seat="engineering")])
        acks_far, _ = sim.step([self._cmd(sim, "h", 3, "shipos", line="jump ceres_ring")])
        self.assertEqual(acks_far[0]["reason"], "outside_gate_corridor")

        gate_ceres = next(c for c in sim.contacts if c["id"] == "gate_ceres_ring")
        sim.primary_ship.motion.position = tuple(gate_ceres["position_m"])
        sim.primary_ship.motion.velocity = (60.0, 0.0, 0.0)
        acks_fast, _ = sim.step([self._cmd(sim, "h", 4, "shipos", line="jump ceres_ring")])
        self.assertEqual(acks_fast[0]["reason"], "gate_speed_too_high")

        sim.systems.main_fuel_kg = 195.0
        sim.systems.railgun_ammo = 11
        sim.sector.credits = 750
        sim.primary_ship.apply_incoming_hit(sim.tick, 0.45, targeted=True, preferred_subsystem="drive_a")
        seq = 5
        route = ("ceres_ring", "ganymede_patrol", "vesta_shadows", "pallas_smelters", "tycho_yards")
        for idx, dest in enumerate(route):
            cur_gate = next(c for c in sim.contacts if c.get("kind") == "gate" and c.get("dest_sector") == dest)
            sim.primary_ship.motion.position = tuple(cur_gate["position_m"])
            sim.primary_ship.motion.velocity = (0.0, 0.0, 0.0)
            acks_j, _ = sim.step([self._cmd(sim, "h", seq, "shipos", line=f"jump {dest}")])
            seq += 1
            self.assertEqual(acks_j[0]["status"], "accepted", f"jump {dest} failed: {acks_j}")
            self.assertEqual(sim.sector_id, dest)
            self.assertEqual(sim.sector_jumps, idx + 1)
            if dest == "vesta_shadows":
                raider = sim._find_contact("vesta_raider")
                self.assertIsNotNone(raider)
                raider["hostile"] = False
                raider["subsystems"].node("reactor").status = "DESTROYED"
                raider["subsystems"].node("reactor").health = 0.0

        self.assertEqual(sim.sector_id, "tycho_yards")
        self.assertEqual(sim.sector_jumps, 5)
        self.assertEqual(sim.systems.loadout_id, "aux_fuel_tank")
        self.assertAlmostEqual(sim.systems.main_fuel_kg, 195.0, places=2)
        self.assertEqual(sim.systems.railgun_ammo, 11)
        self.assertEqual(sim.sector.credits, 750)
        self.assertLess(sim.subsystems.node("drive_a").health, 0.9)

        gate_ceres2 = next(c for c in sim.contacts if c.get("dest_sector") == "ceres_ring")
        sim.primary_ship.motion.position = tuple(gate_ceres2["position_m"])
        sim.primary_ship.motion.velocity = (0.0, 0.0, 0.0)
        sim.step([self._cmd(sim, "h", seq, "shipos", line="jump ceres_ring")])
        seq += 1
        acks_th, ev_th = sim.step([self._cmd(sim, "h", seq, "shipos", line="theater")])
        self.assertEqual(acks_th[0]["status"], "accepted")
        self.assertTrue(any("CERES_RING" in str(e.get("text", "")) for e in ev_th))

        with tempfile.TemporaryDirectory() as tmp:
            ckpt_path = Path(tmp) / "theater_ckpt.json"
            sim.sector_save_path = str(ckpt_path)
            ckpt = sim.export_checkpoint(continuous=True)
            ckpt_path.write_text(__import__("json").dumps(ckpt), encoding="utf-8")
            restored = Simulation.from_checkpoint(ckpt_path)
            self.assertEqual(restored.sector_id, "ceres_ring")
            self.assertEqual(restored.systems.loadout_id, "aux_fuel_tank")
            self.assertEqual(restored.sector.credits, 750)
            self.assertIn("vesta_shadows", restored.theater_cache)
            self.assertEqual(restored.snapshot()["berth_id"], "ceres_relay")
            self.assertFalse(restored.theater_cache["vesta_shadows"]["vesta_raider"]["hostile"])

            # 2. Pure wire-driven physical flight to gate_ceres_ring + ShipOS jump + Wire v=3 + deterministic replay()
            trace_path = Path(tmp) / "theater_live_v3.jsonl"
            live_sim = Simulation("belt_theater_01", hull_id="morrigan_patrol", loadout_id="aux_fuel_tank", epoch="s24live", solo_mode=True)
            with trace_path.open("w", encoding="utf-8") as tf, FlightServer(live_sim, port=0, trace=tf, wire_version=VERSION_V3) as srv:
                import socket, time
                from flight_lab.wire import LineBuffer, apply_v3_frame, send_frame

                sock = socket.create_connection(("127.0.0.1", srv.address[1]), timeout=5.0)
                sock.setblocking(False)
                buf = LineBuffer()
                try:
                    t0 = time.monotonic()
                    srv._poll(0.02)
                    frames = []
                    deadline = time.monotonic() + 2.0
                    while len(frames) < 2 and time.monotonic() < deadline:
                        srv._poll(0.01)
                        try:
                            d = sock.recv(16384)
                        except BlockingIOError:
                            d = b""
                        if d:
                            for r, _ in buf.feed(d):
                                frames.append(r)
                    hello, key0 = frames[0], frames[1]
                    sess = hello["session"]
                    client_snap = apply_v3_frame(None, key0, hello["static_meta"])

                    def tx(seq_i, **fields):
                        sock.sendall(send_frame({"v": VERSION_V3, "epoch": live_sim.epoch, "session": sess, "seq": seq_i, "seen_tick": live_sim.tick, **fields}))

                    tx(1, type="claim", seat="helm")
                    srv._poll(0.01); srv._advance(t0, 0.0); srv._poll(0.01)
                    tx(2, type="input", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
                    srv._poll(0.01); srv._advance(t0, 0.0); srv._poll(0.01)
                    tx(3, type="arm", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
                    srv._poll(0.01); srv._advance(t0, 0.0); srv._poll(0.01)
                    tx(4, type="plot_course", destination=None, target_id="gate_ceres_ring", max_throttle=1.0, arrival_mode="RENDEZVOUS", execute=True)
                    srv._poll(0.01); srv._advance(t0, 0.0); srv._poll(0.01)

                    for step_i in range(4200):
                        srv._poll(0.0)
                        srv._advance(t0 + step_i * DT, 0.0)
                        srv._poll(0.0)
                        while True:
                            try:
                                chunk = sock.recv(32768)
                            except BlockingIOError:
                                break
                            if not chunk:
                                break
                            for rec, _ in buf.feed(chunk):
                                if rec.get("type") in ("snapshot", "snapshot_delta"):
                                    client_snap = apply_v3_frame(client_snap, rec, hello["static_meta"])
                        gates = live_sim.transit_gates_for(live_sim.primary_ship)
                        if gates and gates[0]["in_corridor"] and norm(live_sim.primary_ship.motion.velocity) <= 25.0:
                            break

                    tx(5, type="shipos", line="jump ceres_ring")
                    for extra_i in range(6):
                        srv._poll(0.01)
                        srv._advance(t0 + 4200 * DT, 0.0)
                        srv._poll(0.01)
                        while True:
                            try:
                                chunk = sock.recv(32768)
                            except BlockingIOError:
                                break
                            if not chunk:
                                break
                            for rec, _ in buf.feed(chunk):
                                if rec.get("type") in ("snapshot", "snapshot_delta"):
                                    client_snap = apply_v3_frame(client_snap, rec, hello["static_meta"])

                    self.assertEqual(live_sim.sector_id, "ceres_ring")
                    self.assertEqual(client_snap.get("sector_id"), "ceres_ring")
                    self.assertEqual(client_snap.get("loadout_id"), "aux_fuel_tank")
                    self.assertGreater(srv.wire_stats()["wire_bytes_saved_pct"], 40.0)
                finally:
                    sock.close()

            self.assertGreater(replay(trace_path), 100)

        # Verify ShipOS / nl_bridge / agy_crew_agent seat governance
        self.assertEqual(parse_line("jump ceres_ring"), ("theater_jump", {"sector_id": "ceres_ring"}, "helm"))
        self.assertEqual(parse_line("loadout heavy_rail"), ("loadout", {"loadout_id": "heavy_rail"}, "engineering"))
        draft = translate_intent(1, "jump to ceres_ring", ["helm"], sim.systems)
        self.assertEqual(draft["actions"][0]["kind"], "theater_jump")
        self.assertEqual(validate_crew_command("engineering", "loadout cargo_pod"), "loadout cargo_pod")
        with self.assertRaisesRegex(ValueError, "disallowed_crew_command"):
            validate_crew_command("ops", "jump ceres_ring")
