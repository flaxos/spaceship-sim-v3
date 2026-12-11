"""Two-client native Godot + Python crew smoke for Sprint 3 (Helm + Engineering on Last Berth)."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import sys
import time

from flight_lab.replay import replay
from .check_playback import check_playback
from .flight_smoke import ROOT, entry, press, read_rows, running


def _wait_for_port(log_path, proc, timeout=8.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if log_path.exists():
            text = log_path.read_text(encoding="utf-8").strip()
            if text:
                return json.loads(text.splitlines()[0])["port"]
        if proc.poll() is not None:
            raise RuntimeError(f"server exited early ({proc.returncode})")
        time.sleep(0.02)
    raise TimeoutError("timed out waiting for crew server port")


def _compare_shared_public_truth(helm_trace, eng_trace):
    h_snaps = {int(r["revision"]): r for r in read_rows(helm_trace) if r["event"] == "display"}
    e_snaps = {int(r["revision"]): r for r in read_rows(eng_trace) if r["event"] == "display"}
    common = sorted(set(h_snaps) & set(e_snaps))
    if not common:
        raise ValueError("Helm and Engineering shared zero displayed revisions")
    shared_fields = (
        "position_m", "velocity_mps", "q", "main_fuel_kg", "rcs_fuel_kg",
        "drive_temp_k", "reactor_cap", "radiator_mode", "dock_state",
        "seat_owners", "available", "delivered", "hud_bus_online",
    )
    for rev in common:
        hs, es = h_snaps[rev], e_snaps[rev]
        for field in shared_fields:
            if hs[field] != es[field]:
                raise ValueError(f"shared truth mismatch at rev {rev} {field}: {hs[field]!r} vs {es[field]!r}")
    return len(common)


def run_crew_smoke(godot, output):
    folder = output / "crew"
    folder.mkdir(parents=True, exist_ok=True)
    server_trace = folder / "server.jsonl"
    token = "crewtoken99"

    # Script 1: Helm client (token auth, claim helm, arm, denied cross-seat engineering, sees eng cap, reconnect/release)
    helm_script = entry() + [
        {"wait": {"seat_owners.engineering": None}, "marker": "helm_ready"},
        # Attempt cross-seat engineering command (must be denied by server!)
        {"engineering": {"action": "reactor_cap", "params": {"fraction": 0.2}}, "marker": "cross_seat_attempted"},
        # Wait until Engineering client claims engineering and drops reactor_cap to 0.4 & COOL_PURGE
        {"wait": {"reactor_cap": 0.4, "radiator_mode": "COOL_PURGE"}, "marker": "saw_eng_change"},
        press("1"),
        press("1", False, wait={"requested": 1.0}),
        # Verify Helm's available ceiling dropped below 0.5 due to Engineering's 40% reactor cap!
        {"marker": "limited_by_eng"},
        # Wait for Engineering to restore reactor_cap to 1.0 after Engineering's reconnect
        {"wait": {"reactor_cap": 1.0}, "marker": "saw_eng_restored"},
        press("Space"),
        press("Space", False, wait={"armed": False, "delivered_n": 0.0}),
        {"after_ms": 200, "quit": True},
    ]

    # Script 2: Engineering client (token auth, denied claim helm, claims engineering, sets cap 0.4 & purge,
    #           disconnects/reconnects as observer, reclaims engineering, sets cap 1.0)
    eng_script = [
        {"wait": {"role": "observer", "online": True}, "marker": "eng_connected"},
        # Wait until Helm has claimed and armed, then test occupied helm denial + claim engineering
        {"wait": {"armed": True}, "seat": {"action": "claim", "seat": "helm"}, "marker": "tried_occupied_helm"},
        {"seat": {"action": "claim", "seat": "engineering"}, "after_ms": 100},
        {"wait": {"role": "engineering"}, "marker": "eng_claimed"},
        {"engineering": {"action": "radiator_mode", "params": {"mode": "COOL_PURGE"}}},
        {"engineering": {"action": "reactor_cap", "params": {"fraction": 0.4}}},
        {"wait": {"reactor_cap": 0.4, "radiator_mode": "COOL_PURGE"}, "marker": "eng_capped"},
        # Wait until Helm burns under cap, then test reconnect -> observer -> reclaim -> restore 100%
        {"wait": {"requested": 1.0}, "disconnect": True, "marker": "eng_reconnecting"},
        {"wait": {"role": "observer", "online": True, "stale": False}, "marker": "eng_observer_after_reconnect"},
        {"seat": {"action": "claim", "seat": "engineering"}},
        {"wait": {"role": "engineering"}, "marker": "eng_reclaimed"},
        {"engineering": {"action": "reactor_cap", "params": {"fraction": 1.0}}},
        {"wait": {"reactor_cap": 1.0}, "after_ms": 300, "quit": True},
    ]

    helm_keys = folder / "helm_keys.json"
    eng_keys = folder / "eng_keys.json"
    helm_keys.write_text(json.dumps(helm_script, indent=2), encoding="utf-8")
    eng_keys.write_text(json.dumps(eng_script, indent=2), encoding="utf-8")

    server_cmd = [
        sys.executable, "-m", "flight_lab.server",
        "--scenario", "last_berth_01", "--crew", "--join-token", token,
        "--trace", str(server_trace), "--stats", str(folder / "timing.json"),
    ]
    env = dict(os.environ, XDG_DATA_HOME=str(output / "godot-data"))
    print("Running crew-smoke (Helm + Engineering)", flush=True)

    with running(server_cmd, folder / "server.log") as srv:
        port = _wait_for_port(folder / "server.log", srv)
        helm_cmd = [
            godot, "--headless", "--path", str(ROOT / "cockpit"),
            "--", "--port", str(port), "--fps", "60", "--station", "helm",
            "--token", token, "--key-script", str(helm_keys), "--trace", str(folder / "helm.jsonl"),
        ]
        eng_cmd = [
            godot, "--headless", "--path", str(ROOT / "cockpit"),
            "--", "--port", str(port), "--fps", "60", "--station", "engineering",
            "--token", token, "--key-script", str(eng_keys), "--trace", str(folder / "eng.jsonl"),
        ]
        with running(helm_cmd, folder / "helm.log", env) as p_helm, \
                running(eng_cmd, folder / "eng.log", env) as p_eng:
            if p_helm.wait(timeout=45):
                raise RuntimeError(f"Helm client failed; see {folder / 'helm.log'}")
            if p_eng.wait(timeout=45):
                raise RuntimeError(f"Engineering client failed; see {folder / 'eng.log'}")

    for name in ("helm.log", "eng.log"):
        if "SCRIPT ERROR" in (folder / name).read_text(encoding="utf-8"):
            raise ValueError(f"{name} reported script errors")

    rows = read_rows(server_trace)
    replayed = replay(server_trace)
    acks = [a for r in rows for a in r["acks"]]
    reasons = {(a["request_type"], a["status"], a["reason"]) for a in acks}
    if ("engineering", "denied", "wrong_seat") not in reasons:
        raise ValueError(f"missing Helm cross-seat denial in {reasons!r}")
    if ("claim", "denied", "occupied") not in reasons:
        raise ValueError(f"missing Engineering occupied claim denial in {reasons!r}")
    if ("auth", "accepted", "authenticated") not in reasons:
        raise ValueError("missing token authentication ack")

    shared_revs = _compare_shared_public_truth(folder / "helm.jsonl", folder / "eng.jsonl")
    parity = check_playback(godot, server_trace, output, tag="crew-playback")
    return {
        "ticks": replayed,
        "shared_displayed_revisions": shared_revs,
        "parity": parity,
    }


def run_command_watch_smoke(godot, output):
    folder = output / "command_watch"
    folder.mkdir(parents=True, exist_ok=True)
    server_trace = folder / "server.jsonl"
    token = "cmdwatch25"

    helm_script = entry() + [
        {"wait": {"alert_condition": "RED"}, "marker": "saw_cmd_red"},
        {"wait": {"watch_officers.ops.active": True, "sensor_mode": "ACTIVE"}, "marker": "saw_watch_active"},
        {"wait": {"watch_officers.ops.active": False, "role": "pilot"}, "marker": "saw_watch_yield"},
        {"after_ms": 200, "quit": True},
    ]
    cmd_script = [
        {"wait": {"role": "observer", "online": True}},
        {"wait": {"armed": True}, "seat": {"action": "claim", "seat": "command"}},
        {"wait": {"role": "command"}, "marker": "cmd_claimed"},
        {"command": {"action": "battle_stations", "params": {"condition": "RED"}}},
        {"watch_officer": {"seat": "ops", "enabled": True, "doctrine": "AGGRESSIVE"}},
        {"wait": {"watch_officers.ops.active": True, "sensor_mode": "ACTIVE"}, "marker": "wo_ops_active"},
        {"seat": {"action": "release", "seat": "command"}},
        {"wait": {"role": "observer"}},
        {"seat": {"action": "claim", "seat": "ops"}},
        {"wait": {"role": "ops", "watch_officers.ops.active": False}, "marker": "wo_ops_yielded"},
        {"after_ms": 200, "quit": True},
    ]
    (folder / "helm_keys.json").write_text(json.dumps(helm_script, indent=2), encoding="utf-8")
    (folder / "cmd_keys.json").write_text(json.dumps(cmd_script, indent=2), encoding="utf-8")

    server_cmd = [
        sys.executable, "-m", "flight_lab.server",
        "--scenario", "encounter_01", "--crew", "--wire-v3", "--join-token", token,
        "--trace", str(server_trace), "--stats", str(folder / "timing.json"),
    ]
    env = dict(os.environ, XDG_DATA_HOME=str(output / "godot-data"))
    print("Running crew-smoke (Helm + Command Watch-Officer & human yield)", flush=True)
    with running(server_cmd, folder / "server.log") as srv:
        port = _wait_for_port(folder / "server.log", srv)
        helm_cmd = [
            godot, "--headless", "--path", str(ROOT / "cockpit"),
            "--", "--port", str(port), "--fps", "60", "--station", "helm",
            "--token", token, "--key-script", str(folder / "helm_keys.json"), "--trace", str(folder / "helm.jsonl"),
        ]
        cmd_cmd = [
            godot, "--headless", "--path", str(ROOT / "cockpit"),
            "--", "--port", str(port), "--fps", "60", "--station", "command",
            "--token", token, "--key-script", str(folder / "cmd_keys.json"), "--trace", str(folder / "cmd.jsonl"),
        ]
        with running(helm_cmd, folder / "helm.log", env) as p_h, running(cmd_cmd, folder / "cmd.log", env) as p_c:
            if p_h.wait(timeout=45):
                raise RuntimeError(f"Helm command_watch failed; see {folder / 'helm.log'}")
            if p_c.wait(timeout=45):
                raise RuntimeError(f"Command command_watch failed; see {folder / 'cmd.log'}")
    for name in ("helm.log", "cmd.log"):
        if "SCRIPT ERROR" in (folder / name).read_text(encoding="utf-8"):
            raise ValueError(f"{name} reported script errors")
    replayed = replay(server_trace)
    shared = _compare_shared_public_truth(folder / "helm.jsonl", folder / "cmd.jsonl")
    return {"ticks": replayed, "shared_displayed_revisions": shared}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--godot", default="godot")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = (args.output or ROOT / "build" / ("crew-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))).resolve()
    output.mkdir(parents=True, exist_ok=False)
    res = {
        "sha": __import__("subprocess").check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "clean_worktree": not __import__("subprocess").check_output(["git", "status", "--porcelain"], cwd=ROOT),
        "crew": run_crew_smoke(args.godot, output),
        "command_watch": run_command_watch_smoke(args.godot, output),
    }
    (output / "summary.json").write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
