"""Native Godot + loopback server verification for Sprint 2 (assist, takeover, coupled systems, ShipOS)."""
import json
import subprocess
import sys

from flight_lab.replay import replay
from flight_lab.shipos_cli import ShipOSClient
from .check_playback import check_playback
from .flight_smoke import ROOT, entry, press, read_rows, run_keys, running


def sprint2_script():
    return entry() + [
        {"shipos": "status", "marker": "shipos_status"},
        press("G"),
        press("G", False, wait={"assist_mode": "GOTO_TARGET"}),
        {"wait": {"assist_phase": "BURN"}, "marker": "assist_burn"},
        press("A"),
        press("A", False, wait={"assist_mode": "MANUAL"}),
        {"wait": {"rcs_delivered_n.1": 100.0}, "marker": "manual_takeover"},
        {"shipos": "power 50"},
        {"wait": {"reactor_cap": 0.5}, "marker": "power_capped"},
        {"shipos": "hold"},
        {"wait": {"assist_mode": "HOLD_ATTITUDE"}, "marker": "shipos_hold"},
        press("Space"),
        press("Space", False, wait={"armed": False, "assist_mode": "MANUAL", "delivered_n": 0.0}),
        {"marker": "cut_cleared"},
        {"shipos": "power 100"},
        press("Enter", wait={"neutral_ready": True}),
        press("Enter", False),
        {"wait": {"armed": True}},
        {"shipos": "killvel"},
        {"wait": {"assist_mode": "KILL_VELOCITY"}, "marker": "shipos_killvel"},
        press("Backspace"),
        press("Backspace", False),
        {"wait": {"role": "observer"}, "quit": True},
    ]


def check_shipos_cli(output):
    folder = output / "shipos-cli"
    folder.mkdir()
    server_trace = folder / "server.jsonl"
    cmd = [sys.executable, "-m", "flight_lab.server", "--scenario", "flight_lab_02", "--trace", str(server_trace)]
    with running(cmd, folder / "server.log") as proc:
        port = None
        for _ in range(100):
            if (folder / "server.log").exists():
                text = (folder / "server.log").read_text().strip()
                if text:
                    port = json.loads(text.splitlines()[0])["port"]
                    break
            __import__("time").sleep(0.02)
        if port is None or proc.poll() is not None:
            raise RuntimeError("shipos-cli server failed to start")
        client = ShipOSClient("127.0.0.1", port)
        try:
            ack_denied, _ = client.run_line("goto approach_beacon")
            if ack_denied["status"] != "denied":
                raise ValueError("observer ShipOS goto was not denied")
            client.run_line("claim helm")
            _, reply = client.run_line("status")
            if not reply or "SCENARIO flight_lab_02" not in reply["text"]:
                raise ValueError("ShipOS CLI status missing scenario")
            # Send a neutral frame then arm via ShipOS
            client.seq += 1
            from flight_lab.wire import VERSION_V2, send_frame
            client.sock.sendall(send_frame({
                "v": VERSION_V2, "type": "input", "epoch": client.epoch, "session": client.session,
                "seq": client.seq, "seen_tick": client.latest["tick"],
                "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0],
            }))
            __import__("time").sleep(0.08)
            client._pump_once()
            ack_arm, _ = client.run_line("arm")
            if ack_arm["status"] != "accepted":
                raise ValueError(f"ShipOS arm failed: {ack_arm}")
            client.run_line("goto approach_beacon")
            __import__("time").sleep(0.15)
            client.run_line("cut")
        finally:
            client.close()
    return replay(server_trace)


def check_sprint2(godot, output, graphical=False):
    folder, ticks = run_keys(
        output, "sprint2", sprint2_script(), godot,
        timeout=50, scenario="flight_lab_02", graphical=graphical,
    )
    rows = read_rows(folder / "server.jsonl")
    events = {e["reason"] for row in rows for e in row["events"]}
    required = {"claimed", "armed", "assist_engaged", "manual_takeover", "engineering_change", "cut", "released", "shipos_reply"}
    if not required <= events:
        raise ValueError(f"Sprint 2 smoke missing events: {required - events}")
    if rows[-1]["snapshot"]["mass_kg"] >= 1000.0:
        raise ValueError("Sprint 2 burn did not deplete mass")
    parity = check_playback(godot, folder / "server.jsonl", output, tag="s2-playback")
    cli_ticks = check_shipos_cli(output)
    return {
        "ticks": ticks,
        "final_mass_kg": rows[-1]["snapshot"]["mass_kg"],
        "peak_temp_k": max(r["snapshot"]["drive_temp_k"] for r in rows),
        "parity": parity,
        "shipos_cli_ticks": cli_ticks,
    }
