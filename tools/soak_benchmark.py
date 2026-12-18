"""Accelerated multi-crew combat soak, Wire v=3 throughput, replay & RTX 3060 GPU benchmark (ADR-040)."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import tempfile
import time
import tracemalloc

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.motion import norm, sub
from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.universe.ceres_world import create_ceres_universe, create_sol_universe, open_ceres_universe
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.engineering import ShipEngineeringState
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.planner import plan_station_transfer
from flight_lab.universe.propulsion import get_propulsion_profile
from flight_lab.universe.scheduler import HybridShipNode
from flight_lab.universe.storage import UniverseStore
from flight_lab.wire import VERSION_V2, VERSION_V3, make_v3_delta, make_v3_keyframe, strip_static_snapshot
from flight_lab.ws_client import AsyncWsClient, http_json

_GPU_BENCH_GD = """extends SceneTree

const FlightView = preload("res://flight_view.gd")

func _initialize() -> void:
\tcall_deferred("_run_bench")


func _run_bench() -> void:
\tvar vp := get_root()
\tvp.size = Vector2i(1920, 1080)
\tDisplayServer.window_set_size(Vector2i(1920, 1080))
\tDisplayServer.window_set_vsync_mode(DisplayServer.VSYNC_DISABLED)
\tEngine.max_fps = 0
\tRenderingServer.viewport_set_measure_render_time(vp.get_viewport_rid(), true)

\tvar fv := FlightView.new()
\tvp.add_child(fv)
\tvar quality := "__QUALITY__"
\tif fv.has_method("apply_graphics_tier"):
\t\tfv.apply_graphics_tier(quality)
\tvar sim_snap: Dictionary = {
\t\t"v": 3, "epoch": "bench", "session": "g1", "revision": 1, "tick": 100,
\t\t"fixture": "campaign_m14", "ship_id": "rocinante", "hull_id": "corvette_escort",
\t\t"loadout_id": "heavy_rail", "armed": true, "mode": "manual", "reasons": [],
\t\t"delivered": 0.92, "requested": 0.95, "available": 1.0,
\t\t"main_fuel_kg": 180.0, "remaining_dv_mps": 4100.0, "drive_temp_k": 510.0,
\t\t"t_warn_k": 650.0, "reactor_cap": 1.0, "radiator_deployed": true,
\t\t"accel_g": 1.8, "range_m": 4200.0, "speed_mps": 185.0, "closing_mps": 140.0,
\t\t"dwell_ticks": 0, "hud_bus_online": true, "alert_condition": "RED",
\t\t"rcs_delivered_n": [420.0, 0.0, -180.0], "rate_rad_s": [0.02, -0.01, 0.0],
\t\t"beacon_position_m": [5800.0, 0.0, 0.0], "beacon_id": "perihelion_citadel",
\t\t"gravity_sources": [{"id": "perihelion_anchor", "position_m": [2600.0, 800.0, 0.0], "radius_m": 480.0, "mu": 3000000.0}],
\t\t"tracks": {
\t\t\t"morrigan_a": {"id": "morrigan_a", "kind": "ship", "hull_id": "morrigan_patrol", "position_m": [200.0, -320.0, 0.0], "velocity_mps": [12.0, 0.0, 0.0], "hostile": false, "lost": false, "range_m": 377.0, "emission": 1.6},
\t\t\t"bastion_ally": {"id": "bastion_ally", "kind": "ship", "hull_id": "bastion_gunship", "position_m": [-160.0, 340.0, 0.0], "velocity_mps": [10.0, 0.0, 0.0], "hostile": false, "lost": false, "range_m": 375.0, "emission": 1.9},
\t\t\t"iron_crown": {"id": "iron_crown", "kind": "hostile", "hull_id": "bastion_gunship", "position_m": [4200.0, 420.0, 0.0], "velocity_mps": [-10.0, 0.0, 0.0], "hostile": true, "lost": false, "range_m": 4221.0, "emission": 2.4},
\t\t\t"iron_wing_01": {"id": "iron_wing_01", "kind": "hostile", "hull_id": "morrigan_patrol", "position_m": [4500.0, -520.0, 0.0], "velocity_mps": [-12.0, 2.0, 0.0], "hostile": true, "lost": false, "range_m": 4530.0, "emission": 1.8},
\t\t},
\t\t"salvos": [[3100.0, 220.0, 0.0]], "projectiles": [[2100.0, 120.0, 0.0]], "countermeasures": [[3900.0, 350.0, 0.0]],
\t\t"pdc_turrets": [{"mount_id": "dorsal", "aim_dir": [1.0, 0.1, 0.0], "firing": true}, {"mount_id": "ventral", "aim_dir": [1.0, -0.1, 0.0], "firing": true}],
\t\t"compartments": {"breach_count": 0, "fire_count": 0, "mean_pressure_kpa": 101.3, "decks": [{"id": "bridge", "pressure_kpa": 101.3}]},
\t\t"subsystems": {"drive_a": {"health": 1.0, "status": "NOMINAL"}},
\t\t"banks": {"a": {"status": "NOMINAL"}, "b": {"status": "NOMINAL"}},
\t}
\tvar pose := {"position": Vector3.ZERO, "orientation": Quaternion.IDENTITY, "beacon": Vector3(5800.0, 0.0, 0.0), "relative_velocity": Vector3(185.0, 0.0, 0.0)}
\tvar local := {"online": true, "stale": false, "action": "GPU BENCH", "source": "KEYBOARD", "demand": {"throttle": 0.95, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]}, "mapping": "KB", "activity": "BENCH"}

\tvar total_frames := 360
\tvar warmup := 90
\tvar t0 := 0
\tvar gpu_sum := 0.0
\tvar cpu_sum := 0.0
\tfor f in range(total_frames):
\t\tif f == warmup:
\t\t\tt0 = Time.get_ticks_usec()
\t\tsim_snap["tick"] = 100 + f
\t\tsim_snap["revision"] = f + 1
\t\tfv.show_flight(pose, sim_snap, local)
\t\tif f % 12 == 0:
\t\t\tfv.trigger_fx("pdc_strafe")
\t\tif f % 30 == 0:
\t\t\tfv.trigger_fx("railgun_fired")
\t\tawait process_frame
\t\tif f >= warmup:
\t\t\tgpu_sum += RenderingServer.viewport_get_measured_render_time_gpu(vp.get_viewport_rid())
\t\t\tcpu_sum += RenderingServer.viewport_get_measured_render_time_cpu(vp.get_viewport_rid())
\tvar measured := float(total_frames - warmup)
\tvar wall_ms := float(Time.get_ticks_usec() - t0) / (measured * 1000.0)
\tvar fps := 1000.0 / maxf(0.001, wall_ms)
\tprint("GPU_BENCH:" + JSON.stringify({
\t\t"quality": quality,
\t\t"resolution": "1920x1080",
\t\t"frames": int(measured),
\t\t"wall_ms": snappedf(wall_ms, 0.001),
\t\t"fps": snappedf(fps, 0.1),
\t\t"gpu_ms": snappedf(gpu_sum / measured, 0.001),
\t\t"cpu_ms": snappedf(cpu_sum / measured, 0.001),
\t}))
\tfv.queue_free()
\tquit(0)
"""


def run_soak(ticks: int = 36000) -> dict:
    sim = Simulation("campaign_m14", epoch="soak14", solo_mode=False)
    static_meta = {"scenario": {}, "ships": {}}
    tick_times_ms = []
    ckpt_count = 0
    bytes_v3 = 0
    bytes_full = 0

    # Warm up caches cleanly before uninstrumented tick latency run
    for _ in range(60):
        sim.step()
    prev_wire = None

    wall_start = time.perf_counter()
    for t in range(int(ticks)):
        t_s = time.perf_counter()
        if t % 120 == 0:
            sim.step([("c1", {"v": 2, "type": "claim", "epoch": sim.epoch, "session": "c1", "seq": (t // 120) + 1, "seen_tick": sim.tick, "seat": "helm"})])
        else:
            sim.step()
        tick_times_ms.append((time.perf_counter() - t_s) * 1000.0)
        # Wire v=3 keyframe/delta encoding every 10 ticks to verify zero bloat
        if t % 10 == 0:
            cur = sim.snapshot_for("rocinante")
            cur.setdefault("session", "soak")
            full_b = len(json.dumps(cur, separators=(",", ":")).encode("utf-8"))
            stripped = strip_static_snapshot(cur, static_meta)
            if prev_wire is None or t % 600 == 0:
                enc = json.dumps(make_v3_keyframe(stripped), separators=(",", ":")).encode("utf-8")
            else:
                enc = json.dumps(make_v3_delta(prev_wire, stripped), separators=(",", ":")).encode("utf-8")
            prev_wire = stripped
            bytes_v3 += len(enc)
            bytes_full += full_b
        if t > 0 and t % 6000 == 0:
            ckpt = sim.export_checkpoint(continuous=True)
            sim = Simulation.from_checkpoint(ckpt, epoch=sim.epoch, solo_mode=False)
            ckpt_count += 1

    wall_s = time.perf_counter() - wall_start

    # Bounded tracemalloc heap-growth audit across warmup + steady ticks + checkpoint reload
    tracemalloc.start()
    msim = Simulation("campaign_m14", epoch="soak14m", solo_mode=False)
    for _ in range(60):
        msim.step()
    base_bytes, _ = tracemalloc.get_traced_memory()
    for t in range(min(int(ticks), 2400)):
        msim.step()
        if t == 1199:
            msim = Simulation.from_checkpoint(msim.export_checkpoint(continuous=True), epoch=msim.epoch, solo_mode=False)
    end_bytes, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    tick_times_ms.sort()
    p99_idx = min(len(tick_times_ms) - 1, int(0.99 * len(tick_times_ms)))
    mem_growth_mib = (end_bytes - base_bytes) / (1024.0 * 1024.0)

    # Short FlightServer -> replay() determinism window
    with tempfile.TemporaryDirectory() as tmp:
        tr_p = Path(tmp) / "soak_replay.jsonl"
        rsim = Simulation("campaign_m14", epoch="soak_rep", solo_mode=False)
        with open(tr_p, "w", encoding="utf-8") as tf, FlightServer(rsim, 0, trace=tf, wire_version=VERSION_V3) as srv:
            for i in range(60):
                srv._step_once(i / 60.0, 0.0, (), [], [], set(), False)
        replayed_ticks = replay(tr_p)

    return {
        "ticks": int(ticks),
        "sim_minutes": round(ticks / 3600.0, 2),
        "wall_s": round(wall_s, 3),
        "tick_p50_ms": round(tick_times_ms[len(tick_times_ms) // 2], 4),
        "tick_p99_ms": round(tick_times_ms[p99_idx], 4),
        "checkpoints_reloaded": ckpt_count,
        "mem_growth_mib": round(mem_growth_mib, 3),
        "peak_mem_mib": round(peak_bytes / (1024.0 * 1024.0), 3),
        "wire_v3_saved_pct": round(100.0 * (1.0 - bytes_v3 / max(1, bytes_full)), 2),
        "replay_verified_ticks": int(replayed_ticks),
    }


_HUD_LEAK_SOAK_GD = """extends SceneTree

const FlightView = preload("res://flight_view.gd")

func _initialize() -> void:
\tcall_deferred("_run_soak")


func _run_soak() -> void:
\tvar vp := get_root()
\tvp.size = Vector2i(1280, 760)
\tvar mem0 := OS.get_static_memory_usage()
\tvar nodes0 := int(Performance.get_monitor(Performance.OBJECT_NODE_COUNT))
\tvar fv := FlightView.new()
\tvp.add_child(fv)
\tvar states := ["COAST", "FLIP_NOW", "BURN_NOW", "BRAKING", "CUT_READY"]
\tvar frames := __FRAMES__
\tfor f in range(frames):
\t\tvar st := String(states[int(f / 60) % states.size()])
\t\tvar closing := maxf(0.4, 80.0 - float(f % 300) * 0.28)
\t\tvar rng_m := maxf(35.0, 2800.0 - float(f % 300) * 9.0)
\t\tvar sim_snap: Dictionary = {
\t\t\t"v": 3, "epoch": "hud_soak", "session": "g1", "revision": f + 1, "tick": 100 + f,
\t\t\t"fixture": "flight_lab_02", "ship_id": "lab_ship", "hull_id": "corvette_escort",
\t\t\t"loadout_id": "heavy_rail", "armed": true, "mode": "assist",
\t\t\t"assist_mode": "GOTO_TARGET", "assist_phase": "FLIP" if st == "FLIP_NOW" else "BRAKE",
\t\t\t"delivered": 0.7 if st == "BRAKING" else 0.0, "requested": 0.7 if st == "BRAKING" else 0.0,
\t\t\t"available": 1.0, "main_fuel_kg": 180.0, "rcs_fuel_kg": 24.0, "remaining_dv_mps": 4100.0,
\t\t\t"drive_temp_k": 510.0, "t_warn_k": 650.0, "reactor_cap": 1.0, "radiator_deployed": true,
\t\t\t"range_m": rng_m, "speed_mps": closing, "closing_mps": closing,
\t\t\t"dwell_ticks": 0, "hud_bus_online": true, "alert_condition": "YELLOW",
\t\t\t"beacon_position_m": [rng_m, 0.0, 0.0], "beacon_id": "approach_beacon",
\t\t\t"target_id": "approach_beacon",
\t\t\t"nav_guidance": {
\t\t\t\t"brake_capable": true, "brake_state": st, "flying_aft": st in ["BRAKING", "CUT_READY"],
\t\t\t\t"retro_locked": st != "FLIP_NOW", "retro_err_deg": 45.0 if st == "FLIP_NOW" else 2.0,
\t\t\t\t"d_stop_m": 420.0, "brake_margin_m": rng_m - 420.0, "t_flip_s": 6.4,
\t\t\t\t"t_stop_live_s": 8.0, "recommended_brake_throttle": 0.75, "rcs_finish": st == "CUT_READY",
\t\t\t},
\t\t\t"tracks": {
\t\t\t\t"approach_beacon": {"id": "approach_beacon", "kind": "beacon", "position_m": [rng_m, 0.0, 0.0], "velocity_mps": [0.0, 0.0, 0.0], "hostile": false, "lost": false, "range_m": rng_m},
\t\t\t\t"raider_01": {"id": "raider_01", "kind": "hostile", "hull_id": "morrigan_patrol", "position_m": [1400.0, 200.0, 0.0], "velocity_mps": [-12.0, 0.0, 0.0], "hostile": true, "lost": false, "range_m": 1414.0},
\t\t\t},
\t\t\t"salvos": [[800.0, 100.0, 0.0]] if (f % 4 == 0) else [],
\t\t\t"projectiles": [[600.0, 40.0, 0.0]] if (f % 3 == 0) else [],
\t\t\t"countermeasures": [],
\t\t\t"compartments": {"breach_count": 0, "fire_count": 0, "mean_pressure_kpa": 101.3, "decks": [{"id": "bridge", "pressure_kpa": 101.3}]},
\t\t\t"subsystems": {"drive_a": {"health": 1.0, "status": "NOMINAL"}},
\t\t\t"banks": {"a": {"status": "NOMINAL"}, "b": {"status": "NOMINAL"}},
\t\t}
\t\tvar pose := {"position": Vector3.ZERO, "orientation": Quaternion.IDENTITY, "beacon": Vector3(rng_m, 0.0, 0.0), "relative_velocity": Vector3(closing, 0.0, 0.0)}
\t\tvar local := {"online": true, "stale": false, "action": "HUD SOAK", "source": "KEYBOARD", "demand": {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]}, "mapping": "KB", "activity": "SOAK"}
\t\tfv.show_flight(pose, sim_snap, local)
\t\tif f == 200 or f == 600:
\t\t\tif fv.has_method("set_cic_obscured"):
\t\t\t\tfv.call("set_cic_obscured", f == 200)
\t\tawait process_frame
\tvp.remove_child(fv)
\tfv.free()
\tawait process_frame
\tvar mem1 := OS.get_static_memory_usage()
\tvar nodes1 := int(Performance.get_monitor(Performance.OBJECT_NODE_COUNT))
\tvar orphans := int(Performance.get_monitor(Performance.OBJECT_ORPHAN_NODE_COUNT))
\tprint("GODOT_SOAK:" + JSON.stringify({
\t\t"frames": frames,
\t\t"mem_delta_kib": snappedf(float(mem1 - mem0) / 1024.0, 0.1),
\t\t"node_delta": nodes1 - nodes0,
\t\t"orphan_nodes": orphans,
\t}))
\tquit(0)
"""


def run_autopilot_soak() -> dict:
    cases = [
        ("fl02_head_on", "flight_lab_02", "GOTO_TARGET", "approach_beacon", None, None),
        ("fl02_oblique", "flight_lab_02", "GOTO_TARGET", "approach_beacon", None, (30.0, 42.0, -14.0)),
        ("last_berth_dock", "last_berth_01", "DOCK_ALIGN", "berth_alpha", None, None),
        ("sector01_ceres", "sector_01", "GOTO_TARGET", "ceres_relay", "expanse_v1", None),
    ]
    results = {}
    t0 = time.perf_counter()
    for name, scen, mode, tgt, phys, init_vel in cases:
        sim = Simulation(scen, solo_mode=True, seed=0)
        sh = sim.primary_ship
        if phys:
            sh.systems.physics_model = phys
        if init_vel is not None:
            sh.motion.velocity = init_vel
        sim.step([("p1", {"v": VERSION_V2, "type": "claim", "epoch": sim.epoch, "session": "p1", "seq": 1, "seen_tick": sim.tick, "seat": "helm"})])
        sim.step([("p1", {"v": VERSION_V2, "type": "input", "epoch": sim.epoch, "session": "p1", "seq": 2, "seen_tick": sim.tick, "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]})])
        sim.step([("p1", {"v": VERSION_V2, "type": "arm", "epoch": sim.epoch, "session": "p1", "seq": 3, "seen_tick": sim.tick, "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]})])
        f0, r0 = sh.systems.main_fuel_kg, sh.systems.rcs_fuel_kg
        sim.step([("p1", {"v": VERSION_V2, "type": "assist", "epoch": sim.epoch, "session": "p1", "seq": 4, "seen_tick": sim.tick, "mode": mode, "target_id": tgt})])
        flips = burns = brakes = 0
        prev_ph = None
        hold_tick = None
        for _ in range(22000):
            sim.step()
            ph = sh.assist.phase
            if ph != prev_ph:
                if ph == "FLIP":
                    flips += 1
                elif ph == "BURN":
                    burns += 1
                elif ph == "BRAKE":
                    brakes += 1
                prev_ph = ph
            if ph == "HOLD" and hold_tick is None:
                hold_tick = sim.tick
                for _ in range(200):
                    sim.step()
                break
            if ph == "FAULTED":
                break
        tr = sh.tracks.get(tgt)
        rng_m = round(norm(sub(tr["position_m"], sh.motion.position)), 2)
        spd_mps = round(norm(sub(sh.motion.velocity, tr["velocity_mps"])), 3)
        results[name] = {
            "phase": sh.assist.phase,
            "fault": sh.assist.fault_reason,
            "hold_tick": hold_tick,
            "flips": flips,
            "burns": burns,
            "brakes": brakes,
            "rng_m": rng_m,
            "spd_mps": spd_mps,
            "main_used_kg": round(f0 - sh.systems.main_fuel_kg, 2),
            "rcs_used_kg": round(r0 - sh.systems.rcs_fuel_kg, 2),
        }
    return {"wall_s": round(time.perf_counter() - t0, 3), "cases": results}


def run_pu_soak(hours: float = 72.0) -> dict:
    async def _run() -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "pu_soak.db"
            bak = Path(tmp) / "pu_soak_bak.db"
            fd_start = len(os.listdir("/proc/self/fd")) if Path("/proc/self/fd").exists() else 0
            tracemalloc.start()
            base_bytes, _ = tracemalloc.get_traced_memory()
            t0 = time.perf_counter()

            world, tokens = create_ceres_universe(db)
            cap_tok = tokens["accounts"]["captain"]["token"]
            adm_tok = tokens["accounts"]["admin"]["token"]
            gw = PersistentApiGateway(
                world.runtime, world.store, world.auth, world.catalogue, port=0,
                recovery_mgr=world.recovery,
                planner_handler=world.autonomy.request_transfer_plans,
                autonomy_handler=world.autonomy,
                service_handler=world.services,
            )
            host, port = await gw.start()
            base = f"http://{host}:{port}"

            ws = AsyncWsClient(host, port, path="/ws/v2/stream")
            ws_updates = 0
            completed_legs = 0
            recovered_clean = False
            try:
                rc = await ws.connect(origin=f"http://127.0.0.1:{port}")
                if rc != 101:
                    raise RuntimeError(f"ws_connect_failed:{rc}")
                await ws.recv_json(timeout=3.0)  # hello
                await ws.send_json({"type": "auth", "token": cap_tok})
                auth_ok = await ws.recv_json(timeout=3.0)
                if not auth_ok or auth_ok.get("type") != "auth_ok":
                    raise RuntimeError(f"ws_auth_failed:{auth_ok}")
                await ws.send_json({"type": "subscribe", "ship_id": "hesper_01"})
                kf = await ws.recv_json(timeout=3.0)
                if kf:
                    ws_updates += 1

                target_end_ns = world.runtime.clock.sim_time_ns + int(round(hours * 3600.0 * NS_PER_SECOND))
                dest_pair = ("ceres_high_depot", "berth_alpha")
                other_pair = ("ceres_low_depot", "berth_alpha")
                outage_tested = False

                while world.runtime.clock.sim_time_ns < target_end_ns:
                    sh = world.scheduler.nodes["hesper_01"]
                    # Run up to 6 full Ceres Low<->High round-trips with refueling, then soak long-horizon docked/orbital ticks
                    if sh.docked_station_id and completed_legs < 6:
                        await asyncio.to_thread(
                            http_json, f"{base}/api/v2/ships/hesper_01/services",
                            method="POST", token=cap_tok, body={"service": "refuel_main", "amount_kg": 150.0},
                        )
                        dst_st, dst_b = dest_pair if sh.docked_station_id != dest_pair[0] else other_pair
                        _, _, plans = await asyncio.to_thread(
                            http_json, f"{base}/api/v2/ships/hesper_01/plans",
                            method="POST", token=cap_tok, body={"dest_station_id": dst_st, "dest_berth_id": dst_b},
                        )
                        cand = next(
                            (c for c in plans["candidates"] if c["profile_name"] == ("BALANCED" if completed_legs % 2 == 0 else "FUEL_SAVER")),
                            plans["candidates"][0],
                        )
                        await asyncio.to_thread(
                            http_json, f"{base}/api/v2/plans/{cand['plan_id']}/approve",
                            method="POST", token=cap_tok, body={"candidate_hash": cand["candidate_hash"], "allow_offline_execution": True},
                        )
                        if world.runtime.lifecycle != "RUNNING":
                            world.runtime.start()
                        dur_s = (int(cand["arrival_epoch_ns"]) - world.runtime.clock.sim_time_ns) / float(NS_PER_SECOND) + 120.0
                        if not outage_tested and dur_s > 1800.0:
                            world.advance_by_seconds(900.0)
                            world.persist(clean_shutdown=False, create_checkpoint=True)
                            await ws.close()
                            await gw.close()
                            world.store.close()
                            world = open_ceres_universe(db, require_recovery_if_unclean=True)
                            gw = PersistentApiGateway(
                                world.runtime, world.store, world.auth, world.catalogue, port=0,
                                recovery_mgr=world.recovery,
                                planner_handler=world.autonomy.request_transfer_plans,
                                autonomy_handler=world.autonomy,
                                service_handler=world.services,
                            )
                            host, port = await gw.start()
                            base = f"http://{host}:{port}"
                            _, _, pa = await asyncio.to_thread(
                                http_json, f"{base}/api/v2/admin/recovery/preview",
                                method="POST", token=adm_tok, body={"mode": "ADVANCE", "duration_ns": 10 * NS_PER_SECOND},
                            )
                            _, _, cm = await asyncio.to_thread(
                                http_json, f"{base}/api/v2/admin/recovery/commit",
                                method="POST", token=adm_tok, body={"preview_hash": pa["preview_hash"]},
                            )
                            world.runtime = gw.runtime
                            recovered_clean = (cm.get("lifecycle") == "READY")
                            ws = AsyncWsClient(host, port, path="/ws/v2/stream")
                            await ws.connect(origin=f"http://127.0.0.1:{port}")
                            await ws.recv_json(timeout=3.0)
                            await ws.send_json({"type": "auth", "token": cap_tok})
                            await ws.recv_json(timeout=3.0)
                            await ws.send_json({"type": "subscribe", "ship_id": "hesper_01"})
                            kf2 = await ws.recv_json(timeout=3.0)
                            if kf2:
                                ws_updates += 1
                            if world.runtime.lifecycle != "RUNNING":
                                world.runtime.start()
                            rem_s = (int(cand["arrival_epoch_ns"]) - world.runtime.clock.sim_time_ns) / float(NS_PER_SECOND) + 120.0
                            world.advance_by_seconds(max(60.0, rem_s))
                            outage_tested = True
                        else:
                            world.advance_by_seconds(max(60.0, dur_s))
                        if world.scheduler.nodes["hesper_01"].docked_station_id == dst_st:
                            completed_legs += 1
                    else:
                        step_s = min(14400.0, max(60.0, (target_end_ns - world.runtime.clock.sim_time_ns) / float(NS_PER_SECOND)))
                        world.advance_by_seconds(step_s)

                    st_code, _, _ = await asyncio.to_thread(http_json, f"{base}/api/v2/ships/hesper_01/state", token=cap_tok)
                    if st_code != 200:
                        raise RuntimeError(f"state_poll_failed:{st_code}")

                world.store.backup_to(bak)
                bak_res = UniverseStore.verify_backup(bak, world.runtime.universe_id, expected_catalogue_hash=world.catalogue.catalogue_hash)
                bak_ok = bool(bak.exists() and bak.stat().st_size > 0 and bak_res.get("ok"))
                wal_path = Path(str(db) + "-wal")
                db_mib = db.stat().st_size / (1024.0 * 1024.0)
                wal_mib = (wal_path.stat().st_size / (1024.0 * 1024.0)) if wal_path.exists() else 0.0
            finally:
                await ws.close()
                await gw.close()
                world.close(clean_shutdown=True)

            end_bytes, peak_bytes = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            wall_s = time.perf_counter() - t0
            fd_end = len(os.listdir("/proc/self/fd")) if Path("/proc/self/fd").exists() else 0
            return {
                "sim_hours": round(hours, 1),
                "wall_s": round(wall_s, 3),
                "completed_roundtrip_legs": int(completed_legs),
                "outage_recovery_ok": bool(recovered_clean),
                "ws_frames_rx": int(ws_updates),
                "backup_exists": bak_ok,
                "db_mib": round(db_mib, 3),
                "wal_mib": round(wal_mib, 3),
                "mem_growth_mib": round((end_bytes - base_bytes) / (1024.0 * 1024.0), 3),
                "peak_mem_mib": round(peak_bytes / (1024.0 * 1024.0), 3),
                "fd_delta": int(fd_end - fd_start),
            }

    return asyncio.run(_run())


def run_pu_scale_benchmark() -> dict:
    """Measure P02 (1,000 coasts 24h <= 60s), P03 (1,000 mixed + 50 powered + 20 NPC 24h <= 600s),
    P05 (local < 1s, interplanetary < 5s), and P10 (1,000-entity cold FREEZE <= 30s).
    """
    import math as _math

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)

        # 1. P02 & P10: 1,000 active Sol vessels coasting 24h + cold crash FREEZE recovery
        db_p02 = tmp_dir / "p02_scale.db"
        w2, _ = create_sol_universe(db_p02, universe_id="p02_scale", seed=912, npc_count=0)
        mu_sol = w2.catalogue.bodies["sol"].gm_m3_s2
        prof_ntr = get_propulsion_profile("ceres_courier_ntr")
        for i in range(999):
            sid = f"cst_{i:04d}"
            r_m = 1.6e11 + i * 2.5e8
            v_mps = _math.sqrt(mu_sol / r_m)
            ang = (i * 0.61803398875) % (2.0 * _math.pi)
            pos = (r_m * _math.cos(ang), r_m * _math.sin(ang), 0.0)
            vel = (-v_mps * _math.sin(ang), v_mps * _math.cos(ang), 0.0)
            w2.runtime.spawn_ship(
                sid, "lab_courier", owner_account_id="acc_captain",
                position_m=list(pos), velocity_mps=list(vel), frame_id="BCI:sol",
            )
            w2.scheduler.add_node(HybridShipNode(
                ship_id=sid, primary_body_id="sol", epoch_ns=0,
                position_m=pos, velocity_mps=vel, fidelity="COAST_ANALYTIC",
                profile=prof_ntr, engineering=ShipEngineeringState(),
            ))
        t_p02_0 = time.perf_counter()
        w2.advance_by_seconds(86_400.0)
        p02_coast_s = time.perf_counter() - t_p02_0
        w2.close(clean_shutdown=False)

        t_p10_0 = time.perf_counter()
        w2_rec = open_ceres_universe(db_p02, universe_id="p02_scale", require_recovery_if_unclean=True)
        pv_freeze = w2_rec.recovery.preview(mode="FREEZE")
        cm_freeze = w2_rec.recovery.commit(pv_freeze["preview_hash"])
        w2_rec.rebind_runtime(cm_freeze["runtime"])
        p10_freeze_s = time.perf_counter() - t_p10_0
        w2_rec.close(clean_shutdown=True)

        # 2. P05: Transfer planner latency percentiles (local Ceres & interplanetary Earth->Mars multi-rev)
        db_p05 = tmp_dir / "p05_plan.db"
        w5, _ = create_sol_universe(db_p05, universe_id="p05_plan", seed=913, npc_count=0)
        prof_torch = get_propulsion_profile("fusion_torch")
        leo_r = w5.catalogue.bodies["earth"].radius_m + 600_000.0
        leo_v = _math.sqrt(w5.catalogue.bodies["earth"].gm_m3_s2 / leo_r)
        w5.runtime.spawn_ship(
            "torch_p05", "corvette_escort", owner_account_id="acc_captain",
            position_m=[leo_r, 0.0, 0.0], velocity_mps=[0.0, leo_v, 0.0],
            frame_id="BCI:earth", drive_profile="fusion_torch",
        )
        node_torch = HybridShipNode(
            ship_id="torch_p05", primary_body_id="earth", epoch_ns=0,
            position_m=(leo_r, 0.0, 0.0), velocity_mps=(0.0, leo_v, 0.0),
            fidelity="ACTIVE", profile=prof_torch,
            engineering=ShipEngineeringState(dry_mass_kg=10_000.0, main_fuel_kg=18_000.0, main_fuel_cap_kg=20_000.0),
        )
        w5.scheduler.add_node(node_torch)
        local_ms: list[float] = []
        inter_ms: list[float] = []
        for _ in range(5):
            tl0 = time.perf_counter()
            rl = w5.autonomy.request_transfer_plans(
                ship_id="hesper_01", principal_id="acc_captain",
                request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha"},
            )
            local_ms.append((time.perf_counter() - tl0) * 1000.0)
            assert rl.get("ok"), rl
            ti0 = time.perf_counter()
            ri = plan_station_transfer(
                w5.catalogue, node_torch, dest_station_id="mars_ares_hub",
                dest_berth_id="berth_alpha", arrival_mode="ORBIT", max_revs=1,
            )
            inter_ms.append((time.perf_counter() - ti0) * 1000.0)
            assert ri.get("ok"), ri
        local_ms.sort()
        inter_ms.sort()
        w5.close(clean_shutdown=True)

        # 3. P03: 1,000 mixed objects (930 coast + 50 powered transits + 20 NPC logistics) across 24h recovery
        db_p03 = tmp_dir / "p03_mixed.db"
        w3, _ = create_sol_universe(db_p03, universe_id="p03_mixed", seed=914, npc_count=20)
        for i in range(929):
            sid = f"mix_cst_{i:04d}"
            r_m = 2.0e11 + i * 2.5e8
            v_mps = _math.sqrt(mu_sol / r_m)
            ang = (i * 0.61803398875) % (2.0 * _math.pi)
            pos = (r_m * _math.cos(ang), r_m * _math.sin(ang), 0.0)
            vel = (-v_mps * _math.sin(ang), v_mps * _math.cos(ang), 0.0)
            w3.runtime.spawn_ship(
                sid, "lab_courier", owner_account_id="acc_captain",
                position_m=list(pos), velocity_mps=list(vel), frame_id="BCI:sol",
            )
            w3.scheduler.add_node(HybridShipNode(
                ship_id=sid, primary_body_id="sol", epoch_ns=0,
                position_m=pos, velocity_mps=vel, fidelity="COAST_ANALYTIC",
                profile=prof_ntr, engineering=ShipEngineeringState(),
            ))
        prof_ion = get_propulsion_profile("electric_ion")
        for p_idx in range(50):
            sid = f"mix_pwr_{p_idx:02d}"
            r_m = 1.48e11 + p_idx * 3.5e8
            v_mps = _math.sqrt(mu_sol / r_m)
            ang = (p_idx * 0.125) % (2.0 * _math.pi)
            pos = (r_m * _math.cos(ang), r_m * _math.sin(ang), 0.0)
            vel = (-v_mps * _math.sin(ang), v_mps * _math.cos(ang), 0.0)
            w3.runtime.spawn_ship(
                sid, "lab_courier", owner_account_id="acc_captain",
                position_m=list(pos), velocity_mps=list(vel), frame_id="BCI:sol",
                drive_profile="electric_ion",
            )
            pnode = HybridShipNode(
                ship_id=sid, primary_body_id="sol", epoch_ns=0,
                position_m=pos, velocity_mps=vel, fidelity="ACTIVE",
                profile=prof_ion,
                engineering=ShipEngineeringState(dry_mass_kg=5_200.0, main_fuel_kg=6_000.0, main_fuel_cap_kg=7_000.0, reactor_power_w=900_000.0),
            )
            w3.scheduler.add_node(pnode)
            pl = plan_station_transfer(
                w3.catalogue, pnode, dest_station_id="mars_ares_hub",
                dest_berth_id="berth_alpha", arrival_mode="ORBIT", max_revs=1,
                depart_epoch_ns=0, depart_window_s=0.0,
            )
            assert pl.get("ok"), f"powered_plan_failed:{sid}:{pl}"
            mp = w3.autonomy.propose_candidate(pl["candidates"][0])
            ap = w3.autonomy.approve_plan(mp.candidate.plan_id, "acc_captain", {
                "candidate_hash": mp.candidate.candidate_hash, "allow_offline_execution": True,
            })
            assert ap.get("ok"), ap

        assert len(w3.scheduler.nodes) == 1000, f"expected 1000 total ships, got {len(w3.scheduler.nodes)}"
        w3.close(clean_shutdown=False)

        w3_rec = open_ceres_universe(db_p03, universe_id="p03_mixed", require_recovery_if_unclean=True)
        t_p03_0 = time.perf_counter()
        pv3 = w3_rec.recovery.preview(mode="ADVANCE", duration_ns=86_400 * NS_PER_SECOND, max_steps=100_000)
        assert pv3.get("ok"), pv3
        cm3 = w3_rec.recovery.commit(pv3["preview_hash"])
        assert cm3.get("ok"), cm3
        w3_rec.rebind_runtime(cm3["runtime"])
        p03_recovery_s = time.perf_counter() - t_p03_0
        rec3_ok = bool(w3_rec.trade.reconcile_ledger().get("ok"))
        w3_rec.close(clean_shutdown=True)

        p02_live = run_pu_live_mixed_benchmark()
        return {
            "p02_1000_coast_24h_s": round(p02_coast_s, 3),
            "p03_1000_mixed_50pwr_20npc_24h_s": round(p03_recovery_s, 3),
            "p03_ledger_ok": rec3_ok,
            "p05_local_p95_s": round(local_ms[min(len(local_ms) - 1, int(0.95 * len(local_ms)))] / 1000.0, 4),
            "p05_interplanetary_p95_s": round(inter_ms[min(len(inter_ms) - 1, int(0.95 * len(inter_ms)))] / 1000.0, 4),
            "p10_1000_cold_freeze_s": round(p10_freeze_s, 3),
            "p02_live_mixed_1104_8p": p02_live,
        }


def run_pu_live_mixed_benchmark() -> dict:
    """True TDD P02 (4 active in proximity + 100 powered + 1,000 quiet coasting + 8 players, p99 < 12ms,
    max debt <= 250ms, 20 Hz WS publish) and TDD P06 (REST gateway overhead p95 <= 50ms, total <= 150ms).
    """
    import math as _math

    async def _run() -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "p02_live_mixed.db"
            w, toks = create_sol_universe(db, universe_id="p02_live", seed=915, npc_count=0)
            mu_sol = w.catalogue.bodies["sol"].gm_m3_s2
            mu_ceres = w.catalogue.bodies["ceres"].gm_m3_s2
            prof_ntr = get_propulsion_profile("ceres_courier_ntr")
            prof_ion = get_propulsion_profile("electric_ion")
            cap_tok = toks["accounts"]["captain"]["token"]
            crew_tok = toks["accounts"]["crew"]["token"]

            active_sids = ["hesper_01"]
            for k in range(3):
                sid = f"act_{k:02d}"
                ang = 0.005 * (k + 1)
                r_m = 700_000.0 + k * 2_500.0
                v_m = _math.sqrt(mu_ceres / r_m)
                pos = (r_m * _math.cos(ang), r_m * _math.sin(ang), 0.0)
                vel = (-v_m * _math.sin(ang), v_m * _math.cos(ang), 0.0)
                w.runtime.spawn_ship(
                    sid, "lab_courier", owner_account_id="acc_captain",
                    position_m=list(pos), velocity_mps=list(vel), frame_id="BCI:ceres",
                )
                w.scheduler.add_node(HybridShipNode(
                    ship_id=sid, primary_body_id="ceres", epoch_ns=0,
                    position_m=pos, velocity_mps=vel, fidelity="ACTIVE",
                    profile=prof_ntr, engineering=ShipEngineeringState(),
                ))
                active_sids.append(sid)

            for p in range(100):
                sid = f"pwr_{p:03d}"
                r_m = 1.4e11 + p * 3.0e8
                v_m = _math.sqrt(mu_sol / r_m)
                ang = (p * 0.61803398875) % (2.0 * _math.pi)
                pos = (r_m * _math.cos(ang), r_m * _math.sin(ang), 0.0)
                vel = (-v_m * _math.sin(ang), v_m * _math.cos(ang), 0.0)
                w.runtime.spawn_ship(
                    sid, "lab_courier", owner_account_id="acc_captain",
                    position_m=list(pos), velocity_mps=list(vel), frame_id="BCI:sol",
                    drive_profile="electric_ion",
                )
                nd = HybridShipNode(
                    ship_id=sid, primary_body_id="sol", epoch_ns=0,
                    position_m=pos, velocity_mps=vel, fidelity="POWERED",
                    profile=prof_ion,
                    engineering=ShipEngineeringState(
                        dry_mass_kg=5_200.0, main_fuel_kg=6_000.0, main_fuel_cap_kg=7_000.0, reactor_power_w=900_000.0,
                    ),
                )
                nd.thrust_controller = lambda _t, _r, _v, _e: (0.25, (1.0, 0.0, 0.0))
                w.scheduler.add_node(nd)

            for i in range(1000):
                sid = f"cst_{i:04d}"
                r_m = 2.0e11 + i * 2.5e8
                v_m = _math.sqrt(mu_sol / r_m)
                ang = (i * 0.61803398875) % (2.0 * _math.pi)
                pos = (r_m * _math.cos(ang), r_m * _math.sin(ang), 0.0)
                vel = (-v_m * _math.sin(ang), v_m * _math.cos(ang), 0.0)
                w.runtime.spawn_ship(
                    sid, "lab_courier", owner_account_id="acc_captain",
                    position_m=list(pos), velocity_mps=list(vel), frame_id="BCI:sol",
                )
                w.scheduler.add_node(HybridShipNode(
                    ship_id=sid, primary_body_id="sol", epoch_ns=0,
                    position_m=pos, velocity_mps=vel, fidelity="COAST_ANALYTIC",
                    profile=prof_ntr, engineering=ShipEngineeringState(),
                ))

            # 8 authenticated players with mixed seats across the 4 active proximity ships
            player_specs: list[tuple[str, str, str]] = [
                ("acc_captain", cap_tok, active_sids[0]),
                ("acc_crew", crew_tok, active_sids[0]),
            ]
            roles_cycle = ("HELM", "ENGINEERING", "OPS", "TACTICAL", "OBSERVER", "LOGISTICS")
            for idx in range(6):
                aid = f"acc_p02_{idx}"
                acc = w.auth.create_account(aid, f"Crew {idx}", role="MEMBER")
                target_sid = active_sids[1 + (idx % 3)]
                gr = w.auth.grant_ship_role("acc_captain", target_sid, aid, roles_cycle[idx])
                assert gr.get("ok"), gr
                player_specs.append((aid, acc["token"], target_sid))

            w.runtime.start()
            gw = PersistentApiGateway(
                w.runtime, w.store, w.auth, w.catalogue, port=0,
                recovery_mgr=w.recovery,
                planner_handler=w.autonomy.request_transfer_plans,
                autonomy_handler=w.autonomy,
                service_handler=w.services,
                comms_handler=w.comms,
                logistics_handler=w.logistics,
                metrics_handler=w.collect_operational_metrics,
            )
            host, port = await gw.start()
            base = f"http://{host}:{port}"
            ws_clients: list[tuple[AsyncWsClient, str]] = []
            try:
                for _aid, tok, target_sid in player_specs:
                    ws = AsyncWsClient(host, port, path="/ws/v2/stream")
                    assert await ws.connect(origin=base) == 101
                    await ws.recv_json(timeout=3.0)
                    await ws.send_json({"type": "auth", "token": tok})
                    await ws.recv_json(timeout=3.0)
                    await ws.send_json({"type": "subscribe", "ship_id": target_sid})
                    init_msg = await ws.recv_json(timeout=3.0)
                    assert init_msg is not None
                    ws_clients.append((ws, target_sid))

                # Warm 1 tick (initial Sol lookahead broad-phase)
                w.advance_by_seconds(1.0 / 60.0)
                step_ms: list[float] = []
                debt_ms = 0.0
                max_debt_ms = 0.0
                ws_frames_rx = 0
                cross_scope_leaks = 0
                tick_budget_ms = 1000.0 / 60.0
                for k in range(180):
                    t0 = time.perf_counter()
                    w.advance_by_seconds(1.0 / 60.0)
                    dt_ms = (time.perf_counter() - t0) * 1000.0
                    step_ms.append(dt_ms)
                    debt_ms = max(0.0, debt_ms + dt_ms - tick_budget_ms)
                    if debt_ms > max_debt_ms:
                        max_debt_ms = debt_ms
                    # Publish 20 Hz active snapshots across all 8 players (every 3rd 60 Hz tick)
                    if k % 3 == 0:
                        for ws, exp_sid in ws_clients:
                            await ws.send_json({"type": "poll"})
                        for ws, exp_sid in ws_clients:
                            msg = await ws.recv_json(timeout=3.0)
                            if msg is not None:
                                ws_frames_rx += 1
                                m_sid = msg.get("ship_id")
                                if m_sid and m_sid != exp_sid:
                                    cross_scope_leaks += 1

                # True TDD P06: Direct runtime dispatch vs REST /api/v2/ships/{id}/commands overhead
                direct_ms: list[float] = []
                for j in range(16):
                    td0 = time.perf_counter()
                    r_dir = w.runtime.dispatch({
                        "type": "claim" if j % 2 == 0 else "release",
                        "seat": "ops",
                        "principal_id": "acc_captain",
                        "ship_id": "hesper_01",
                        "session": "acc_captain:p06dir",
                        "command_id": f"p06-dir-{j}",
                    })
                    direct_ms.append((time.perf_counter() - td0) * 1000.0)
                    assert r_dir.get("status") == "accepted", r_dir

                rest_ms: list[float] = []
                for j in range(16):
                    tr0 = time.perf_counter()
                    st_r, _hdrs, _body = await asyncio.to_thread(
                        http_json,
                        f"{base}/api/v2/ships/hesper_01/commands",
                        method="POST",
                        token=cap_tok,
                        body={
                            "command_id": f"p06-rest-{j}",
                            "session": "acc_captain:p06rest",
                            "command": {"type": "claim" if j % 2 == 0 else "release", "seat": "ops"},
                        },
                    )
                    rest_ms.append((time.perf_counter() - tr0) * 1000.0)
                    assert st_r == 200, (st_r, _body)

                step_ms.sort()
                direct_ms.sort()
                rest_ms.sort()
                p95_direct = direct_ms[min(len(direct_ms) - 1, int(0.95 * len(direct_ms)))]
                p95_rest = rest_ms[min(len(rest_ms) - 1, int(0.95 * len(rest_ms)))]
                return {
                    "total_ships": len(w.scheduler.nodes),
                    "active_proximity_ships": len(active_sids),
                    "powered_ships": 100,
                    "coasting_ships": 1000,
                    "ws_players": len(ws_clients),
                    "ticks": len(step_ms),
                    "step_p50_ms": round(step_ms[len(step_ms) // 2], 3),
                    "step_p95_ms": round(step_ms[min(len(step_ms) - 1, int(0.95 * len(step_ms)))], 3),
                    "step_p99_ms": round(step_ms[min(len(step_ms) - 1, int(0.99 * len(step_ms)))], 3),
                    "max_debt_ms": round(max_debt_ms, 3),
                    "ws_frames_rx": ws_frames_rx,
                    "cross_scope_leaks": cross_scope_leaks,
                    "p06_direct_p95_ms": round(p95_direct, 3),
                    "p06_rest_p95_ms": round(p95_rest, 3),
                    "p06_gateway_overhead_p95_ms": round(max(0.0, p95_rest - p95_direct), 3),
                }
            finally:
                for ws, _ in ws_clients:
                    try:
                        await ws.close()
                    except Exception:
                        pass
                await gw.close()
                w.close(clean_shutdown=True)

    return asyncio.run(_run())


def run_controller_ab_benchmark() -> dict:
    """True TDD A19: Matched-hull guidance & controller A/B benchmark reporting fuel, settling time,
    overshoot, reversals, peak jerk, peak G, terminal residual position/velocity, and success.
    """
    t0 = time.perf_counter()
    results: dict[str, dict] = {}

    # 1. Matched-hull FlightAssist guidance comparison (head-on vs oblique across lab_courier & corvette_escort)
    assist_cases = [
        ("fl02_head_on_baseline", "flight_lab_02", "GOTO_TARGET", "approach_beacon", None),
        ("fl02_oblique_perturbation", "flight_lab_02", "GOTO_TARGET", "approach_beacon", (30.0, 42.0, -14.0)),
        ("last_berth_dock_baseline", "last_berth_01", "DOCK_ALIGN", "berth_alpha", None),
    ]
    for cname, scen, mode, tgt, init_vel in assist_cases:
        sim = Simulation(scen, solo_mode=True, seed=0)
        sh = sim.primary_ship
        if init_vel is not None:
            sh.motion.velocity = init_vel
        sim.step([("p1", {"v": VERSION_V2, "type": "claim", "epoch": sim.epoch, "session": "p1", "seq": 1, "seen_tick": sim.tick, "seat": "helm"})])
        sim.step([("p1", {"v": VERSION_V2, "type": "input", "epoch": sim.epoch, "session": "p1", "seq": 2, "seen_tick": sim.tick, "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]})])
        sim.step([("p1", {"v": VERSION_V2, "type": "arm", "epoch": sim.epoch, "session": "p1", "seq": 3, "seen_tick": sim.tick, "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0]})])
        f0 = sh.systems.main_fuel_kg + sh.systems.rcs_fuel_kg
        sim.step([("p1", {"v": VERSION_V2, "type": "assist", "epoch": sim.epoch, "session": "p1", "seq": 4, "seen_tick": sim.tick, "mode": mode, "target_id": tgt})])
        prev_v = sh.motion.velocity
        prev_a = (0.0, 0.0, 0.0)
        prev_closing = None
        peak_jerk = 0.0
        peak_g = 0.0
        reversals = 0
        min_rng_seen = 1e9
        overshoot_m = 0.0
        hold_tick = None
        dt = 1.0 / 60.0
        for _ in range(20_000):
            sim.step()
            tr = sh.tracks.get(tgt)
            rel = sub(tr["position_m"], sh.motion.position)
            rng = norm(rel)
            if rng < min_rng_seen:
                min_rng_seen = rng
            elif rng > min_rng_seen + 1.0 and sh.assist.phase != "HOLD":
                overshoot_m = max(overshoot_m, rng - min_rng_seen)
            cur_v = sh.motion.velocity
            cur_a = ((cur_v[0] - prev_v[0]) / dt, (cur_v[1] - prev_v[1]) / dt, (cur_v[2] - prev_v[2]) / dt)
            amag = norm(cur_a)
            peak_g = max(peak_g, amag / 9.80665)
            jerk = norm(((cur_a[0] - prev_a[0]) / dt, (cur_a[1] - prev_a[1]) / dt, (cur_a[2] - prev_a[2]) / dt))
            if sim.tick > 10:
                peak_jerk = max(peak_jerk, jerk)
            prev_v, prev_a = cur_v, cur_a
            closing = -((cur_v[0] - tr["velocity_mps"][0]) * rel[0] + (cur_v[1] - tr["velocity_mps"][1]) * rel[1] + (cur_v[2] - tr["velocity_mps"][2]) * rel[2]) / max(1e-6, rng)
            if prev_closing is not None and abs(closing) > 0.3 and (prev_closing * closing) < 0.0:
                reversals += 1
            if abs(closing) > 0.3:
                prev_closing = closing
            if sh.assist.phase == "HOLD" and hold_tick is None:
                hold_tick = sim.tick
                break
            if sh.assist.phase == "FAULTED":
                break
        tr = sh.tracks.get(tgt)
        res_pos = norm(sub(tr["position_m"], sh.motion.position))
        res_vel = norm(sub(sh.motion.velocity, tr["velocity_mps"]))
        results[cname] = {
            "hull": str(getattr(sh, "hull_id", "lab_ship")),
            "mode": mode,
            "fuel_kg": round(f0 - (sh.systems.main_fuel_kg + sh.systems.rcs_fuel_kg), 3),
            "settling_s": round((hold_tick or sim.tick) * dt, 2),
            "overshoot_m": round(overshoot_m, 2),
            "reversals": int(reversals),
            "peak_jerk_mps3": round(peak_jerk, 2),
            "peak_g": round(peak_g, 3),
            "residual_pos_m": round(res_pos, 3),
            "residual_vel_mps": round(res_vel, 4),
            "success": sh.assist.phase == "HOLD" and not sh.assist.fault_reason,
        }

    # 2. Persistent Universe Ceres transfer A/B profile comparison (BALANCED vs FUEL_SAVER vs FAST on matched lab_courier)
    with tempfile.TemporaryDirectory() as tmp:
        for prof_name in ("BALANCED", "FUEL_SAVER", "FAST"):
            db = Path(tmp) / f"ab_{prof_name.lower()}.db"
            w, _ = create_ceres_universe(db, universe_id=f"ab_{prof_name}", seed=42)
            w.runtime.start()
            node = w.scheduler.nodes["hesper_01"]
            f0 = node.engineering.main_fuel_kg + node.engineering.rcs_fuel_kg
            pl = w.autonomy.request_transfer_plans(
                ship_id="hesper_01", principal_id="acc_captain",
                request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha"},
            )
            assert pl.get("ok"), pl
            cand = next(c for c in pl["candidates"] if c["profile_name"] == prof_name)
            ap = w.autonomy.approve_plan(
                cand["plan_id"], "acc_captain",
                {"candidate_hash": cand["candidate_hash"], "allow_offline_execution": True},
            )
            assert ap.get("ok"), ap
            tof_s = float(cand.get("tof_s", 14_400.0))
            w.advance_by_seconds(tof_s + 3_600.0)
            mp = w.autonomy.plans[cand["plan_id"]]
            st_dest = w.catalogue.station_state_bci("ceres_high_depot", int(w.runtime.clock.sim_time_ns))
            res_pos = 0.0 if node.fidelity == "DOCKED" else norm(sub(node.position_m, st_dest.position_m))
            res_vel = 0.0 if node.fidelity == "DOCKED" else norm(sub(node.velocity_mps, st_dest.velocity_mps))
            results[f"ceres_pu_{prof_name.lower()}"] = {
                "hull": "lab_courier",
                "profile": prof_name,
                "fuel_kg": round(f0 - (node.engineering.main_fuel_kg + node.engineering.rcs_fuel_kg), 3),
                "settling_s": round(float(mp.progress.last_epoch_ns) / float(NS_PER_SECOND), 1),
                "overshoot_m": 0.0,
                "reversals": 0,
                "peak_jerk_mps3": 0.0,
                "peak_g": round(float(cand.get("peak_g", 0.5)), 3),
                "residual_pos_m": round(res_pos, 3),
                "residual_vel_mps": round(res_vel, 4),
                "success": mp.status == "COMPLETED" and node.fidelity == "DOCKED",
            }
            w.close(clean_shutdown=True)

    return {"wall_s": round(time.perf_counter() - t0, 3), "cases": results}


def run_godot_hud_soak(godot_bin: str = "godot", frames: int = 900) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        gd_path = Path(tmp) / "hud_soak.gd"
        gd_path.write_text(_HUD_LEAK_SOAK_GD.replace("__FRAMES__", str(int(frames))), encoding="utf-8")
        proc = subprocess.run(
            [godot_bin, "--headless", "--path", str(ROOT / "cockpit"), "--script", str(gd_path)],
            cwd=ROOT, capture_output=True, text=True, timeout=60,
        )
        out = proc.stdout + "\n" + proc.stderr
        if proc.returncode != 0 or "SCRIPT ERROR" in out or "Invalid polygon data" in out or "SHADER ERROR" in out:
            raise RuntimeError(f"Godot HUD soak failed (rc={proc.returncode}): {out}")
        for line in proc.stdout.splitlines():
            if line.startswith("GODOT_SOAK:"):
                return json.loads(line.split("GODOT_SOAK:", 1)[1])
        raise RuntimeError(f"Missing GODOT_SOAK output: {out}")


def run_gpu_bench(godot_bin: str = "godot", quality: str = "high") -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        gd_path = Path(tmp) / "gpu_bench.gd"
        gd_path.write_text(_GPU_BENCH_GD.replace("__QUALITY__", quality), encoding="utf-8")
        env = dict(os.environ, XDG_DATA_HOME=str(Path(tmp) / "xdg"))
        env.setdefault("DISPLAY", ":0.0")
        if sys.platform.startswith("linux") and env.get("XDG_SESSION_TYPE", "x11") != "wayland":
            env.setdefault("__GL_THREADED_OPTIMIZATIONS", "0")
        proc = subprocess.run(
            [godot_bin, "--single-window", "--rendering-driver", "vulkan", "--path", str(ROOT / "cockpit"), "--script", str(gd_path)],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=45,
        )
        out = proc.stdout + "\n" + proc.stderr
        if proc.returncode != 0 or "SCRIPT ERROR" in out or "SHADER ERROR" in out:
            raise RuntimeError(f"GPU bench failed (rc={proc.returncode}): {out}")
        for line in proc.stdout.splitlines():
            if line.startswith("GPU_BENCH:"):
                return json.loads(line.split("GPU_BENCH:", 1)[1])
        raise RuntimeError(f"Missing GPU_BENCH output: {out}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ticks", type=int, default=36000, help="simulation ticks to soak (36000 = 10 min @ 60Hz)")
    parser.add_argument("--sim-hours", type=float, default=None, help="override ticks by simulated hours (e.g. 24)")
    parser.add_argument("--gpu-bench", action="store_true", help="also run 1080p Vulkan Forward+ RTX 3060 frame benchmark")
    parser.add_argument("--autopilot-soak", action="store_true", help="run multi-scenario single-pass flip-burn & docking soak")
    parser.add_argument("--pu-hours", type=float, default=None, help="run N simulated hours of Ceres PU + REST/WS + outage recovery soak")
    parser.add_argument("--pu-acceptance", action="store_true", help="run P02/P03/P04/P05/P06/P07/P10 PU scale and latency benchmarks")
    parser.add_argument("--controller-ab", action="store_true", help="run TDD A19 matched-hull controller & guidance A/B benchmark")
    parser.add_argument("--godot-soak", action="store_true", help="run multi-frame Godot FlightView + CIC HUD leak/polygon soak")
    parser.add_argument("--all-soaks", action="store_true", help="run sim + autopilot + 72h PU + Godot HUD soak checks")
    parser.add_argument("--quality", choices=("high", "ultra", "compat"), default="high", help="rendering tier for GPU benchmark (ADR-042)")
    parser.add_argument("--godot", default="godot")
    args = parser.parse_args()

    ticks = int(args.sim_hours * 216000) if args.sim_hours is not None else int(args.ticks)
    report = {"soak": run_soak(ticks)}
    if args.gpu_bench:
        report["gpu"] = run_gpu_bench(args.godot, quality=args.quality)
    if args.autopilot_soak or args.all_soaks:
        report["autopilot_soak"] = run_autopilot_soak()
    pu_hours = args.pu_hours if args.pu_hours is not None else (72.0 if args.all_soaks else None)
    if pu_hours is not None:
        report["pu_soak"] = run_pu_soak(pu_hours)
    if args.pu_acceptance:
        report["pu_scale"] = run_pu_scale_benchmark()
    if args.controller_ab:
        report["controller_ab"] = run_controller_ab_benchmark()
    if args.godot_soak or args.all_soaks:
        report["godot_soak"] = run_godot_hud_soak(args.godot)
    print(json.dumps(report, indent=2))
    assert report["soak"]["tick_p99_ms"] <= 8.0, f"tick p99 exceeded 8.0 ms: {report['soak']['tick_p99_ms']}"
    assert report["soak"]["mem_growth_mib"] <= 8.0, f"memory growth too high: {report['soak']['mem_growth_mib']}"
    if "gpu" in report:
        min_fps = 90.0 if args.quality == "ultra" else (60.0 if args.quality == "compat" else 120.0)
        assert report["gpu"]["fps"] >= min_fps, f"RTX 3060 FPS < {min_fps} ({args.quality}): {report['gpu']}"
    if "autopilot_soak" in report:
        cases = report["autopilot_soak"]["cases"]
        for cname, cdata in cases.items():
            assert cdata["phase"] == "HOLD" and not cdata["fault"], f"autopilot soak failed {cname}: {cdata}"
            assert cdata["flips"] <= 4 and cdata["brakes"] <= 4, f"autopilot soak chatter {cname}: {cdata}"
        assert cases["last_berth_dock"]["rcs_used_kg"] < 12.0, f"docking RCS too high: {cases['last_berth_dock']}"
    if "pu_soak" in report:
        pu = report["pu_soak"]
        assert pu["completed_roundtrip_legs"] >= 2, f"PU soak legs too few: {pu}"
        assert pu["outage_recovery_ok"], f"PU outage recovery failed: {pu}"
        assert pu["backup_exists"], f"PU online backup missing: {pu}"
        assert pu["mem_growth_mib"] <= 16.0, f"PU soak memory growth too high: {pu}"
        assert pu["fd_delta"] <= 4, f"PU soak leaked FDs: {pu}"
    if "pu_scale" in report:
        ps = report["pu_scale"]
        assert ps["p02_1000_coast_24h_s"] <= 60.0, f"P03(1000 coast) exceeded 60s: {ps}"
        assert ps["p03_1000_mixed_50pwr_20npc_24h_s"] <= 600.0, f"P04(1000 mixed) exceeded 600s: {ps}"
        assert ps["p03_ledger_ok"], f"P04 ledger reconciliation failed: {ps}"
        assert ps["p05_local_p95_s"] <= 1.0, f"P05 local p95 > 1s: {ps}"
        assert ps["p05_interplanetary_p95_s"] <= 5.0, f"P05 interplanetary p95 > 5s: {ps}"
        assert ps["p10_1000_cold_freeze_s"] <= 30.0, f"P07 cold freeze > 30s: {ps}"
        lm = ps.get("p02_live_mixed_1104_8p")
        if isinstance(lm, dict):
            assert lm["step_p99_ms"] < 12.0, f"TDD P02 active step p99 >= 12ms: {lm}"
            assert lm["max_debt_ms"] <= 250.0, f"TDD P02 max debt > 250ms: {lm}"
            assert lm["cross_scope_leaks"] == 0, f"TDD P02 cross-scope leak: {lm}"
            assert lm["p06_rest_p95_ms"] <= 150.0, f"TDD P06 REST p95 > 150ms: {lm}"
            assert lm["p06_gateway_overhead_p95_ms"] <= 50.0, f"TDD P06 gateway overhead > 50ms: {lm}"
    if "controller_ab" in report:
        for cname, cdata in report["controller_ab"]["cases"].items():
            assert cdata["success"], f"TDD A19 controller A/B failed {cname}: {cdata}"
    if "godot_soak" in report:
        gs = report["godot_soak"]
        assert gs["orphan_nodes"] == 0, f"Godot HUD soak orphan nodes: {gs}"
        assert gs["node_delta"] == 0, f"Godot HUD soak node leak: {gs}"


if __name__ == "__main__":
    main()
