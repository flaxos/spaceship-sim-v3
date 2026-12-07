"""Exercise the normal Godot scene and loopback server with injected physical-key events."""
import argparse
from contextlib import contextmanager
from datetime import datetime
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from flight_lab.replay import replay

ROOT = Path(__file__).resolve().parents[1]


def press(name, down=True, **guards):
    return dict(key=name, down=down, **guards)


def entry():
    return [press("Enter", wait={"role": "observer"}), press("Enter", False),
            press("Enter", wait={"role": "pilot", "neutral_ready": True}), press("Enter", False),
            {"marker": "armed", "wait": {"armed": True}}]


def controls():
    script = entry()
    for keys, field, unit in [(("W","S","A","D","R","F"), "rcs_delivered_n", 100.0),
                              (("E","Q","Down","Up","Left","Right"), "rate_rad_s", math.pi/6)]:
        for index, key in enumerate(keys):
            component = f"{field}.{index // 2}"
            script.extend([press(key), press(key, False, wait={component: unit * (-1)**index}),
                           {"wait": {component: 0}, "marker": f"{key} neutral"}])
    for i in range(6):
        script.extend([press("BracketRight"), press("BracketRight", False, wait={"requested": (i+1)/10})])
    script.extend([{"marker": "limited", "wait": {"delivered_n": 300, "requested": .6}},
                   press("Space"), press("Space", False, wait={"armed": False, "delivered_n": 0}),
                   press("Enter", wait={"neutral_ready": True}), press("Enter", False),
                   press("1", wait={"armed": True}), press("1", False, wait={"delivered": .3}),
                   {"focus": False}, {"wait": {"armed": False}, "focus": True},
                   press("Enter", wait={"neutral_ready": True}), press("Enter", False),
                   press("1", wait={"armed": True}), press("1", False, wait={"delivered": .3}),
                   {"disconnect": True}, {"wait": {"role": "observer", "armed": False}, "marker": "rejoined"}])
    script.extend(entry())
    script.extend([press("Backspace"), press("Backspace", False), {"wait": {"role": "observer"}, "quit": True}])
    return script


def latency_keys():
    script = entry()
    for _ in range(50):
        script.extend([press("A", wait={"rcs_delivered_n.1": 0}),
                       press("A", False, wait={"rcs_delivered_n.1": 100})])
    script.append({"wait": {"rcs_delivered_n.1": 0}, "quit": True})
    return script


def approach():
    # Durations are measured by the cockpit's monotonic clock. Inputs still
    # go through the normal keyboard path and the server's live scheduler.
    return entry() + [
        press("A", after_ms=15000), press("A", False, after_ms=5000),
        press("D", after_ms=5000), press("D", False, after_ms=5000),
        press("1"), press("1", False), press("0", after_ms=29980), press("0", False),
        press("Left"), press("Left", False, after_ms=6000),
        press("1", after_ms=83950), press("1", False), press("Space", after_ms=29980),
        press("Space", False), {"marker": "approach complete", "wait": {"finished": True}},
        {"after_ms": 121000, "quit": True},
    ]


def read_rows(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line]


@contextmanager
def running(command, log, env=None):
    with log.open("w") as handle, subprocess.Popen(command, cwd=ROOT, stdout=handle,
                                                   stderr=subprocess.STDOUT, env=env) as proc:
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


def run_keys(output, name, script, godot, *, timeout=40, ceiling=1.0, graphical=False, scenario="flight_lab_01"):
    folder = output / name
    folder.mkdir()
    if graphical:
        for step in script:
            if step.get("marker") in ("limited", "approach complete"):
                step["capture"] = str(folder/"helm.png")
    steps = folder / "keys.json"
    steps.write_text(json.dumps(script, indent=2))
    command = [sys.executable, "-m", "flight_lab.launch", "--godot", godot, "--scenario", scenario,
               "--ceiling", str(ceiling), "--server-trace", str(folder/"server.jsonl"),
               "--stats", str(folder/"timing.json")]
    if not graphical:
        command.append("--headless")
    command += ["--", "--fps", "60", "--key-script", str(steps), "--trace", str(folder/"cockpit.jsonl")]
    print(f"Running {name}", flush=True)
    env = dict(os.environ, XDG_DATA_HOME=str(output/"godot-data"))
    # A private process group allows bounded cleanup of the launcher and its children.
    with (folder/"launch.log").open("w") as log, subprocess.Popen(
            command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True) as proc:
        try:
            status = proc.wait(timeout=timeout)
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
    if status or "SCRIPT ERROR" in (folder/"launch.log").read_text():
        raise RuntimeError(f"{name} failed. See {folder/'launch.log'}")
    count = replay(folder/"server.jsonl")
    return folder, count


def measured_latency(folder):
    rows = read_rows(folder/"cockpit.jsonl")
    server = {r["tick"]: r for r in read_rows(folder/"server.jsonl")}
    samples = []
    keys = [r for r in rows if r["event"] == "key" and r["key"].upper() == "A"]
    for key in keys:
        sent = next(r for r in rows if r["event"] == "sent" and r.get("key_id") == key["key_id"])
        ack = next(r for r in rows if r["event"] == "ack" and r["seq"] == sent["seq"]
                   and r["session"] == sent["session"] and r["epoch"] == sent["epoch"])
        expected = 100 if key["down"] else 0
        boundary = server[int(ack["tick"])]
        if (ack["status"] != "accepted" or boundary["snapshot"]["rcs_delivered_n"][1] != expected
                or not any(a["seq"] == ack["seq"] and a["session"] == ack["session"] for a in boundary["acks"])):
            raise ValueError(f"key {key['key_id']} lacked an applied boundary")
        displayed = next(r for r in rows if r["event"] == "display" and r["session"] == sent["session"]
                         and r["tick"] >= ack["tick"] and r["rcs_delivered_n"][1] == expected)
        samples.append(dict(key_id=key["key_id"], seq=sent["seq"], tick=ack["tick"],
                            ack_ms=(ack["time_us"] - key["time_us"])/1000,
                            display_ms=(displayed["time_us"] - key["time_us"])/1000))
    if len(samples) != 100:
        raise ValueError(f"expected 100 measured transitions, found {len(samples)}")
    p95 = sorted(s["display_ms"] for s in samples)[94]
    (folder/"transitions.json").write_text(json.dumps(samples, indent=2))
    if p95 > 150:
        raise ValueError(f"key-to-display p95 {p95:.2f} ms exceeds 150 ms")
    return {"transitions": len(samples), "p95_ms": p95, "max_ms": max(s["display_ms"] for s in samples)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--godot", default="godot")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--approach", action="store_true", help="include the five-minute flight and cadence gate")
    parser.add_argument("--approach-only", action="store_true")
    parser.add_argument("--graphical", action="store_true", help="use a visible cockpit for live key checks")
    args = parser.parse_args()
    output = (args.output or ROOT/"build"/("flight-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))).resolve()
    output.mkdir(parents=True, exist_ok=False)
    print(output, flush=True)
    result = {"sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
              "clean_worktree": not subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT),
              "godot": subprocess.check_output([args.godot, "--version"], text=True).strip(),
              "python": sys.version.split()[0], "graphical": args.graphical,
              "fixture": "flight_lab_01", "seed": 0}
    if not args.approach_only:
        from tools.check_playback import check_playback
        from tools.check_link import check_link, check_restart
        from tools.smoke_s2 import check_sprint2
        from tools.smoke_s4 import check_sprint4
        reference = [args.godot, "--headless", "--path", str(ROOT/"cockpit"),
                     "--script", "res://tests/test_cockpit.gd"]
        env = dict(os.environ, XDG_DATA_HOME=str(output/"godot-data"))
        with (output/"reference.log").open("w") as log:
            subprocess.run(reference, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=30)
        if "SCRIPT ERROR" in (output/"reference.log").read_text():
            raise ValueError("native reference test reported script errors")
        folder, count = run_keys(output, "controls", controls(), args.godot, ceiling=.3, graphical=args.graphical)
        rows = read_rows(folder/"server.jsonl")
        required = {"cut", "disconnect", "claimed", "armed", "cap", "released"}
        if not required <= {e["reason"] for row in rows for e in row["events"]}:
            raise ValueError("missing authority or cap event")
        result["controls_replayed_ticks"] = count
        result["parity"] = check_playback(args.godot, folder/"server.jsonl", output)
        folder, _ = run_keys(output, "latency", latency_keys(), args.godot, graphical=args.graphical)
        result["latency"] = measured_latency(folder)
        result["link"] = check_link(args.godot, output)
        result["restart"] = check_restart(args.godot, output)
        result["sprint2"] = check_sprint2(args.godot, output, graphical=args.graphical)
        result["sprint4"] = check_sprint4(args.godot, output, graphical=args.graphical)
    if args.approach or args.approach_only:
        folder, count = run_keys(output, "approach", approach(), args.godot, timeout=330, graphical=args.graphical)
        stats = json.loads((folder/"timing.json").read_text())
        displays = [r for r in read_rows(folder/"cockpit.jsonl") if r["event"] == "display"]
        finish = next(r for r in displays if r["finished"])
        if displays[-1]["tick"] - displays[0]["tick"] < 18000 or stats["backlog_ticks"] or stats["step_p99_s"] >= .008:
            raise ValueError("attached cadence gate failed; inspect timing.json")
        result["approach"] = dict(ticks=count, step_p99_ms=1000*stats["step_p99_s"],
                                  max_debt_ms=1000*stats["max_debt_s"], finish_tick=finish["tick"],
                                  range_m=finish["range_m"], speed_mps=finish["speed_mps"])
    (output/"summary.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
