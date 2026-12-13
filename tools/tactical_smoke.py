"""Live Tactical qualification and mixed Helm + Web Tactical escort, with replay."""
import argparse
import asyncio
from datetime import datetime
import json
from pathlib import Path
import subprocess
import threading

from flight_lab.api_gateway import ShipApiGateway
from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.ws_client import AsyncWsClient, http_json

ROOT = Path(__file__).resolve().parents[1]
RANGE = ("check_in", "read_kite", "report_12", "protect", "dummy", "service_check",
         "read_eng", "pause", "resume", "protect", "dummy", "stand_down")


def script(seat, choices, result):
    return [
        {"wait": {"tactical_panel_visible": True, "role": "observer"},
         "seat": {"action": "claim", "seat": seat}, "timeout_ms": 15000},
        *[{"wait": {"tactical_action_" + key: True}, "timeout_ms": 20000, "tactical": {"action": key}}
          for key in choices],
        {"wait": {"tactical_state": result}, "timeout_ms": 20000, "quit": True},
    ]


async def web_escort(gw, port, sid):
    token = gw.registry.issue_token(label="Tactical", ships=[sid], scopes=["seat:tactical"]).token
    origin = f"http://127.0.0.1:{port}"
    url = f"{origin}/api/v1/ships/{sid}/sections/tactical"
    ws = AsyncWsClient("127.0.0.1", port)
    if await ws.connect(origin=origin) != 101:
        raise RuntimeError("websocket upgrade failed")
    try:
        await ws.send_json({"type": "auth", "token": token})
        if (await ws.recv_json())["type"] != "auth_ok":
            raise RuntimeError("gateway authentication failed")
        for action in ("claim", "lark_17", "support", "rotate"):
            async with asyncio.timeout(18):
                if action == "claim":
                    payload = {"seat": "tactical"}
                else:
                    while True:
                        _, _, section = await asyncio.to_thread(http_json, url, token=token)
                        card = section["tactical"]
                        if action in dict(card["options"]) and card["owner"] == "tactical":
                            break
                        await asyncio.sleep(0.05)
                    payload = {"action": action, "serial": card["serial"]}
                await ws.send_json({"type": "cmd", "cmd_id": action, "ship_id": sid, "payload": payload,
                                    "action": "claim" if action == "claim" else "tactical"})
                while True:
                    response = await ws.recv_json(timeout=3)
                    if response.get("cmd_id") == action:
                        if not response.get("ok"):
                            raise RuntimeError(response)
                        break
        async with asyncio.timeout(18):
            while True:
                _, _, section = await asyncio.to_thread(http_json, url, token=token)
                if section["tactical"]["state"] == "SUCCESS":
                    return
                await asyncio.sleep(0.05)
    finally:
        await ws.close()


async def run_case(path, godot, fixture, seat, actions, result, *, fps=60, version=3, mixed=False):
    path.mkdir(parents=True)
    scenario = Simulation(fixture, solo_mode=not mixed)
    key_script = path / "actions.json"
    key_script.write_text(json.dumps(script(seat, actions, result)))
    trace_path = path / "server.jsonl"
    with trace_path.open("w") as trace, (path / "godot.log").open("w") as log, FlightServer(
            scenario, 0, trace=trace, wire_version=version) as server:
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        gw = ShipApiGateway("127.0.0.1", server.address[1], web_port=0) if mixed else None
        proc = None
        try:
            if gw:
                _, port = await gw.start()
            proc = subprocess.Popen([godot, "--headless", "--path", str(ROOT / "cockpit"), "--",
                                     "--host", "127.0.0.1", "--port", str(server.address[1]),
                                     "--station", seat, "--fps", str(fps), "--key-script", str(key_script)],
                                    stdout=log, stderr=subprocess.STDOUT)
            if gw:
                await web_escort(gw, port, scenario.primary_ship_id)
            status = await asyncio.to_thread(proc.wait, timeout=40)
            if status != 0 or scenario.outcome != result:
                raise RuntimeError(f"{fixture} exit {status}, {scenario.outcome}. Inspect {path}/godot.log")
        finally:
            if proc is not None and proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)
            if gw:
                await gw.close()
            server.stop()
            thread.join(timeout=3)
    ticks = replay(trace_path)
    evidence = dict(fixture=fixture, seed=scenario.seed, fps=fps, version=version, seat=seat, mixed=mixed,
                    replay_ticks=ticks, outcome=scenario.outcome, receipt=scenario.debrief["tactical"])
    if mixed:
        if not evidence["receipt"]["arrived"] or scenario._find_contact("lark_17")["position_m"][0] < 63:
            raise AssertionError("civilian did not reach the marker")
    elif evidence["receipt"]["spent"] != 10 or evidence["receipt"]["skipped"]:
        raise AssertionError("wrong qualification ledger")
    (path / "result.json").write_text(json.dumps(evidence, indent=2) + "\n")
    print(json.dumps(evidence), flush=True)


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--godot", default="godot")
    parser.add_argument("--case", choices=("range", "combined", "escort", "all"), default="all")
    args = parser.parse_args()
    root = ROOT / "build" / ("tactical-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    print(root, flush=True)
    if args.case in ("all", "range"):
        await run_case(root / "range", args.godot, "tactical_qualification_01", "tactical", RANGE,
                       "QUALIFIED", fps=30)
    if args.case in ("all", "combined"):
        await run_case(root / "combined", args.godot, "tactical_qualification_combined_01", "ops",
                       RANGE, "QUALIFIED", fps=120, version=2)
    if args.case in ("all", "escort"):
        await run_case(root / "escort", args.godot, "tactical_escort_01", "helm", ("pier", "deliver"),
                       "SUCCESS", mixed=True)


if __name__ == "__main__":
    asyncio.run(main())
