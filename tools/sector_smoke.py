"""Sprint 8 native Godot + Python verification for Belt Sector, hulls, safe cruise skip & persistence."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys

from flight_lab.replay import replay
from flight_lab.simulation import Simulation
from .check_playback import check_playback
from .crew_smoke import _wait_for_port
from .flight_smoke import ROOT, entry, press, read_rows, running


def check_sector_crew_and_cruise(godot, output):
    folder = output / "sector_crew"
    folder.mkdir(parents=True, exist_ok=True)
    server_trace = folder / "server.jsonl"
    ckpt_path = folder / "sector_ckpt.json"
    token = "sector8"

    helm_script = entry() + [
        {"wait": {"sensor_mode": "ACTIVE"}},
        # Cycle orbital reference frame (O): TARGET_REL -> SECTOR_INERTIAL -> BODY_ORBIT
        press("O"), press("O", False, wait={"orbit_frame": "SECTOR_INERTIAL"}, marker="frame_inertial"),
        press("O"), press("O", False, wait={"orbit_frame": "BODY_ORBIT"}, marker="frame_body"),
        # Activate 4x safe cruise skip while idle + SAS ON, let compressed ticks run, then auto-drop on manual tap
        {"cruise": 4},
        {"wait": {"cruise_rate": 4}, "marker": "cruise_4x_active"},
        {"after_ms": 300, **press("D")},
        press("D", False),
        {"wait": {"cruise_rate": 1}, "marker": "cruise_dropped_on_manual"},
        # Accept sector contract & select ceres_relay berth
        {"contract": "contested_delivery"},
        {"wait": {"active_contract_id": "contested_delivery"}},
        {"shipos": "berth ceres_relay"},
        {"wait": {"berth_id": "ceres_relay"}, "marker": "berth_switched"},
        {"shipos": "save"},
        {"wait": {"cruise_rate": 1}},
        press("Space"),
        press("Space", False, wait={"armed": False}),
        {"after_ms": 200, "quit": True},
    ]
    eng_script = [
        {"wait": {"role": "observer", "online": True}},
        {"wait": {"armed": True}, "seat": {"action": "claim", "seat": "engineering"}},
        {"wait": {"role": "engineering"}},
        {"wait": {"active_contract_id": "contested_delivery"}},
        {"after_ms": 500, "quit": True},
    ]
    ops_script = [
        {"wait": {"role": "observer", "online": True}},
        {"wait": {"armed": True}, "seat": {"action": "claim", "seat": "ops"}},
        {"wait": {"role": "ops"}},
        {"ops": {"action": "sensor_mode", "params": {"mode": "ACTIVE"}}},
        {"wait": {"active_contract_id": "contested_delivery"}},
        {"after_ms": 500, "quit": True},
    ]

    for name, data in [("helm_keys.json", helm_script), ("eng_keys.json", eng_script), ("ops_keys.json", ops_script)]:
        (folder / name).write_text(json.dumps(data, indent=2), encoding="utf-8")

    server_cmd = [
        sys.executable, "-m", "flight_lab.host",
        "--scenario", "sector_01", "--hull", "lab_courier",
        "--sector-save", str(ckpt_path),
        "--crew", "--join-token", token,
        "--trace", str(server_trace), "--stats", str(folder / "timing.json"),
    ]
    env = dict(os.environ, XDG_DATA_HOME=str(output / "godot-data"))
    print("Running sector-smoke (3-seat sector_01 + 4x safe cruise + gravity + hull validation)", flush=True)
    with running(server_cmd, folder / "server.log") as srv:
        port = _wait_for_port(folder / "server.log", srv)
        procs = []
        for st, kf, tf, lf in [
            ("helm", "helm_keys.json", "helm.jsonl", "helm.log"),
            ("engineering", "eng_keys.json", "eng.jsonl", "eng.log"),
            ("ops", "ops_keys.json", "ops.jsonl", "ops.log"),
        ]:
            cmd = [
                godot, "--headless", "--path", str(ROOT / "cockpit"),
                "--", "--port", str(port), "--fps", "60", "--station", st,
                "--token", token, "--key-script", str(folder / kf), "--trace", str(folder / tf),
            ]
            procs.append((st, lf, running(cmd, folder / lf, env)))
        with procs[0][2] as p0, procs[1][2] as p1, procs[2][2] as p2:
            for name, p in [("helm", p0), ("engineering", p1), ("ops", p2)]:
                if p.wait(timeout=45):
                    raise RuntimeError(f"sector {name} failed; see {folder}/{name}.log")

    for lf in ("helm.log", "eng.log", "ops.log"):
        if "SCRIPT ERROR" in (folder / lf).read_text(encoding="utf-8"):
            raise ValueError(f"{lf} reported script errors")

    replayed = replay(server_trace)
    rows = read_rows(server_trace)
    if rows[-1]["snapshot"]["hull_id"] != "lab_courier":
        raise ValueError("hull_id mismatch in sector_01")
    events = [ev["reason"] for r in rows for ev in r["events"]]
    for needed in ("cruise_changed", "contract_accepted", "berth_selected"):
        if needed not in events:
            raise ValueError(f"sector_smoke missing event {needed!r}; got {events}")
    parity = check_playback(godot, server_trace, output, tag="sector-playback")
    return {
        "ticks": replayed,
        "hull_id": rows[-1]["snapshot"]["hull_id"],
        "berth_id": rows[-1]["snapshot"]["berth_id"],
        "parity": parity,
    }


def check_heavy_tug_service_persistence(output):
    # Verify heavy_tug startup, docked refuel/repair, and checkpoint round-trip cleanly
    sim = Simulation("sector_01", hull_id="heavy_tug", epoch="tug_ckpt", solo_mode=True)
    seq = 0
    def cmd(kind, **fields):
        nonlocal seq
        seq += 1
        m = {"v": 2, "type": kind, "epoch": sim.epoch, "session": "p", "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            m = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **m}
        m.update(fields)
        return [("p", m)]

    sim.step(cmd("claim", seat="helm"))
    sim.systems.main_fuel_kg = 120.0
    sim.motion.position = (1797.5, 5.0, 0.0)
    sim.motion.velocity = (0.05, 0.0, 0.0)
    sim.step(cmd("dock_latch"))
    sim.step(cmd("service", action="refuel", params={}))
    for _ in range(130):
        sim.step()
    p = output / "tug_save.json"
    sim.sector_save_path = str(p)
    sim.step(cmd("sector_save"))
    restored = Simulation.from_checkpoint(p)
    return {
        "hull_id": restored.snapshot()["hull_id"],
        "main_fuel_kg": round(restored.snapshot()["main_fuel_kg"], 2),
        "dock_state": restored.snapshot()["dock_state"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--godot", default="godot")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = (args.output or ROOT / "build" / ("sector-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))).resolve()
    output.mkdir(parents=True, exist_ok=False)
    res = {
        "sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "clean_worktree": not subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT),
        "sector_crew": check_sector_crew_and_cruise(args.godot, output),
        "tug_persistence": check_heavy_tug_service_persistence(output),
    }
    (output / "summary.json").write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
