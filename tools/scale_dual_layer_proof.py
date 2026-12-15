"""Sprint 81 (ADR-075) Live RTX 3060 Visual Proof:
Captures real Vulkan Forward+ renders demonstrating:
1. Dual-Layer Depth Renderer (Layer 2 Foreground Cockpit 0.04m..20m over Layer 1 1:1 Exterior Space 1m..250km)
   + visible Meridian forward prow + 4x Optical Target Zoom PIP at 1280x760 (1.00x & 1.45x)
2. 12x Optical Target Zoom PIP locked onto distant Corsair Raider + 640 m Ring Station ahead (1920x1080)
3. Hull-proportional ORBIT_EXTERIOR of 46 m Meridian approaching 640 m Belt Ring Station (1920x1080)
4. Hull-proportional ORBIT_EXTERIOR of 108 m Bastion Heavy Gunship (1920x1080)
5. Live FlightServer (knife_fight_01 --wire-v3 --seed 81) + ShipApiGateway verifying locked `hull_id` on track
   + live RTX 3060 Godot cockpit cycling Alt+Z optical zoom!
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.api_gateway import ShipApiGateway
from flight_lab.scale_registry import export_scale_registry

OUT_DIR = ROOT / "build" / "sprint81-scale-dual-layer-proof"


async def _spawn_server(scenario: str = "knife_fight_01", seed: int = 81) -> tuple[subprocess.Popen, int, tempfile.TemporaryDirectory]:
    tmp = tempfile.TemporaryDirectory(prefix="ssv3-s81-srv-")
    ready_file = Path(tmp.name) / "ready.json"
    proc = subprocess.Popen(
        [
            sys.executable, "-m", "flight_lab.server",
            "--scenario", scenario, "--wire-v3", "--seed", str(seed),
            "--port", "0", "--ready-file", str(ready_file),
        ],
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        if ready_file.is_file():
            return proc, int(json.loads(ready_file.read_text(encoding="utf-8"))["port"]), tmp
        if proc.poll() is not None:
            out, err = proc.communicate(timeout=2)
            raise RuntimeError(f"FlightServer exited early: {out}\n{err}")
        await asyncio.sleep(0.05)
    proc.terminate()
    raise TimeoutError("Timed out waiting for FlightServer")


def _stop_proc(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=4.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=2.0)


def _capture_gpu_scene(resolution: str, mode: str, ui_scale: float, out_name: str) -> str:
    tmp = tempfile.TemporaryDirectory(prefix=f"ssv3-s81-gpu-{mode}-")
    try:
        env = dict(os.environ)
        env["DISPLAY"] = env.get("DISPLAY", ":0.0")
        env["__GL_THREADED_OPTIMIZATIONS"] = "0"
        env["XDG_DATA_HOME"] = tmp.name
        env["S81_OUT_DIR"] = str(OUT_DIR)
        env["S81_MODE"] = mode
        env["S81_SCALE"] = f"{ui_scale:.2f}"
        env["S81_OUT_NAME"] = out_name
        cmd = [
            "godot",
            "--path", str(ROOT / "cockpit"),
            "--resolution", resolution,
            "-s", "res://tests/capture_s81_scale_gpu.gd",
        ]
        res = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=60)
        if res.returncode != 0 or "S81_GPU_SHOT_OK:" not in res.stdout:
            raise RuntimeError(f"GPU capture failed ({out_name}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
        shot = OUT_DIR / out_name
        if not shot.is_file() or shot.stat().st_size < 4000:
            raise RuntimeError(f"Missing screenshot {shot}")
        return str(shot)
    finally:
        tmp.cleanup()


def _run_live_server_godot(sim_port: int) -> str:
    tmp = tempfile.TemporaryDirectory(prefix="ssv3-s81-live-")
    try:
        shot_path = OUT_DIR / "s81_live_knife_fight_zoom_1280x760.png"
        script_path = Path(tmp.name) / "s81_live.json"
        steps = [
            {"wait": {"online": True, "stale": False, "fixture": "knife_fight_01"}, "timeout_ms": 15000},
            {"after_ms": 200, "key": "Enter", "down": True},
            {"after_ms": 90, "key": "Enter", "down": False},
            {"after_ms": 180, "key": "Enter", "down": True},
            {"after_ms": 90, "key": "Enter", "down": False, "wait": {"armed": True}, "timeout_ms": 6000},
            {"after_ms": 150, "key": "2", "down": True},
            {"after_ms": 90, "key": "2", "down": False, "wait": {"fire_control.state": "LOCKED"}, "timeout_ms": 12000},
            {"after_ms": 200, "key": "Z", "alt": True, "down": True},
            {"after_ms": 90, "key": "Z", "alt": True, "down": False},
            {"after_ms": 350, "capture": str(shot_path)},
            {"after_ms": 150, "quit": True},
        ]
        script_path.write_text(json.dumps(steps, indent=2), encoding="utf-8")
        env = dict(os.environ)
        env["DISPLAY"] = env.get("DISPLAY", ":0.0")
        env["__GL_THREADED_OPTIMIZATIONS"] = "0"
        env["XDG_DATA_HOME"] = tmp.name
        cmd = [
            "godot",
            "--path", str(ROOT / "cockpit"),
            "--resolution", "1280x760",
            "--",
            "--host", "127.0.0.1",
            "--port", str(sim_port),
            "--key-script", str(script_path),
        ]
        res = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=60)
        if res.returncode != 0:
            raise RuntimeError(f"Live Godot run failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
        if not shot_path.is_file() or shot_path.stat().st_size < 4000:
            raise RuntimeError(f"Missing live shot {shot_path}")
        return str(shot_path)
    finally:
        tmp.cleanup()


async def _run_all() -> dict:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    shots = {
        "dual_zoom4_1280x760": await asyncio.to_thread(_capture_gpu_scene, "1280x760", "dual_zoom4", 1.0, "s81_dual_zoom4_1280x760.png"),
        "dual_zoom4_1280x760_145x": await asyncio.to_thread(_capture_gpu_scene, "1280x760", "dual_zoom4", 1.45, "s81_dual_zoom4_1280x760_145x.png"),
        "dual_zoom12_1920x1080": await asyncio.to_thread(_capture_gpu_scene, "1920x1080", "dual_zoom12", 1.0, "s81_dual_zoom12_1920x1080.png"),
        "orbit_meridian_station_1920x1080": await asyncio.to_thread(_capture_gpu_scene, "1920x1080", "orbit_station", 1.0, "s81_orbit_meridian_station_1920x1080.png"),
        "orbit_bastion_1920x1080": await asyncio.to_thread(_capture_gpu_scene, "1920x1080", "orbit_bastion", 1.0, "s81_orbit_bastion_1920x1080.png"),
    }

    srv_proc, sim_port, srv_tmp = await _spawn_server("knife_fight_01", seed=81)
    gw = ShipApiGateway("127.0.0.1", sim_port, web_port=0, admin_token="s81-admin")
    try:
        await gw.start()
        shots["live_knife_fight_zoom_1280x760"] = await asyncio.to_thread(_run_live_server_godot, sim_port)
        snap = gw.ship_snapshots.get("vanguard", {})
        raider_tr = (snap.get("tracks") or {}).get("corsair_raider") or {}
        if raider_tr.get("hull_id") != "morrigan_patrol":
            raise AssertionError(f"Expected locked corsair_raider hull_id='morrigan_patrol', got {raider_tr.get('hull_id')!r}")
        live_truth = {
            "own_hull_id": snap.get("hull_id"),
            "raider_lock_quality": raider_tr.get("lock_quality"),
            "raider_hull_id": raider_tr.get("hull_id"),
            "fire_control_state": (snap.get("fire_control") or {}).get("state"),
        }
    finally:
        await gw.close()
        _stop_proc(srv_proc)
        srv_tmp.cleanup()

    report = {
        "sprint": 81,
        "registry_hulls": sorted(export_scale_registry()["hulls"].keys()),
        "shots": shots,
        "authoritative_live_truth": live_truth,
    }
    (OUT_DIR / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    rep = asyncio.run(_run_all())
    print(json.dumps(rep, indent=2))
    print("SPRINT_81_PROOF_PASS")


if __name__ == "__main__":
    main()
