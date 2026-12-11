"""Accelerated multi-crew combat soak, Wire v=3 throughput, replay & RTX 3060 GPU benchmark (ADR-040)."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import tracemalloc

from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V3, make_v3_delta, make_v3_keyframe, strip_static_snapshot

ROOT = Path(__file__).resolve().parents[1]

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
    parser.add_argument("--quality", choices=("high", "ultra", "compat"), default="high", help="rendering tier for GPU benchmark (ADR-042)")
    parser.add_argument("--godot", default="godot")
    args = parser.parse_args()

    ticks = int(args.sim_hours * 216000) if args.sim_hours is not None else int(args.ticks)
    report = {"soak": run_soak(ticks)}
    if args.gpu_bench:
        report["gpu"] = run_gpu_bench(args.godot, quality=args.quality)
    print(json.dumps(report, indent=2))
    assert report["soak"]["tick_p99_ms"] <= 8.0, f"tick p99 exceeded 8.0 ms: {report['soak']['tick_p99_ms']}"
    assert report["soak"]["mem_growth_mib"] <= 8.0, f"memory growth too high: {report['soak']['mem_growth_mib']}"
    if "gpu" in report:
        min_fps = 90.0 if args.quality == "ultra" else (60.0 if args.quality == "compat" else 120.0)
        assert report["gpu"]["fps"] >= min_fps, f"RTX 3060 FPS < {min_fps} ({args.quality}): {report['gpu']}"


if __name__ == "__main__":
    main()
