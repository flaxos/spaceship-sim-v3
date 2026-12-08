"""Sprint 7 native Godot + Python verification for 3D cockpit, standby, chat, phrase plan, RCS flip-burn, and fixed railgun."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import sys

from flight_lab.replay import replay
from .check_playback import check_playback
from .crew_smoke import _wait_for_port
from .flight_smoke import ROOT, entry, press, read_rows, run_keys, running


def check_bridge_panels_standby_phrase(godot, output):
    # Exercises CONSOLE_LOOK + ORBIT_EXTERIOR cameras (C), OpsMap3D zoom (Z),
    # THERMAL_SAFE standby + human Engineering claim yield, ShipOS chat & phrase confirm,
    # and HUD blackout leaving ShipOS live across replay & 30/120 FPS playback.
    script = entry() + [
        press("C"), press("C", False, wait={"camera_mode": "CONSOLE_LOOK"}, marker="cam_console_look"),
        press("C"), press("C", False, wait={"camera_mode": "ORBIT_EXTERIOR"}, marker="cam_orbit_ext"),
        press("C"), press("C", False),
        press("C"), press("C", False, wait={"camera_mode": "HELM_COCKPIT"}),
        press("Z"), press("Z", False, wait={"map_zoom": 2}, marker="map_zoom_100km"),
        press("Z"), press("Z", False, wait={"map_zoom": 0}, marker="map_zoom_5km"),
        {"standby": "THERMAL_SAFE"},
        {"wait": {"eng_policy": "THERMAL_SAFE"}, "marker": "standby_active"},
        {"chat": "Bridge check 5x5"},
        {"wait": {"chat_log.0.text": "Bridge check 5x5"}, "marker": "chat_synced"},
        {"shipos": "claim engineering"},
        {"wait": {"eng_policy": "MANUAL"}, "marker": "standby_yielded"},
        {"phrase": "cap power 60 and purge cooling"},
        {"wait": {"draft_plan.draft_id": 1}, "marker": "draft_visible"},
        {"confirm_draft": True},
        {"wait": {"reactor_cap": 0.6, "radiator_mode": "COOL_PURGE"}, "marker": "draft_executed"},
        {"shipos": "breaker hud trip"},
        {"wait": {"hud_bus_online": False}, "marker": "hud_blackout"},
        {"shipos": "breaker hud reset"},
        {"wait": {"hud_bus_online": True}, "marker": "hud_recovered"},
        press("Space"),
        press("Space", False, wait={"armed": False}),
        {"shipos": "release engineering"},
        press("Backspace"),
        press("Backspace", False),
        {"wait": {"role": "observer"}, "quit": True},
    ]
    folder, ticks = run_keys(output, "bridge_3d", script, godot, timeout=60, scenario="last_berth_01")
    replayed = replay(folder / "server.jsonl")
    rows = read_rows(folder / "server.jsonl")
    events = [ev["reason"] for r in rows for ev in r["events"]]
    for expected in ("eng_policy_changed", "eng_standby_yielded", "chat", "engineering_change"):
        if expected not in events:
            raise ValueError(f"bridge_3d missing event {expected!r}; got {events}")
    parity = check_playback(godot, folder / "server.jsonl", output, tag="bridge-playback")
    return {"ticks": replayed, "parity": parity}


def check_expanse_flip_and_fixed_railgun(godot, output):
    # Exercises Expanse main-drive forward burst -> RCS FLIP_RETROGRADE (B) ->
    # RCS off-boresight yaw -> Ops ALIGN_TARGET (N) -> fixed 0-deg railgun fire (P) -> VICTORY.
    folder = output / "bridge_combat"
    folder.mkdir(parents=True, exist_ok=True)
    server_trace = folder / "server.jsonl"
    token = "bridge7"

    helm_script = entry() + [
        {"wait": {"sensor_mode": "ACTIVE"}},
        # Forward main-drive momentum burst, then cut throttle & engage RCS FLIP_RETROGRADE (B)
        press("1"),
        {"after_ms": 500, **press("1", False)},
        press("0"),
        press("0", False, wait_min={"speed_mps": 1.0}),
        press("B"),
        press("B", False, wait={"assist_mode": "FLIP_RETROGRADE"}),
        {"wait": {"assist_phase": "HOLD"}, "timeout_ms": 15_000, "marker": "rcs_flip_retro_aligned"},
        # Fire manual retrograde main-drive burn while pointing -X (completing flip-and-burn)
        press("1"),
        {"after_ms": 300, **press("1", False)},
        press("0"),
        press("0", False),
        # Confirm off-boresight zero-gimbal refusal before slewing nose via ALIGN_TARGET (N) + fire (P)
        {"wait": {"boresight_aligned": False}, "marker": "off_boresight_confirmed"},
        {"chat": "Helm slewing nose on Corsair via RCS"},
        press("N"),
        press("N", False, wait={"assist_mode": "ALIGN_TARGET"}),
        {"wait": {"boresight_aligned": True}, "timeout_ms": 15_000, "marker": "rcs_bore_locked"},
        press("P"),
        press("P", False),
        {"wait": {"finished": True}, "timeout_ms": 25_000, "marker": "railgun_victory"},
        {"after_ms": 200, "quit": True},
    ]
    ops_script = [
        {"wait": {"role": "observer", "online": True}},
        {"wait": {"armed": True}, "seat": {"action": "claim", "seat": "ops"}},
        {"wait": {"role": "ops"}},
        {"ops": {"action": "sensor_mode", "params": {"mode": "ACTIVE"}}},
        {"wait": {"sensor_mode": "ACTIVE"}},
        {"wait": {"boresight_aligned": False}},
        {"ops": {"action": "set_policy", "params": {"policy": "ENGAGE_AUTHORIZED", "target_id": "corsair_01"}}},
        {"wait": {"boresight_aligned": True}, "timeout_ms": 25_000},
        {"wait": {"finished": True}, "timeout_ms": 25_000, "marker": "ops_rail_victory"},
        {"after_ms": 200, "quit": True},
    ]

    for name, data in [("helm_keys.json", helm_script), ("ops_keys.json", ops_script)]:
        (folder / name).write_text(json.dumps(data, indent=2), encoding="utf-8")

    server_cmd = [
        sys.executable, "-m", "flight_lab.host",
        "--scenario", "encounter_01", "--crew", "--join-token", token,
        "--trace", str(server_trace), "--stats", str(folder / "timing.json"),
    ]
    env = dict(os.environ, XDG_DATA_HOME=str(output / "godot-data"))
    print("Running bridge-smoke (Expanse RCS flip + zero-gimbal fixed forward railgun)", flush=True)
    with running(server_cmd, folder / "server.log") as srv:
        port = _wait_for_port(folder / "server.log", srv)
        h_cmd = [
            godot, "--headless", "--path", str(ROOT / "cockpit"),
            "--", "--port", str(port), "--fps", "60", "--station", "helm",
            "--token", token, "--key-script", str(folder / "helm_keys.json"), "--trace", str(folder / "helm.jsonl"),
        ]
        o_cmd = [
            godot, "--headless", "--path", str(ROOT / "cockpit"),
            "--", "--port", str(port), "--fps", "60", "--station", "ops",
            "--token", token, "--key-script", str(folder / "ops_keys.json"), "--trace", str(folder / "ops.jsonl"),
        ]
        with running(h_cmd, folder / "helm.log", env) as ph, running(o_cmd, folder / "ops.log", env) as po:
            if ph.wait(timeout=60) or po.wait(timeout=60):
                raise RuntimeError(f"bridge combat crew check failed; see {folder}")

    for lf in ("helm.log", "ops.log"):
        if "SCRIPT ERROR" in (folder / lf).read_text(encoding="utf-8"):
            raise ValueError(f"{lf} reported script errors")

    replayed = replay(server_trace)
    rows = read_rows(server_trace)
    events = [ev["reason"] for r in rows for ev in r["events"]]
    if "railgun_fired" not in events or "target_neutralized" not in events:
        raise ValueError(f"missing expected railgun combat events: {events}")
    parity = check_playback(godot, server_trace, output, tag="bridge-combat-playback")
    return {
        "ticks": replayed,
        "outcome": rows[-1]["snapshot"]["outcome"],
        "parity": parity,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--godot", default="godot")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = (args.output or ROOT / "build" / ("bridge-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))).resolve()
    output.mkdir(parents=True, exist_ok=False)
    res = {
        "sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "clean_worktree": not subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT),
        "bridge_3d": check_bridge_panels_standby_phrase(args.godot, output),
        "expanse_combat": check_expanse_flip_and_fixed_railgun(args.godot, output),
    }
    (output / "summary.json").write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
