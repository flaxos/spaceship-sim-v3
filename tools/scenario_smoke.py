"""Sprint 5 native Godot + Python verification for rescue_01 and 3-seat encounter_01."""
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


def _compare_four_clients(helm_trace, eng_trace, ops_trace, cmd_trace):
    h = {int(r["revision"]): r for r in read_rows(helm_trace) if r["event"] == "display"}
    e = {int(r["revision"]): r for r in read_rows(eng_trace) if r["event"] == "display"}
    o = {int(r["revision"]): r for r in read_rows(ops_trace) if r["event"] == "display"}
    c = {int(r["revision"]): r for r in read_rows(cmd_trace) if r["event"] == "display"}
    common = sorted(set(h) & set(e) & set(o) & set(c))
    if not common:
        raise ValueError("4-seat clients shared zero displayed revisions")
    for rev in common:
        for f in ("position_m", "velocity_mps", "q", "policy", "sensor_mode", "seat_owners", "reactor_cap", "alert_condition"):
            if not (h[rev][f] == e[rev][f] == o[rev][f] == c[rev][f]):
                raise ValueError(f"4-seat divergence at rev {rev} {f}")
    return len(common)


def check_rescue(godot, output):
    script = entry() + [
        press("C"), press("C", False),
        press("C"), press("C", False),
        press("C"), press("C", False),
        press("G"),
        press("G", False, wait={"assist_mode": "GOTO_TARGET"}),
        {"wait": {"assist_phase": "BURN"}, "marker": "rescue_burning"},
        press("Space"),
        press("Space", False, wait={"armed": False}),
        press("Backspace"), press("Backspace", False),
        {"wait": {"role": "observer"}, "quit": True},
    ]
    folder, ticks = run_keys(output, "rescue", script, godot, timeout=45, scenario="rescue_01")
    return {"ticks": ticks}


def check_encounter_three_seats(godot, output):
    folder = output / "encounter"
    folder.mkdir(parents=True, exist_ok=True)
    server_trace = folder / "server.jsonl"
    token = "opstoken5"

    helm_script = entry() + [
        {"wait": {"policy": "ENGAGE_AUTHORIZED"}, "marker": "saw_ops_engage"},
        {"wait": {"tracks.corsair_01.lost": True}, "marker": "saw_sensor_loss"},
        {"wait": {"finished": True}, "marker": "saw_victory"},
        {"after_ms": 200, "quit": True},
    ]
    eng_script = [
        {"wait": {"role": "observer", "online": True}},
        {"wait": {"armed": True}, "seat": {"action": "claim", "seat": "engineering"}},
        {"wait": {"role": "engineering"}, "marker": "eng_claimed"},
        {"wait": {"policy": "ENGAGE_AUTHORIZED"}},
        {"engineering": {"action": "breaker", "params": {"target": "sensors", "state": "trip"}}},
        {"wait": {"tracks.corsair_01.lost": True}},
        {"engineering": {"action": "breaker", "params": {"target": "sensors", "state": "reset"}}},
        {"wait": {"finished": True}},
        {"after_ms": 200, "quit": True},
    ]
    ops_script = [
        {"wait": {"role": "observer", "online": True}},
        {"wait": {"armed": True}, "seat": {"action": "claim", "seat": "ops"}},
        {"wait": {"role": "ops"}, "marker": "ops_claimed"},
        # Cross-seat denial check: ops cannot arm helm!
        {"seat": {"action": "claim", "seat": "helm"}},
        {"ops": {"action": "sensor_mode", "params": {"mode": "ACTIVE"}}},
        {"wait": {"sensor_mode": "ACTIVE"}},
        {"ops": {"action": "set_policy", "params": {"policy": "ENGAGE_AUTHORIZED", "target_id": "corsair_01"}}},
        {"wait": {"tracks.corsair_01.lost": True}},
        {"wait": {"tracks.corsair_01.lost": False}},
        {"ops": {"action": "set_policy", "params": {"policy": "ENGAGE_AUTHORIZED", "target_id": "corsair_01"}}},
        {"wait": {"finished": True}, "marker": "ops_victory"},
        {"after_ms": 200, "quit": True},
    ]
    cmd_script = [
        {"wait": {"role": "observer", "online": True}},
        {"wait": {"armed": True}, "seat": {"action": "claim", "seat": "command"}},
        {"wait": {"role": "command"}, "marker": "cmd_claimed"},
        {"command": {"action": "battle_stations", "params": {"condition": "RED"}}},
        {"wait": {"alert_condition": "RED"}, "marker": "cmd_alert_red"},
        {"wait": {"finished": True}, "marker": "cmd_victory"},
        {"after_ms": 200, "quit": True},
    ]

    for name, data in [("helm_keys.json", helm_script), ("eng_keys.json", eng_script), ("ops_keys.json", ops_script), ("cmd_keys.json", cmd_script)]:
        (folder / name).write_text(json.dumps(data, indent=2), encoding="utf-8")

    server_cmd = [
        sys.executable, "-m", "flight_lab.host",
        "--scenario", "encounter_01", "--crew", "--join-token", token,
        "--trace", str(server_trace), "--stats", str(folder / "timing.json"),
    ]
    env = dict(os.environ, XDG_DATA_HOME=str(output / "godot-data"))
    print("Running scenario-smoke (4-seat encounter_01 via flight_lab.host)", flush=True)

    with running(server_cmd, folder / "server.log") as srv:
        port = _wait_for_port(folder / "server.log", srv)
        procs = []
        for st, kf, tf, lf in [
            ("helm", "helm_keys.json", "helm.jsonl", "helm.log"),
            ("engineering", "eng_keys.json", "eng.jsonl", "eng.log"),
            ("ops", "ops_keys.json", "ops.jsonl", "ops.log"),
            ("command", "cmd_keys.json", "cmd.jsonl", "cmd.log"),
        ]:
            cmd = [
                godot, "--headless", "--path", str(ROOT / "cockpit"),
                "--", "--port", str(port), "--fps", "60", "--station", st,
                "--token", token, "--key-script", str(folder / kf), "--trace", str(folder / tf),
            ]
            procs.append((st, lf, running(cmd, folder / lf, env)))
        with procs[0][2] as p0, procs[1][2] as p1, procs[2][2] as p2, procs[3][2] as p3:
            for name, p in [("helm", p0), ("engineering", p1), ("ops", p2), ("command", p3)]:
                if p.wait(timeout=45):
                    raise RuntimeError(f"4-seat {name} failed; see {folder}/{name}.log")

    for lf in ("helm.log", "eng.log", "ops.log", "cmd.log"):
        if "SCRIPT ERROR" in (folder / lf).read_text(encoding="utf-8"):
            raise ValueError(f"{lf} reported script errors")

    replayed = replay(server_trace)
    rows = read_rows(server_trace)
    if rows[-1]["snapshot"]["outcome"] != "VICTORY":
        raise ValueError(f"encounter did not reach VICTORY: {rows[-1]['snapshot']['outcome']}")
    shared = _compare_four_clients(folder / "helm.jsonl", folder / "eng.jsonl", folder / "ops.jsonl", folder / "cmd.jsonl")
    parity = check_playback(godot, server_trace, output, tag="encounter-playback")
    return {
        "ticks": replayed,
        "outcome": rows[-1]["snapshot"]["outcome"],
        "shared_revisions": shared,
        "parity": parity,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--godot", default="godot")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = (args.output or ROOT / "build" / ("scenario-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))).resolve()
    output.mkdir(parents=True, exist_ok=False)
    res = {
        "sha": __import__("subprocess").check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "clean_worktree": not __import__("subprocess").check_output(["git", "status", "--porcelain"], cwd=ROOT),
        "rescue": check_rescue(args.godot, output),
        "encounter": check_encounter_three_seats(args.godot, output),
    }
    (output / "summary.json").write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
