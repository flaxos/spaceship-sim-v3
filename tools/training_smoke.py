"""Exercise the two training flights through the native menu and local simulation.

Run with python3 -m tools.training_smoke [shakedown_00|tutorial_01].
The scripted pilot uses the keyboard path. Station actions and the ShipOS command
use the existing test signals, so this does not verify mouse operation or typing.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

from .flight_smoke import ROOT, entry, press


def tap(key, **guards):
    return [press(key, **guards), press(key, False)]


def lesson(number, timeout=10):
    return {"wait": {"shakedown.gate_id": f"M0.{number}"}, "timeout_ms": timeout * 1000}


def prompt(text):
    return {"wait": {"lesson_action": text}, "marker": text}


def training_steps(scenario):
    steps = [
        {"menu_action": {"op": "select_tab", "tab": "skirmish"}, "wait": {"menu_visible": True}},
        {"menu_action": {"op": "select_scenario", "scenario": scenario}},
        {"menu_action": {"op": "launch"}}, *entry(),
    ]
    if scenario == "tutorial_01":
        return steps + [
            *tap("G"), {"wait": {"assist_mode": "GOTO_TARGET"}},
            *tap("X", after_ms=1000), {"wait": {"assist_mode": "MANUAL"}},
            *tap("G"), {"wait": {"assist_mode": "GOTO_TARGET"}},
            {"wait": {"finished": True, "outcome": "COMPLETE", "fixture": scenario},
             "timeout_ms": 180_000, "marker": "Beacon hold complete", "quit": True},
        ]
    return steps + [
        # Cut, rearm and restore attitude hold early once. The prompt must recover.
        lesson(2), press("Left"), lesson(3), press("Left", False, after_ms=1120),
        *tap("Space"), {"wait": {"armed": False, "neutral_ready": True}},
        prompt("Press Enter to rearm the drive."), *tap("Enter"), {"wait": {"armed": True}},
        *tap("Y"), {"wait": {"sas_enabled": False}},
        *tap("Y", after_ms=450), {"wait": {"sas_enabled": True}},
        prompt("Release the arrows. Press Y to turn attitude hold off."), *tap("Y"),
        prompt("Press Y to turn attitude hold back on."), *tap("Y"),
        lesson(4), press("A"), press("A", False, wait_min={"shakedown.progress": 0.5}, timeout_ms=30_000),
        press("D"), press("D", False, wait_max={"speed_mps": 0.2}, timeout_ms=20_000),
        # Select Alpha, turn, take control, coast and brake against travel.
        lesson(5), *tap("Tab"), *tap("Tab"), {"wait": {"lesson_selected": "nav_buoy_alpha"}},
        *tap("N"), {"wait": {"assist_mode": "ALIGN_TARGET", "assist_phase": "BORE_LOCK"}, "timeout_ms": 16_000},
        *tap("X"), {"wait": {"assist_mode": "MANUAL"}},
        *tap("]"), *tap("0", wait_min={"speed_mps": 28}, timeout_ms=22_000),
        lesson(6), press("Left"), press("Left", False, wait_min={"nav_guidance.prograde_err_deg": 36}),
        lesson(7), *tap("B"), {"wait": {"assist_mode": "FLIP_RETROGRADE", "assist_phase": "HOLD"}, "timeout_ms": 18_000},
        *tap("]"), prompt("Press 0 to stop braking."), *tap("0"), {"wait": {"delivered": 0.0}},
        *tap("G"), {"wait": {"assist_mode": "GOTO_TARGET", "target_id": "nav_buoy_alpha"}},
        lesson(8, 120), prompt("Press X to cancel the approach to the other destination."),
        *tap("X"), {"wait": {"assist_mode": "MANUAL"}}, *tap("Tab"), {"wait": {"lesson_selected": "buoy_beta"}},
        *tap("G"), {"wait": {"assist_mode": "GOTO_TARGET", "target_id": "buoy_beta"}},
        # Face the return route before the heat exercise. Use the normal station claims.
        lesson(9, 195), *tap("X"), {"wait": {"assist_mode": "MANUAL"}},
        *tap("Tab"), *tap("Tab"), {"wait": {"lesson_selected": "drydock_collar_02"}},
        *tap("N"), {"wait": {"assist_phase": "BORE_LOCK"}, "timeout_ms": 18_000},
        *tap("X"), {"wait": {"assist_mode": "MANUAL"}},
        *tap("1"), *tap("0", wait_min={"drive_temp_k": 365}, timeout_ms=21_000),
        prompt("Press F6 to open Engineering."), *tap("F6"), *tap("F3"), {"wait": {"held_seats.1": "engineering"}},
        {"engineering": {"action": "radiator_deploy", "params": {"deployed": True}}},
        {"engineering": {"action": "radiator_mode", "params": {"mode": "COOL_PURGE"}}},
        {"wait": {"radiator_mode": "COOL_PURGE", "radiator_deployed": True}},
        lesson(10, 30), prompt("Press F6 to close Engineering."), *tap("F6"),
        *tap("F7"), *tap("F4"), {"wait": {"held_seats.2": "ops"}},
        {"ops": {"action": "sensor_ping", "params": {}}}, {"wait_min": {"sensor_ping_ticks": 1}},
        {"ops": {"action": "sensor_mode", "params": {"mode": "PASSIVE"}}},
        # Wait for the authoritative latch cue, then restore the display and stop drifting.
        lesson(11), *tap("F7"), {"wait": {"lesson_selected": "drydock_collar_02"}},
        *tap("I"), {"wait": {"assist_mode": "DOCK_ALIGN", "target_id": "drydock_collar_02"}},
        {"wait": {"dock_metrics.corridor_ok": True}, "timeout_ms": 218_000},
        prompt("Press L to dock at Collar 02."), *tap("L"),
        lesson(12), {"wait": {"hud_bus_online": False}}, *tap("F1"),
        {"shipos": "hud on", "after_ms": 600}, {"wait": {"hud_bus_online": True}},
        *tap("F1"), prompt("Press Enter to rearm the drive."), *tap("Enter"), {"wait": {"armed": True}},
        *tap("K"), {"wait": {"finished": True, "outcome": "CERTIFIED", "fixture": scenario,
                             "shakedown.statuses": {f"M0.{i}": "CERTIFIED" for i in range(1, 13)}},
                    "marker": "All 12 lessons passed", "timeout_ms": 15_000, "quit": True},
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", nargs="?", default="shakedown_00", choices=("shakedown_00", "tutorial_01"))
    parser.add_argument("--godot", default=os.environ.get("GODOT", "godot"))
    parser.add_argument("--trace", action="store_true", help="keep the full cockpit trace under build/")
    args = parser.parse_args()
    (ROOT / "build").mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="training-", dir=ROOT / "build"))
    print(f"Running {args.scenario} in {folder}", flush=True)
    keys = folder / "keys.json"
    keys.write_text(json.dumps(training_steps(args.scenario), indent=2))
    env = dict(os.environ, XDG_DATA_HOME=str(folder / "data"), XDG_CONFIG_HOME=str(folder / "config"))
    command = [args.godot, "--headless", "--single-window", "--path", str(ROOT / "cockpit"),
               "--", "--menu", "1", "--key-script", str(keys)]
    if args.trace:
        command.extend(["--trace", str(folder / "cockpit.jsonl")])
    process = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=640)
    log = process.stdout + process.stderr
    (folder / "godot.log").write_text(log)
    if process.returncode or "ERROR:" in log:
        raise SystemExit(log[-1800:] or f"Godot exited with status {process.returncode}")
    print(f"PASS {args.scenario}")


if __name__ == "__main__":
    main()
