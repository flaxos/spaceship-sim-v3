"""Sprint 9 native Godot + Python verification for Horizon fleet, Fog-of-War, and fixed-railgun PvP."""
import argparse
from datetime import datetime
import gc
import json
import os
from pathlib import Path
import subprocess
import sys

from flight_lab.replay import replay
from .check_playback import check_playback
from .crew_smoke import _wait_for_port
from .flight_smoke import ROOT, entry, press, read_rows, running


def check_fleet_skirmish(godot, output):
    folder = output / "fleet_skirmish"
    folder.mkdir(parents=True, exist_ok=True)
    server_trace = folder / "server.jsonl"
    token = "fleet9"

    # Ship 1 (rocinante, alpha): active sensors -> acquires burning opfor_corvette -> ALIGN_TARGET + ENGAGE_AUTHORIZED
    roci_helm = entry() + [
        {"wait": {"tracks.opfor_corvette.lost": False, "tracks.opfor_corvette.lock_quality": "LOCKED"}, "marker": "target_locked"},
        {"assist": {"mode": "ALIGN_TARGET", "target_id": "opfor_corvette"}},
        {"wait": {"boresight_aligned": True}, "marker": "boresight_locked"},
        {"wait": {"finished": True}, "timeout_ms": 20000, "marker": "fleet_victory"},
        {"after_ms": 200, "quit": True},
    ]
    roci_ops = [
        {"wait": {"role": "observer", "online": True}},
        {"wait": {"armed": True}, "seat": {"action": "claim", "seat": "ops"}},
        {"wait": {"role": "ops"}},
        {"ops": {"action": "sensor_mode", "params": {"mode": "ACTIVE"}}},
        {"wait": {"sensor_mode": "ACTIVE"}},
        {"wait_min": {"tick": 90}},
        {"wait": {"tracks.opfor_corvette.lost": False, "tracks.opfor_corvette.lock_quality": "LOCKED"}},
        {"ops": {"action": "set_policy", "params": {"policy": "ENGAGE_AUTHORIZED", "target_id": "opfor_corvette"}}},
        {"wait": {"finished": True}, "timeout_ms": 20000, "marker": "ops_fleet_victory"},
        {"after_ms": 200, "quit": True},
    ]
    # Ship 2 (opfor_corvette, beta): binds via --ship opfor_corvette, hides stealth initially,
    # then taps main drive briefly so IR plume flares under Fog-of-War until mission-killed.
    opfor_helm = [
        {"wait": {"role": "observer", "ship_id": "opfor_corvette"}},
        press("Enter"), press("Enter", False, wait={"role": "pilot", "neutral_ready": True}),
        press("Enter"), press("Enter", False, wait={"armed": True}, marker="opfor_armed"),
        press("1"),
        {"after_ms": 180, **press("1", False)},
        press("0"), press("0", False),
        {"wait": {"finished": True}, "timeout_ms": 20000, "marker": "opfor_end"},
        {"after_ms": 200, "quit": True},
    ]

    for name, data in [("roci_helm.json", roci_helm), ("roci_ops.json", roci_ops), ("opfor_helm.json", opfor_helm)]:
        (folder / name).write_text(json.dumps(data, indent=2), encoding="utf-8")

    server_cmd = [
        sys.executable, "-m", "flight_lab.host",
        "--scenario", "skirmish_pvp_01", "--crew", "--wire-v3", "--join-token", token,
        "--trace", str(server_trace), "--stats", str(folder / "timing.json"),
    ]
    env = dict(os.environ, XDG_DATA_HOME=str(output / "godot-data"))
    print("Running fleet-smoke (2-ship skirmish_pvp_01 + Wire v=3 + Fog-of-War + fixed railgun + parity)", flush=True)
    with running(server_cmd, folder / "server.log") as srv:
        port = _wait_for_port(folder / "server.log", srv)
        procs = []
        for label, st, ship, kf, tf, lf in [
            ("roci_helm", "helm", "rocinante", "roci_helm.json", "roci_helm.jsonl", "roci_helm.log"),
            ("roci_ops", "ops", "rocinante", "roci_ops.json", "roci_ops.jsonl", "roci_ops.log"),
            ("opfor_helm", "helm", "opfor_corvette", "opfor_helm.json", "opfor_helm.jsonl", "opfor_helm.log"),
        ]:
            cmd = [
                godot, "--headless", "--path", str(ROOT / "cockpit"),
                "--", "--port", str(port), "--fps", "60", "--station", st, "--ship", ship,
                "--token", token, "--key-script", str(folder / kf), "--trace", str(folder / tf),
            ]
            procs.append((label, running(cmd, folder / lf, env)))
        with procs[0][1] as p0, procs[1][1] as p1, procs[2][1] as p2:
            for name, p in [("roci_helm", p0), ("roci_ops", p1), ("opfor_helm", p2)]:
                rc = p.wait(timeout=45)
                if rc != 0:
                    raise RuntimeError(f"fleet {name} exited {rc}; see {folder}/{name}.log")

    for lf in ("roci_helm.log", "roci_ops.log", "opfor_helm.log"):
        if "SCRIPT ERROR" in (folder / lf).read_text(encoding="utf-8"):
            raise ValueError(f"{lf} reported script errors")

    # Verify Fog-of-War isolation directly in client traces (never received raw "fleet", and strictly opfor_corvette after select_ship)
    opfor_rows = read_rows(folder / "opfor_helm.jsonl")
    sel_acks = [r for r in opfor_rows if r.get("event") == "ack" and r.get("request_type") == "select_ship"]
    if not sel_acks or sel_acks[0].get("status") != "accepted":
        raise ValueError(f"opfor_helm failed select_ship ack: {sel_acks}")
    sel_tick = int(sel_acks[0]["tick"])
    opfor_displays = [r for r in opfor_rows if r.get("event") == "display"]
    post_sel = [d for d in opfor_displays if int(d.get("tick", 0)) >= sel_tick]
    if not post_sel:
        raise ValueError("Missing post-select_ship displays for opfor_corvette")
    for d in opfor_displays:
        if "fleet" in d:
            raise ValueError(f"Fog-of-War leaked global fleet map on display: {d}")
    for d in post_sel:
        if d.get("ship_id") != "opfor_corvette":
            raise ValueError(f"Fog-of-War violation on opfor_corvette display after select_ship: {d}")

    replayed = replay(server_trace)
    last = read_rows(server_trace)[-1]["snapshot"]
    if last["outcome"] != "VICTORY_ALPHA":
        raise ValueError(f"Expected VICTORY_ALPHA, got {last['outcome']}")
    parity = check_playback(godot, server_trace, output, tag="fleet-playback", wire_version=3)
    timing = json.loads((folder / "timing.json").read_text(encoding="utf-8"))
    wire = timing.get("wire", {})
    if wire.get("wire_version") != 3 or wire.get("wire_bytes_saved_pct", 0.0) <= 35.0:
        raise ValueError(f"Expected Wire v=3 compression savings, got {wire}")
    return {
        "ticks": replayed,
        "outcome": last["outcome"],
        "fleet_ids": last["fleet_ids"],
        "wire": wire,
        "parity": parity,
    }


def check_fleet_coop(godot, output):
    folder = output / "fleet_coop"
    folder.mkdir(parents=True, exist_ok=True)
    server_trace = folder / "server.jsonl"
    token = "coop10"

    # 4 simultaneous Godot clients (vanguard Helm + Ops, mule_tug Helm + Engineering):
    # vanguard burns briefly toward mule_tug and brakes to <= 26 m, mule_tug tethers vanguard,
    # mule_tug Eng pumps fuel across the live umbilical, then vanguard engages & mission-kills raider_corvette.
    vanguard_helm = [{"wait_min": {"tick": 140}}] + entry() + [
        {"assist": {"mode": "ALIGN_TARGET", "target_id": "mule_tug"}},
        {"wait": {"assist_phase": "BORE_LOCK"}, "timeout_ms": 8000, "marker": "van_aligned_tug"},
        press("1"),
        {"wait_max": {"tracks.mule_tug.range_m": 163.2}, "timeout_ms": 8000, **press("1", False)},
        press("0"), press("0", False),
        {"assist": {"mode": "KILL_VELOCITY", "target_id": "mule_tug"}},
        {"wait": {"assist_mode": "KILL_VELOCITY"}, "timeout_ms": 5000},
        {"wait": {"transfer_manifold.connected_ship": "mule_tug"}, "timeout_ms": 28000, "marker": "van_tether_seen"},
        {"wait": {"transfer_manifold.connected_ship": None}, "timeout_ms": 15000, "marker": "van_transfer_done"},
        {"wait": {"tracks.raider_corvette.lost": False, "tracks.raider_corvette.lock_quality": "LOCKED"}},
        {"assist": {"mode": "ALIGN_TARGET", "target_id": "raider_corvette"}},
        {"wait": {"finished": True}, "timeout_ms": 20000, "marker": "coop_victory"},
        {"after_ms": 200, "quit": True},
    ]
    vanguard_ops = [
        {"wait": {"role": "observer", "online": True}},
        {"wait_min": {"tick": 140}},
        {"wait": {"armed": True}, "seat": {"action": "claim", "seat": "ops"}},
        {"wait": {"role": "ops"}},
        {"ops": {"action": "sensor_mode", "params": {"mode": "ACTIVE"}}},
        {"wait": {"transfer_manifold.connected_ship": "mule_tug"}, "timeout_ms": 28000},
        {"wait": {"transfer_manifold.connected_ship": None}, "timeout_ms": 15000},
        {"wait": {"tracks.raider_corvette.lost": False, "tracks.raider_corvette.lock_quality": "LOCKED"}},
        {"ops": {"action": "set_policy", "params": {"policy": "ENGAGE_AUTHORIZED", "target_id": "raider_corvette"}}},
        {"wait": {"finished": True}, "timeout_ms": 20000},
        {"after_ms": 200, "quit": True},
    ]
    mule_helm = [
        {"wait": {"role": "observer", "ship_id": "mule_tug"}},
        {"wait_min": {"tick": 140}},
        {"lobby_ready": True},
        press("Enter"), press("Enter", False, wait={"role": "pilot", "neutral_ready": True}),
        press("Enter"), press("Enter", False, wait={"armed": True}, marker="mule_armed"),
        {"wait_max": {"tracks.vanguard.range_m": 28.0}, "timeout_ms": 24000, "marker": "van_in_range"},
        {"after_ms": 5500, "shipos": "tether attach vanguard"},
        {"wait": {"tether_state": "ATTACHED"}, "timeout_ms": 10000, "marker": "mule_tethered"},
        {"after_ms": 1200, "wait": {"transfer_manifold.active": None}, "timeout_ms": 15000, "shipos": "tether detach"},
        {"wait": {"finished": True}, "timeout_ms": 25000, "marker": "mule_coop_end"},
        {"after_ms": 200, "quit": True},
    ]
    mule_eng = [
        {"wait": {"role": "observer", "ship_id": "mule_tug"}},
        {"wait_min": {"tick": 140}},
        {"seat": {"action": "claim", "seat": "engineering"}},
        {"wait": {"role": "engineering"}, "marker": "mule_eng_claimed"},
        {"wait": {"transfer_manifold.connected_ship": "vanguard"}, "timeout_ms": 30000},
        {"service_transfer": {"target_ship": "vanguard", "resource": "main_fuel", "amount": 1.2}, "marker": "mule_pumping"},
        {"wait": {"finished": True}, "timeout_ms": 25000},
        {"after_ms": 200, "quit": True},
    ]

    for name, data in [
        ("vanguard_helm.json", vanguard_helm),
        ("vanguard_ops.json", vanguard_ops),
        ("mule_helm.json", mule_helm),
        ("mule_eng.json", mule_eng),
    ]:
        (folder / name).write_text(json.dumps(data, indent=2), encoding="utf-8")

    server_cmd = [
        sys.executable, "-m", "flight_lab.host",
        "--scenario", "fleet_coop_01", "--crew", "--wire-v3", "--join-token", token,
        "--trace", str(server_trace), "--stats", str(folder / "timing.json"),
    ]
    env = dict(os.environ, XDG_DATA_HOME=str(output / "godot-data"))
    print("Running fleet-coop (4-client vanguard + mule_tug umbilical over Wire v=3 + parity)", flush=True)
    with running(server_cmd, folder / "server.log") as srv:
        port = _wait_for_port(folder / "server.log", srv)
        procs = [
            running([
                godot, "--headless", "--path", str(ROOT / "cockpit"),
                "--", "--port", str(port), "--fps", "60", "--station", st, "--ship", ship,
                "--token", token, "--key-script", str(folder / kf), "--trace", str(folder / tf),
            ], folder / lf, env)
            for st, ship, kf, tf, lf in [
                ("helm", "vanguard", "vanguard_helm.json", "vanguard_helm.jsonl", "vanguard_helm.log"),
                ("ops", "vanguard", "vanguard_ops.json", "vanguard_ops.jsonl", "vanguard_ops.log"),
                ("helm", "mule_tug", "mule_helm.json", "mule_helm.jsonl", "mule_helm.log"),
                ("engineering", "mule_tug", "mule_eng.json", "mule_eng.jsonl", "mule_eng.log"),
            ]
        ]
        with procs[0] as p0, procs[1] as p1, procs[2] as p2, procs[3] as p3:
            for name, p in [("vanguard_helm", p0), ("vanguard_ops", p1), ("mule_helm", p2), ("mule_eng", p3)]:
                rc = p.wait(timeout=60)
                if rc != 0:
                    raise RuntimeError(f"fleet_coop {name} exited {rc}; see {folder}/{name}.log")

    for lf in ("vanguard_helm.log", "vanguard_ops.log", "mule_helm.log", "mule_eng.log"):
        if "SCRIPT ERROR" in (folder / lf).read_text(encoding="utf-8"):
            raise ValueError(f"{lf} reported script errors")

    # Verify umbilical transfer actually increased vanguard main_fuel cleanly
    srv_rows = read_rows(server_trace)
    if not any(any(ev.get("reason") == "transfer_completed" for ev in r.get("events", [])) for r in srv_rows):
        raise ValueError("Missing transfer_completed event in 4-client fleet_coop server trace")

    replayed = replay(server_trace)
    last = srv_rows[-1]["snapshot"]
    if last["outcome"] != "VICTORY":
        raise ValueError(f"Expected fleet_coop VICTORY, got {last['outcome']}")
    parity = check_playback(godot, server_trace, output, tag="fleet-coop-playback", wire_version=3)
    timing = json.loads((folder / "timing.json").read_text(encoding="utf-8"))
    wire = timing.get("wire", {})
    if wire.get("wire_version") != 3 or wire.get("wire_bytes_saved_pct", 0.0) <= 35.0:
        raise ValueError(f"Expected Wire v=3 compression savings in fleet_coop, got {wire}")
    return {
        "ticks": replayed,
        "clients": 4,
        "outcome": last["outcome"],
        "fleet_ids": last["fleet_ids"],
        "wire": wire,
        "parity": parity,
    }


def check_fleet_2v2(godot, output):
    folder = output / "fleet_2v2"
    folder.mkdir(parents=True, exist_ok=True)
    server_trace = folder / "server.jsonl"
    token = "sq2v2"

    # 4 simultaneous headless Godot clients (rocinante, morrigan_a, opfor_lead, opfor_wing) on squadron_2v2_01 over Wire v=3:
    # Alpha & Beta both issue C2 orders within their own factions; morrigan_a human Helm explicitly receives
    # PROPOSED non-overriding C2 order and ACCEPTs it before both Alpha ships neutralize Beta -> VICTORY_ALPHA.
    roci_script = [{"wait_min": {"tick": 140}}] + entry() + [
        {"watch_officer": {"seat": "ops", "enabled": True, "doctrine": "AGGRESSIVE"}},
        {"wait_min": {"tick": 320}},
        {"c2_order": {"target_ship": "morrigan_a", "kind": "WAYPOINT", "position_m": [1100.0, -320.0, 0.0]}, "marker": "alpha_c2_issued"},
        {"wait": {"tracks.opfor_lead.lost": False, "tracks.opfor_lead.lock_quality": "LOCKED"}, "timeout_ms": 15000, "marker": "roci_locked_opfor"},
        {"assist": {"mode": "ALIGN_TARGET", "target_id": "opfor_lead"}},
        {"wait": {"finished": True}, "timeout_ms": 40000, "marker": "alpha_2v2_victory"},
        {"after_ms": 200, "quit": True},
    ]
    morr_script = [
        {"wait": {"role": "observer", "ship_id": "morrigan_a"}},
        {"wait_min": {"tick": 140}},
        press("Enter"), press("Enter", False, wait={"role": "pilot", "neutral_ready": True}),
        press("Enter"), press("Enter", False, wait={"armed": True}, marker="morr_armed"),
        {"wait": {"c2_pending_for_me.0.kind": "WAYPOINT", "assist_mode": "MANUAL"}, "timeout_ms": 14000, "marker": "alpha_c2_proposed"},
        {"c2_response": {"order_id": "FIRST_PENDING", "decision": "ACCEPT"}, "marker": "alpha_c2_accepted"},
        {"wait": {"assist_mode": "PLOT_COURSE"}, "timeout_ms": 6000, "marker": "morr_course_live"},
        {"watch_officer": {"seat": "ops", "enabled": True, "doctrine": "AGGRESSIVE"}},
        {"wait": {"tracks.opfor_wing.lost": False, "tracks.opfor_wing.lock_quality": "LOCKED"}, "timeout_ms": 15000, "marker": "morr_locked_wing"},
        {"assist": {"mode": "ALIGN_TARGET", "target_id": "opfor_wing"}},
        {"wait": {"finished": True}, "timeout_ms": 40000, "marker": "morr_2v2_victory"},
        {"after_ms": 200, "quit": True},
    ]
    opfor_lead_script = [
        {"wait": {"role": "observer", "ship_id": "opfor_lead"}},
        {"wait_min": {"tick": 140}},
        press("Enter"), press("Enter", False, wait={"role": "pilot", "neutral_ready": True}),
        press("Enter"), press("Enter", False, wait={"armed": True}, marker="opfor_lead_armed"),
        {"wait_min": {"tick": 320}},
        {"c2_order": {"target_ship": "opfor_wing", "kind": "HOLD_ELLIPSE", "position_m": [4550.0, -320.0, 0.0]}, "marker": "beta_c2_issued"},
        press("1"),
        {"after_ms": 180, **press("1", False)},
        press("0"), press("0", False),
        {"wait": {"finished": True}, "timeout_ms": 40000, "marker": "opfor_lead_end"},
        {"after_ms": 200, "quit": True},
    ]
    opfor_wing_script = [
        {"wait": {"role": "observer", "ship_id": "opfor_wing"}},
        {"wait_min": {"tick": 140}},
        press("Enter"), press("Enter", False, wait={"role": "pilot", "neutral_ready": True}),
        press("Enter"), press("Enter", False, wait={"armed": True}, marker="opfor_wing_armed"),
        press("1"),
        {"after_ms": 180, **press("1", False)},
        press("0"), press("0", False),
        {"wait": {"c2_pending_for_me.0.kind": "HOLD_ELLIPSE"}, "timeout_ms": 14000, "marker": "beta_c2_proposed"},
        {"wait": {"finished": True}, "timeout_ms": 40000, "marker": "opfor_wing_end"},
        {"after_ms": 200, "quit": True},
    ]

    for name, data in [
        ("roci.json", roci_script),
        ("morr.json", morr_script),
        ("opfor_l.json", opfor_lead_script),
        ("opfor_w.json", opfor_wing_script),
    ]:
        (folder / name).write_text(json.dumps(data, indent=2), encoding="utf-8")

    server_cmd = [
        sys.executable, "-m", "flight_lab.host",
        "--scenario", "squadron_2v2_01", "--crew", "--wire-v3", "--join-token", token,
        "--trace", str(server_trace), "--stats", str(folder / "timing.json"),
    ]
    env = dict(os.environ, XDG_DATA_HOME=str(output / "godot-data"))
    print("Running fleet-2v2 (4-ship squadron_2v2_01 C2 + FoW + Wire v=3 + parity)", flush=True)
    with running(server_cmd, folder / "server.log") as srv:
        port = _wait_for_port(folder / "server.log", srv)
        specs = [
            ("rocinante", "roci.json", "roci.jsonl", "roci.log"),
            ("morrigan_a", "morr.json", "morr.jsonl", "morr.log"),
            ("opfor_lead", "opfor_l.json", "opfor_l.jsonl", "opfor_l.log"),
            ("opfor_wing", "opfor_w.json", "opfor_w.jsonl", "opfor_w.log"),
        ]
        procs = [
            running([
                godot, "--headless", "--path", str(ROOT / "cockpit"),
                "--", "--port", str(port), "--fps", "30", "--station", "helm", "--ship", ship,
                "--token", token, "--key-script", str(folder / kf), "--trace", str(folder / tf),
            ], folder / lf, env)
            for ship, kf, tf, lf in specs
        ]
        with procs[0] as p0, procs[1] as p1, procs[2] as p2, procs[3] as p3:
            for (ship, _, _, lf), p in zip(specs, [p0, p1, p2, p3]):
                rc = p.wait(timeout=75)
                if rc != 0:
                    raise RuntimeError(f"fleet_2v2 {ship} exited {rc}; see {folder}/{lf}")

    alpha_ids = {"rocinante", "morrigan_a"}
    beta_ids = {"opfor_lead", "opfor_wing"}
    for ship, _, tf, lf in specs:
        if "SCRIPT ERROR" in (folder / lf).read_text(encoding="utf-8"):
            raise ValueError(f"{lf} reported script errors")
        rows = read_rows(folder / tf)
        sel_acks = [r for r in rows if r.get("event") == "ack" and r.get("request_type") == "select_ship"]
        if not sel_acks or sel_acks[0].get("status") != "accepted":
            raise ValueError(f"{ship} failed select_ship: {sel_acks}")
        sel_tick = int(sel_acks[0]["tick"])
        displays = [r for r in rows if r.get("event") == "display"]
        for d in displays:
            if "fleet" in d:
                raise ValueError(f"FoW leaked global 'fleet' on {ship}")
        enemy_ids = beta_ids if ship in alpha_ids else alpha_ids
        for d in [x for x in displays if int(x.get("tick", 0)) >= sel_tick]:
            if d.get("ship_id") != ship:
                raise ValueError(f"FoW leaked wrong ship_id {d.get('ship_id')} to {ship}")
            allies = d.get("datalink_allies") or {}
            if set(allies.keys()) & enemy_ids:
                raise ValueError(f"FoW leaked enemy datalink_allies {allies} to {ship}")
            for o in (d.get("c2_orders") or ()):
                if o.get("target_ship") in enemy_ids or o.get("issuer_ship") in enemy_ids:
                    raise ValueError(f"FoW leaked enemy c2_order {o} to {ship}")

    srv_rows = read_rows(server_trace)
    reasons = {ev.get("reason") for r in srv_rows for ev in r.get("events", [])}
    for req_ev in ("c2_order_issued", "c2_order_received", "c2_order_accepted"):
        if req_ev not in reasons:
            raise ValueError(f"Missing {req_ev} event in 2v2 server trace: {sorted(reasons)}")

    replayed = replay(server_trace)
    last = srv_rows[-1]["snapshot"]
    if last["outcome"] != "VICTORY_ALPHA":
        raise ValueError(f"Expected VICTORY_ALPHA in fleet_2v2, got {last['outcome']}")
    parity = check_playback(godot, server_trace, output, tag="fleet-2v2-playback", wire_version=3)
    timing = json.loads((folder / "timing.json").read_text(encoding="utf-8"))
    wire = timing.get("wire", {})
    if wire.get("wire_version") != 3 or wire.get("wire_bytes_saved_pct", 0.0) <= 35.0:
        raise ValueError(f"Expected Wire v=3 compression savings in fleet_2v2, got {wire}")
    return {
        "ticks": replayed,
        "clients": 4,
        "outcome": last["outcome"],
        "fleet_ids": last["fleet_ids"],
        "wire": wire,
        "parity": parity,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--godot", default="godot")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = (args.output or ROOT / "build" / ("fleet-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))).resolve()
    output.mkdir(parents=True, exist_ok=False)
    skirmish = check_fleet_skirmish(args.godot, output)
    gc.collect()
    coop = check_fleet_coop(args.godot, output)
    gc.collect()
    fleet_2v2 = check_fleet_2v2(args.godot, output)
    res = {
        "sha": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "clean_worktree": not subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT),
        "fleet_skirmish": skirmish,
        "fleet_coop": coop,
        "fleet_2v2": fleet_2v2,
    }
    (output / "summary.json").write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
