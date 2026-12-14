"""Sprint 76 Live RTX 3060 Visual Proof:
- MainMenu (`knife_fight_01` selected) at 1280x760 & 1920x1080
- SettingsPanel (Display Mode, Resolution, 1.45x scale, Audio Mixer) at 1280x760 & 1920x1080
- DrydockHangar (Live 6/6 Python Manifest Sync, Meridian-Class Belt Escort + Guided Missile Rack) at 1280x760 & 1920x1080
- Live FlightServer (`campaign_m14 --wire-v3`) + Native Godot bridge with CommsPanel (`F2`) showing polished Flagship Iron Crown hail.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "build" / "sprint76-proof"


def _gpu_env() -> dict[str, str]:
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    env.setdefault("__GL_THREADED_OPTIMIZATIONS", "0")
    return env


def _run_menu_capture(res: str, scale: str) -> dict:
    log_path = OUT_DIR / f"godot_menu_{res}.log"
    tmp = tempfile.TemporaryDirectory(prefix=f"ssv3-s76-menu-{res}-")
    try:
        env = _gpu_env()
        env["XDG_DATA_HOME"] = tmp.name
        cmd = [
            "godot",
            "--single-window",
            "--rendering-driver",
            "vulkan",
            "--resolution",
            res,
            "--path",
            str(ROOT / "cockpit"),
            "--script",
            "res://tests/capture_s76_menu_gpu.gd",
            "--",
            "--out-dir",
            str(OUT_DIR),
            "--tag",
            res,
            "--scale",
            scale,
        ]
        res_proc = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=60)
        log_path.write_text(res_proc.stdout + "\n--- STDERR ---\n" + res_proc.stderr, encoding="utf-8")
        if res_proc.returncode != 0 or f"S76_GPU_CAPTURE_OK:{res}" not in res_proc.stdout:
            raise RuntimeError(f"Menu GPU capture failed at {res} (rc={res_proc.returncode}):\n{res_proc.stdout}\n{res_proc.stderr}")
        if f" {res}\n" not in res_proc.stdout:
            raise AssertionError(f"Expected captured PNG resolution {res}, got:\n{res_proc.stdout}")
        return {"resolution": res, "scale": scale, "log": str(log_path.relative_to(ROOT))}
    finally:
        tmp.cleanup()


def _run_campaign_m14_comms_capture() -> dict:
    tmp = tempfile.TemporaryDirectory(prefix="ssv3-s76-m14-")
    ready_file = Path(tmp.name) / "ready.json"
    srv = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "flight_lab.server",
            "--scenario",
            "campaign_m14",
            "--wire-v3",
            "--seed",
            "76",
            "--port",
            "0",
            "--ready-file",
            str(ready_file),
        ],
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 15.0
        port = 0
        while time.monotonic() < deadline:
            if ready_file.is_file():
                port = int(json.loads(ready_file.read_text(encoding="utf-8"))["port"])
                break
            if srv.poll() is not None:
                out, err = srv.communicate(timeout=2)
                raise RuntimeError(f"campaign_m14 FlightServer exited early: {out}\n{err}")
            time.sleep(0.05)
        if not port:
            raise TimeoutError("campaign_m14 FlightServer did not become ready")

        shot_path = OUT_DIR / "campaign_m14_comms_1920x1080.png"
        script_path = Path(tmp.name) / "m14_comms_script.json"
        script_path.write_text(
            json.dumps(
                [
                    {"wait": {"online": True, "stale": False, "fixture": "campaign_m14"}, "timeout_ms": 15000},
                    {"after_ms": 1400, "key": "F2", "down": True},
                    {"after_ms": 180, "key": "F2", "down": False},
                    {"after_ms": 900, "capture": str(shot_path)},
                    {"after_ms": 150, "quit": True},
                ],
                indent=2,
            ),
            encoding="utf-8",
        )
        g_log = OUT_DIR / "godot_m14_comms_1920x1080.log"
        env = _gpu_env()
        env["XDG_DATA_HOME"] = tmp.name
        cmd = [
            "godot",
            "--single-window",
            "--rendering-driver",
            "vulkan",
            "--resolution",
            "1920x1080",
            "--path",
            str(ROOT / "cockpit"),
            "--",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--station",
            "helm",
            "--fps",
            "60",
            "--key-script",
            str(script_path),
        ]
        res_proc = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=60)
        g_log.write_text(res_proc.stdout + "\n--- STDERR ---\n" + res_proc.stderr, encoding="utf-8")
        if res_proc.returncode != 0 or not shot_path.is_file():
            raise RuntimeError(
                f"campaign_m14 comms capture failed (rc={res_proc.returncode}):\n{res_proc.stdout}\n{res_proc.stderr}"
            )
        return {"file": str(shot_path.relative_to(ROOT)), "log": str(g_log.relative_to(ROOT))}
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=5)
        except subprocess.TimeoutExpired:
            srv.kill()
        tmp.cleanup()


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    report: dict = {"captures": []}
    report["menu_1280x760"] = _run_menu_capture("1280x760", "1.0")
    report["menu_1920x1080"] = _run_menu_capture("1920x1080", "1.45")
    report["campaign_m14_comms"] = _run_campaign_m14_comms_capture()

    expected = [
        "menu_skirmish_knife_fight_1280x760.png",
        "settings_display_1280x760.png",
        "drydock_meridian_1280x760.png",
        "menu_skirmish_knife_fight_1920x1080.png",
        "settings_display_1920x1080.png",
        "drydock_meridian_1920x1080.png",
        "campaign_m14_comms_1920x1080.png",
    ]
    for name in expected:
        p = OUT_DIR / name
        if not p.is_file() or p.stat().st_size < 10_000:
            raise AssertionError(f"Expected non-empty PNG capture missing: {p}")
        report["captures"].append({"file": str(p.relative_to(ROOT)), "bytes": p.stat().st_size})

    (OUT_DIR / "proof_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"SPRINT 76 RTX 3060 VISUAL PROOF PASSED ({len(expected)} captures in {OUT_DIR.relative_to(ROOT)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
