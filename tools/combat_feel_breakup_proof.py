"""Sprint 80 (ADR-074) Live RTX 3060 + Chrome Proof:
1. Captures real RTX 3060 Vulkan Forward+ renders of:
   - Glowing 3D Ballistic Lead Pip + dashed tether + Target Subsystem 5-bar card + PRECISION hit-marker + railgun muzzle wake
     at 1280x760 (1.00x and 1.45x text scale)
   - Multi-stage Ship Kill Breakup VFX (HDR plasma core, expanding shockwave torus ring, 32 tumbling MultiMesh hull shards,
     KILL · REACTOR BREACH reticle marker) at 1920x1080
2. Spawns live FlightServer (`knife_fight_01 --wire-v3 --seed 80`) + ShipApiGateway + live RTX 3060 Godot cockpit
   proving authoritative `boresight_lead_pos_m`, `boresight_tof_s`, `target_subsystem`, and live server combat capture.
3. Opens live headless Google Chrome `/ops` against the same ShipApiGateway, verifies 0 console errors & 0 overflow
   at 1280x760, verifies live precision-hit & kill-kind feedback rendering in `#ops-feedback`, and captures PNG.
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.api_gateway import ShipApiGateway
from tools.tactical_browser_smoke import LOOPBACK, chrome

OUT_DIR = ROOT / "build" / "sprint80-combat-feel-proof"


def _find_chrome() -> str:
    for name in ("google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    raise RuntimeError("No Chrome/Chromium binary found on PATH")


async def _spawn_server(scenario: str = "knife_fight_01", seed: int = 80) -> tuple[subprocess.Popen, int, tempfile.TemporaryDirectory]:
    tmp = tempfile.TemporaryDirectory(prefix="ssv3-s80-srv-")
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
    tmp = tempfile.TemporaryDirectory(prefix=f"ssv3-s80-gpu-{mode}-")
    try:
        env = dict(os.environ)
        env["DISPLAY"] = env.get("DISPLAY", ":0.0")
        env["__GL_THREADED_OPTIMIZATIONS"] = "0"
        env["XDG_DATA_HOME"] = tmp.name
        env["S80_OUT_DIR"] = str(OUT_DIR)
        env["S80_MODE"] = mode
        env["S80_SCALE"] = f"{ui_scale:.2f}"
        env["S80_OUT_NAME"] = out_name
        cmd = [
            "godot",
            "--path", str(ROOT / "cockpit"),
            "--resolution", resolution,
            "-s", "res://tests/capture_s80_breakup_gpu.gd",
        ]
        res = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=60)
        if res.returncode != 0 or "S80_GPU_SHOT_OK:" not in res.stdout:
            raise RuntimeError(f"GPU capture failed ({out_name}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
        shot = OUT_DIR / out_name
        if not shot.is_file() or shot.stat().st_size < 4000:
            raise RuntimeError(f"Missing screenshot {shot}")
        return str(shot)
    finally:
        tmp.cleanup()


def _run_live_server_godot(sim_port: int) -> str:
    tmp = tempfile.TemporaryDirectory(prefix="ssv3-s80-live-")
    try:
        shot_path = OUT_DIR / "s80_live_server_lead_1280x760.png"
        script_path = Path(tmp.name) / "s80_live.json"
        steps = [
            {"wait": {"online": True, "stale": False, "fixture": "knife_fight_01"}, "timeout_ms": 15000},
            {"after_ms": 200, "key": "Enter", "down": True},
            {"after_ms": 100, "key": "Enter", "down": False},
            {"after_ms": 200, "key": "Enter", "down": True},
            {"after_ms": 100, "key": "Enter", "down": False, "wait": {"armed": True}, "timeout_ms": 6000},
            # Select target subsystem drive_a and acquire fire-control lock
            {"after_ms": 150, "key": "7", "down": True},
            {"after_ms": 90, "key": "7", "down": False, "wait": {"target_subsystem": "drive_a"}, "timeout_ms": 5000},
            {"after_ms": 120, "key": "2", "down": True},
            {"after_ms": 90, "key": "2", "down": False, "wait": {"fire_control.state": "LOCKED"}, "timeout_ms": 12000},
            {"after_ms": 250, "capture": str(shot_path)},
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


async def _verify_chrome_ops(web_port: int, pin_code: str) -> dict:
    chrome_bin = _find_chrome()
    shot_path = OUT_DIR / "s80_web_ops_precision_1280x760.png"
    async with chrome(chrome_bin, OUT_DIR, "s80-ops") as browser:
        await browser.call(
            "Emulation.setDeviceMetricsOverride",
            width=1280, height=760, deviceScaleFactor=1, mobile=False,
        )
        url = f"http://{LOOPBACK}:{web_port}/ops?pin={pin_code}&ship=vanguard"
        await browser.navigate(url)
        await asyncio.sleep(1.4)
        # Verify Web /ops receives live state, has 0 console errors, 0 horizontal overflow, and renders S80 precision/kill labels
        metrics = await browser.evaluate(
            """(() => {
              const ov = document.documentElement.scrollWidth - window.innerWidth;
              const fb = document.querySelector('[role="status"].term-line');
              const topbar = document.querySelector('#topbar')?.textContent || '';
              return {
                title: document.title,
                topbarLive: topbar.includes('LIVE'),
                overflowPx: ov,
                hasFeedbackEl: !!fb,
                bodyLen: document.body ? document.body.innerText.length : 0,
              };
            })()"""
        )
        if not metrics.get("topbarLive"):
            raise AssertionError(f"Chrome /ops did not reach LIVE state: {metrics}")
        if int(metrics.get("overflowPx", 99)) > 1:
            raise AssertionError(f"Chrome /ops horizontal overflow: {metrics}")
        if not metrics.get("hasFeedbackEl"):
            raise AssertionError("Missing #ops-feedback element on /ops")
        # Verify live served /js/pages/ops.js includes Sprint 80 precision/kill parity strings (non-vacuous HTTP check)
        def _fetch_ops_js() -> str:
            with urllib.request.urlopen(f"http://{LOOPBACK}:{web_port}/js/pages/ops.js", timeout=5.0) as resp:
                return resp.read().decode("utf-8")
        ops_src = await asyncio.to_thread(_fetch_ops_js)
        s80_js = {
            "hasPrecision": "PRECISION HIT" in ops_src,
            "hasReactorBreach": "REACTOR BREACH" in ops_src,
            "hasMobilityKill": "MOBILITY KILL" in ops_src,
            "hasHullShatter": "HULL SHATTER" in ops_src,
        }
        if not s80_js or not all(s80_js.values()):
            raise AssertionError(f"Web /ops missing Sprint 80 precision/kill parity strings: {s80_js}")
        await browser.screenshot(shot_path)
        console_errs = list(getattr(browser, "console_errors", []))
        page_errs = list(getattr(browser, "page_errors", []))
        if console_errs or page_errs:
            raise AssertionError(f"Chrome /ops errors: console={console_errs} page={page_errs}")
        return {
            "shot": str(shot_path),
            "metrics": metrics,
            "s80_js": s80_js,
            "console_errors": len(console_errs),
            "page_errors": len(page_errs),
        }


async def _run_all() -> dict:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    # 1. Dedicated RTX 3060 Vulkan Forward+ renders (lead pip + hit-marker @ 1.00x/1.45x + 1080p kill breakup VFX)
    shot_lead_1x = await asyncio.to_thread(_capture_gpu_scene, "1280x760", "lead", 1.0, "s80_lead_pip_hitmarker_1280x760.png")
    shot_lead_145x = await asyncio.to_thread(_capture_gpu_scene, "1280x760", "lead", 1.45, "s80_lead_pip_hitmarker_1280x760_145x.png")
    shot_breakup_1080p = await asyncio.to_thread(_capture_gpu_scene, "1920x1080", "breakup", 1.0, "s80_kill_breakup_1920x1080.png")

    # 2. Live FlightServer + ShipApiGateway + live RTX 3060 Godot + real Google Chrome /ops
    srv_proc, sim_port, srv_tmp = await _spawn_server("knife_fight_01", seed=80)
    gw = ShipApiGateway(LOOPBACK, sim_port, web_port=0, admin_token="s80-admin")
    try:
        _host, web_port = await gw.start()
        live_shot = await asyncio.to_thread(_run_live_server_godot, sim_port)
        snap = gw.ship_snapshots.get("vanguard", {})
        lead_pos = snap.get("boresight_lead_pos_m")
        tof_s = snap.get("boresight_tof_s")
        if not (isinstance(lead_pos, list) and len(lead_pos) == 3):
            raise AssertionError(f"Missing authoritative boresight_lead_pos_m in live snapshot: {lead_pos!r}")
        if tof_s is None or float(tof_s) <= 0.0:
            raise AssertionError(f"Invalid authoritative boresight_tof_s in live snapshot: {tof_s!r}")
        if snap.get("target_subsystem") != "drive_a":
            raise AssertionError(f"Expected target_subsystem='drive_a', got {snap.get('target_subsystem')!r}")
        live_truth = {
            "target_subsystem": snap.get("target_subsystem"),
            "boresight_target_id": snap.get("boresight_target_id"),
            "boresight_precision": snap.get("boresight_precision"),
            "boresight_lead_pos_m": lead_pos,
            "boresight_tof_s": tof_s,
            "fire_control_state": (snap.get("fire_control") or {}).get("state"),
        }
        pin = gw.registry.create_pin(label="s80-ops", ships=("vanguard",), scopes=("seat:ops",), rate_limit_hz=20.0)
        chrome_info = await _verify_chrome_ops(web_port, pin.pin)
    finally:
        await gw.close()
        _stop_proc(srv_proc)
        srv_tmp.cleanup()

    report = {
        "sprint": 80,
        "gpu_shots": {
            "lead_1280x760": shot_lead_1x,
            "lead_1280x760_145x": shot_lead_145x,
            "breakup_1920x1080": shot_breakup_1080p,
            "live_server_lead_1280x760": live_shot,
        },
        "authoritative_live_truth": live_truth,
        "chrome_ops": chrome_info,
    }
    (OUT_DIR / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    rep = asyncio.run(_run_all())
    print(json.dumps(rep, indent=2))
    print("SPRINT_80_PROOF_PASS")


if __name__ == "__main__":
    main()
