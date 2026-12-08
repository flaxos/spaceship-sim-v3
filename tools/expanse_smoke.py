"""Sprint 6 native Godot + Python verification for Expanse inertia, stealth, and subsystems."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import sys

from flight_lab.replay import replay
from .check_playback import check_playback
from .crew_smoke import _wait_for_port
from .flight_smoke import ROOT, entry, press, read_rows, run_keys, running


def check_expanse_transit(godot, output):
    # Claims helm, toggles SAS OFF (Y), yaws into raw spin coast, toggles SAS ON (Y),
    # switches radiator retract/deploy via ShipOS, runs 1.2G GOTO_TARGET, cuts, and releases.
    script = entry() + [
        press("Y"),
        press("Y", False, wait={"sas_enabled": False}, marker="sas_off"),
        press("Left"),
        {"after_ms": 250, **press("Left", False)},
        press("Y"),
        press("Y", False, wait={"sas_enabled": True}, marker="sas_on"),
        {"shipos": "claim engineering"},
        {"shipos": "radiator retract"},
        {"wait": {"radiator_deployed": False}, "marker": "rad_retracted"},
        {"shipos": "radiator deploy"},
        {"wait": {"radiator_deployed": True}, "marker": "rad_deployed"},
        press("G"),
        press("G", False, wait={"assist_mode": "GOTO_TARGET"}),
        {"wait_min": {"speed_mps": 40.0, "accel_g": 1.0}, "marker": "expanse_burn_gt_1g"},
        press("Space"),
        press("Space", False, wait={"armed": False}),
        press("Backspace"),
        press("Backspace", False),
        {"shipos": "release engineering"},
        {"wait": {"role": "observer"}, "quit": True},
    ]
    folder, ticks = run_keys(output, "expanse", script, godot, timeout=60, scenario="expanse_transit_01")
    replayed = replay(folder / "server.jsonl")
    parity = check_playback(godot, folder / "server.jsonl", output, tag="expanse-playback")
    return {"ticks": replayed, "parity": parity}


def check_encounter_v3(godot, output):
    folder = output / "encounter_v3"
    folder.mkdir(parents=True, exist_ok=True)
    server_trace = folder / "server.jsonl"
    token = "expanse6"

    helm_script = entry() + [
        {"wait": {"cm_ammo": 7}, "marker": "cm_used"},
        {"wait": {"finished": True}, "marker": "encounter_victory"},
        {"after_ms": 200, "quit": True},
    ]
    eng_script = [
        {"wait": {"role": "observer", "online": True}},
        {"wait": {"armed": True}, "seat": {"action": "claim", "seat": "engineering"}},
        {"wait": {"role": "engineering"}},
        {"engineering": {"action": "radiator_deploy", "params": {"deployed": False}}},
        {"wait": {"radiator_deployed": False}},
        {"engineering": {"action": "radiator_deploy", "params": {"deployed": True}}},
        {"wait": {"finished": True}},
        {"after_ms": 200, "quit": True},
    ]
    ops_script = [
        {"wait": {"role": "observer", "online": True}},
        {"wait": {"armed": True}, "seat": {"action": "claim", "seat": "ops"}},
        {"wait": {"role": "ops"}},
        {"ops": {"action": "sensor_mode", "params": {"mode": "ACTIVE"}}},
        {"wait": {"sensor_mode": "ACTIVE"}},
        press("M"),
        press("M", False, wait={"cm_ammo": 7}),
        {"ops": {"action": "set_policy", "params": {"policy": "ENGAGE_AUTHORIZED", "target_id": "corsair_01"}}},
        {"wait": {"finished": True}, "marker": "ops_victory"},
        {"after_ms": 200, "quit": True},
    ]

    for name, data in [("helm_keys.json", helm_script), ("eng_keys.json", eng_script), ("ops_keys.json", ops_script)]:
        (folder / name).write_text(json.dumps(data, indent=2), encoding="utf-8")

    server_cmd = [
        sys.executable, "-m", "flight_lab.host",
        "--scenario", "encounter_01", "--crew", "--join-token", token,
        "--trace", str(server_trace), "--stats", str(folder / "timing.json"),
    ]
    env = dict(os.environ, XDG_DATA_HOME=str(output / "godot-data"))
    print("Running expanse-smoke (v3 subsystem encounter + CM + stealth radiators)", flush=True)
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
            procs.append((st, running(cmd, folder / lf, env)))
        with procs[0][1] as c_helm, procs[1][1] as c_eng, procs[2][1] as c_ops:
            for name, proc in [("helm", c_helm), ("eng", c_eng), ("ops", c_ops)]:
                rc = proc.wait(timeout=45)
                if rc != 0:
                    raise RuntimeError(f"{name} exited {rc}; see {folder}")

    for lf in ("helm.log", "eng.log", "ops.log"):
        if "SCRIPT ERROR" in (folder / lf).read_text(encoding="utf-8"):
            raise ValueError(f"{lf} reported script errors")

    ticks = replay(server_trace, join_token=token)
    last = read_rows(server_trace)[-1]["snapshot"]
    if last["outcome"] != "VICTORY":
        raise ValueError(f"Expected VICTORY, got {last['outcome']}")
    return {"ticks": ticks, "outcome": last["outcome"]}


def check_orbital_skirmish(godot, output):
    # Exercises Sprint 11+12 orbital skirmish_01: [J] ORBIT_HOLD, [O] BODY_ORBIT HUD frame,
    # [Tab] target selection, fixed-forward ballistic lead ALIGN_TARGET vs maneuvering Expanse AI,
    # decoy CM flares, escort PD interception, and 30/120 FPS replay parity.
    script = entry() + [
        press("J"),
        press("J", False, wait={"assist_mode": "ORBIT_HOLD"}, marker="orbit_hold_engaged"),
        press("O"),
        press("O", False, wait={"orbit_frame": "SECTOR_INERTIAL"}),
        press("O"),
        press("O", False, wait={"orbit_frame": "BODY_ORBIT"}, marker="body_orbit_hud"),
        press("Tab"),
        press("Tab", False),
        {"shipos": "claim ops"},
        {"ops": {"action": "sensor_mode", "params": {"mode": "ACTIVE"}}},
        {"assist": {"mode": "ALIGN_TARGET", "target_id": "raider_corsair"}},
        {"ops": {"action": "set_policy", "params": {"policy": "ENGAGE_AUTHORIZED", "target_id": "raider_corsair"}}},
        {"wait": {"finished": True, "outcome": "VICTORY"}, "marker": "orbital_skirmish_victory"},
        press("Space"),
        press("Space", False, wait={"armed": False}),
        {"shipos": "release ops"},
        press("Backspace"),
        press("Backspace", False),
        {"wait": {"role": "observer"}, "quit": True},
    ]
    folder, ticks = run_keys(output, "orbital_skirmish", script, godot, timeout=60, scenario="orbital_skirmish_01")
    last = read_rows(folder / "server.jsonl")[-1]["snapshot"]
    if last.get("outcome") != "VICTORY":
        raise ValueError(f"Expected VICTORY in orbital_skirmish_01, got {last.get('outcome')}")
    replayed = replay(folder / "server.jsonl")
    parity = check_playback(godot, folder / "server.jsonl", output, tag="orbital-playback")
    return {"ticks": replayed, "outcome": last["outcome"], "parity": parity}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--godot", default="godot")
    args = parser.parse_args()
    out = ROOT / "build" / f"expanse-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}"
    out.mkdir(parents=True, exist_ok=True)
    summary = {
        "sha": __import__("subprocess").check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "clean_worktree": not __import__("subprocess").check_output(["git", "status", "--porcelain"], cwd=ROOT),
        "expanse_transit": check_expanse_transit(args.godot, out),
        "encounter_v3": check_encounter_v3(args.godot, out),
        "orbital_skirmish": check_orbital_skirmish(args.godot, out),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
