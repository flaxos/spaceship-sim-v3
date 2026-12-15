"""Live Godot Tactical checks and optional progression through Sprints 52–66."""
import argparse
import asyncio
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
from math import dist, isclose
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time

from flight_lab.api_gateway import ShipApiGateway
from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.ws_client import AsyncWsClient, http_json

ROOT = Path(__file__).resolve().parents[1]
RANGE = ("check_in", "read_kite", "report_12", "protect", "dummy", "service_check",
         "read_eng", "pause", "resume", "protect", "dummy", "stand_down")
HAUL = ("approach", "tow", "grapple", "reel", "south")
FAMILIES = tuple(action for family in ("rocket", "missile", "torpedo")
                 for action in (f"inspect_{family}", "issue_loan", f"match_{family}", "return_loan"))
GODOT_ERROR = re.compile(r"^\s*(?:SCRIPT ERROR|ERROR|FATAL|Parse Error)\s*:", re.MULTILINE)
WAIT_MS = 25_000


@dataclass(frozen=True)
class Case:
    fixture: str
    choices: tuple
    outcome: str
    receipt: dict
    seat: str = "tactical"
    fps: int = 60
    version: int = 3
    mixed: bool = False


def key(name, wait=None):
    return (
        {"wait": wait or {}, "timeout_ms": WAIT_MS, "key": name, "down": True},
        {"key": name, "down": False},
    )


GATES_52 = {"spent": 10, "protection": 2, "dummy": 2, "interruptions": 1,
            "stood_down": True, "skipped": [], "replays": 0}
HANDOFF_66 = (
    *key("Backspace", {"ship_id": "meridian", "tactical_stage": "Relief watch"}),
    *key("F10", {"ship_id": "meridian", "held_seats": []}),
    {"wait": {"ship_id": "resolute", "held_seats": [], "role": "observer"},
     "seat": {"action": "claim", "seat": "tactical"}, "timeout_ms": WAIT_MS},
)
PROGRESSION = (
    Case("tactical_qualification_01", RANGE, "QUALIFIED", GATES_52, fps=30),
    Case("tactical_qualification_combined_01", RANGE, "QUALIFIED", GATES_52,
         seat="ops", fps=120, version=2),
    Case("tactical_escort_01", ("pier", "deliver"), "SUCCESS",
         {"civilian": "lark_17", "people": 18, "disembarked": 18, "destination": "pier", "arrived": True,
          "crew": "relieved", "duty": "delivered", "reserve": 0}, seat="helm", mixed=True),
    Case("tactical_watch_01", ("annotate", "inspect", "bookmark",
                              *key("Backspace", {"tactical_step": 4, "held_seats": ["tactical"]})),
         "WATCH_RETURNED", {"cost": 1, "reply": "inspect", "returned": True}),
    Case("thermal_debt_01", ("baseline", "request", "grant", "ack", "close"), "RECOVERED",
         {"decision": "partial", "requested": 20, "acknowledged": True, "crew": "priority"}),
    Case("quiet_passage_01", ("sign", "sample", "file", "approve"), "EXCEPTION",
         {"events": 1, "filed": True, "verdict": "EXCEPTION", "fee": 0, "source": "instructor"}),
    Case("bad_reception_01", ("compare", "review", "reserve", "voucher", "continue"), "CONFIRMED",
         {"incident": "DL-37", "channel": "confirmed", "stores": 1, "support": "ready",
          "decision": "continue", "cost": 4}),
    Case("reserve_watch_01", ("both", "ack", "refresh", "relieve", "return"), "RETURNED",
         {"feed": "live", "service": "ready", "crew": "ready", "relief": True, "acknowledged": True}),
    Case("drydock_fit_01", ("import_preset", "quote_winch", "cancel_quote", "quote_loan",
                           "confirm_quote", "inspect_fit", "return_loan"), "ORDER_SETTLED", {"credits": 36}),
    Case("family_trials_01", FAMILIES, "STOCK_RETURNED", {}),
    Case("variant_trials_01", ("read_unguided", "delegate_review", "close_review",
                               "verify_review", "migrate_record"), "RECORD_VERIFIED",
         {"delegation.status": "Closed by owner", "migration.id": "FV-14", "migration.label": "Torpedo · Standard"}),
    Case("mount_trials_01", ("inspect_canopy", "fixed", "inspect_deck", "fixed", "inspect_cic",
                             "gimbal", "inspect_tug", "absent", "manifest", "verify"),
         "SURVEY_SIGNED", {"survey.tug.mount": "Absent", "survey.cic.mount": "Tracking-gimbal"}),
    Case("unmarked_cargo_01", ("read_em", "sign_offer", "settle", "opt_in", "accept_rules",
                               "revise_rules", "accept_rules", "join_custom"), "CONTRACT_REVIEWED",
         {"contract.offer": "em", "contract.credits": 20, "contract.liability": 4,
          "custom_admission.version": 2, "custom_admission.restricted": True,
          "custom_admission.seats": ["tactical"]}),
    Case("dead_weight_01", HAUL, "DELIVERED", {"custody": "south_berth", "item.location": "south_berth"}),
    Case("finders_keepers_01", ("survey", "rescue", "contest", "adjudicate", "approach",
                                "pod", "south", "settle"), "PARTIAL",
         {"method": "pod", "rescued": 3, "net": 46, "reputation": 1, "item.mass_kg": 80,
          "item.licence": "review required", "item.location": "south_berth"}),
    Case("after_silence_01", ("campaign", "confirm", "rotate", "survey", "rescue", "permit",
                             "transfer", *HANDOFF_66, *HAUL, "settle"),
         "RECOVERED", {"world": "campaign", "method": "tow", "rescued": 3, "net": 255,
                        "reputation": 1, "item.location": "south_berth"}),
)
FAST = dict(zip(("range", "combined", "escort"), PROGRESSION[:3]))


def script(case):
    return [
        {"wait": {"tactical_panel_visible": True, "role": "observer", "online": True},
         "seat": {"action": "claim", "seat": case.seat}, "timeout_ms": WAIT_MS},
        *[{"wait": {"tactical_action_" + choice: True}, "timeout_ms": WAIT_MS,
           "tactical": {"action": choice}} if isinstance(choice, str) else choice
          for choice in case.choices],
        {"wait": {"tactical.state": case.outcome}, "timeout_ms": WAIT_MS, "quit": True},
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


def write_json(path, payload):
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def receipt_field(receipt, dotted):
    value = receipt
    for part in dotted.split("."):
        if not isinstance(value, dict) or part not in value:
            raise AssertionError(f"receipt is missing {dotted}")
        value = value[part]
    return value


def verify_receipt(case, scenario, positions, events):
    receipt = scenario.debrief["tactical"]
    for field, expected in case.receipt.items():
        actual = receipt_field(receipt, field)
        require(actual == expected, f"receipt {field} was {actual!r}, expected {expected!r}")
    sprint = receipt["sprint"]
    if sprint == 52:
        moving_ship = scenario.primary_ship
        require(dist(positions[moving_ship.ship_id], moving_ship.motion.position) > 1.0,
                "qualification ship did not move")
        require(scenario.operation.drill == "IDLE", "qualification did not stand down")
    elif sprint == 53:
        ferry = scenario._find_contact("lark_17")
        pier = scenario._find_contact("pier")
        require(dist(positions["lark_17"], ferry["position_m"]) > 1.0,
                "civilian never left the departure point")
        require(ferry["position_m"] == pier["position_m"] and not any(ferry["velocity_mps"]) and
                receipt["arrival_tick"] > 0, "civilian did not stop at the pier")
    elif sprint == 54:
        notes = [e for e in events if e["reason"] == "tactical_bookmark"]
        require(len(notes) == 1 and notes[0]["tick"] == receipt["bookmark"], "wrong watch bookmark")
    elif 55 <= sprint <= 58:
        ledger = scenario.operation
        require(isclose(ledger.opening + receipt["added_mj"] - receipt["exported_mj"], receipt["heat_mj"],
                        rel_tol=0, abs_tol=0.000002) and receipt["coolant_kg"] >= 0, "heat ledger does not balance")
        if sprint == 55:
            require(0 < receipt["delivered"] < receipt["requested"] and receipt["heat_mj"] <= 8.0,
                    "partial delivery or recovery did not occur")
        elif sprint == 56:
            require(len(ledger.markers) == 1 and "LIDAR" in ledger.markers[0][1], "signature record duplicated")
    elif sprint == 59:
        require(len(receipt["receipts"]) == 2, "fitting must issue one debit and one credit")
        debit, credit = receipt["receipts"]
        require(debit["id"] == credit["id"] and debit["debit"] == credit["credit"] == 12 and
                credit["location"] == "returned", "loan return did not reconcile stock and fees")
    elif sprint == 60:
        records = receipt["receipts"]
        require(len(records) == 9, "family trial must issue, inspect and return three loans")
        require(len({record["id"] for record in records}) == 3, "family loans lack unique serials")
        for first in range(0, 9, 3):
            group = records[first:first + 3]
            require(len({record["id"] for record in group}) == 1 and
                    [record["status"] for record in group] == ["Issued", "Inspected", "Returned"],
                    "trial changed stock identity during return")
    elif sprint == 62:
        require({row["bridge"] for row in receipt["survey"].values()} ==
                {"SMALL_CANOPY", "MEDIUM_DECK", "LARGE_CIC"} and
                receipt["summary"] == receipt["survey"]["cic"]["id"], "mount survey lost a bridge or mount record")
    elif 64 <= sprint <= 66:
        state = scenario.operation
        counts = Counter(e["reason"] for e in events)
        require(counts["cargo_received"] == 1, "cargo did not change custody exactly once")
        require(receipt["settlement"]["id"] == receipt["item"]["id"] and
                receipt["settlement"]["berth"] == "south_berth", "wrong cargo receipt")
        module = scenario._find_contact("freight_08")
        tug = scenario.ships[state.active_ship]
        if receipt["method"] == "tow":
            require(module is None and receipt["peak_load_n"] > 0 and
                    dist(positions[tug.ship_id], tug.motion.position) > 0.01,
                    "no physical movement or receipt for the whole-module tow")
        else:
            require(module is not None and module["mass_kg"] == 260 and tug.systems.cargo_kg == 0,
                    "pod delivery failed to reconcile the remaining wreck and hold")
        if sprint == 64:
            require(counts["recovery_paid"] == 0 and tug.sector.credits == 0, "training issued an unexpected payment")
        else:
            require(counts["recovery_paid"] == 1 and tug.sector.credits == receipt["net"] and
                    receipt["settlement"]["net"] == receipt["net"], "settlement paid the wrong account or amount")
        if sprint == 66:
            require(tug.ship_id == "resolute" and scenario.primary_ship.sector.credits == 0,
                    "escort kept the job or received the tug's settlement")
    return receipt


def records(path):
    with path.open(encoding="utf-8") as stream:
        yield from (json.loads(line) for line in stream if line.strip())


def verify_client(case, trace, events):
    sent = []
    acks = {}
    last_view = {}
    for row in records(trace):
        match row["event"]:
            case "display":
                last_view = row
            case "sent":
                sent.append(row)
            case "ack":
                acks[(row["session"], row["seq"])] = row
    actual_choices = [row["action"] for row in sent if row["request_type"] == "tactical"]
    expected_choices = [choice for choice in case.choices if isinstance(choice, str)]
    require(actual_choices == expected_choices, f"Godot sent {actual_choices!r}, expected {expected_choices!r}")
    for row in sent:
        if row["request_type"] in {"tactical", "claim", "select_ship"} or (
                row["request_type"] == "release" and row.get("key_id", 0) > 0):
            ack = acks.get((row["session"], row["seq"]))
            require(ack is not None and ack["status"] == "accepted",
                    f"Godot request {row['request_type']} {row['seq']} lacked an accepted acknowledgement: {ack}")
    require(last_view.get("tactical", {}).get("state") == case.outcome,
            "Godot never rendered the terminal exercise card")
    if case.fixture in ("tactical_watch_01", "after_silence_01"):
        require(any(row["request_type"] == "release" and row.get("key_id", 0) > 0 for row in sent),
                "watch never used the client's Backspace release")
    if case.fixture == "after_silence_01":
        require(any(row["request_type"] == "select_ship" and row["ship_id"] == "resolute" for row in sent),
                "Godot never requested Resolute")
        require(last_view.get("ship_id") == "resolute", "Godot never rendered the tug handoff result")
        claims = [(e.get("ship_id"), e.get("seat")) for e in events if e["reason"] == "claimed"]
        require(("meridian", "tactical") in claims and ("resolute", "tactical") in claims,
                "there was no fresh Tactical claim on both ships")
    return len(actual_choices)


async def run_case(path, godot, case):
    path.mkdir(parents=True)
    scenario = Simulation(case.fixture, solo_mode=not case.mixed)
    positions = {sid: ship.motion.position for sid, ship in scenario.ships.items()}
    if case.mixed:
        positions["lark_17"] = tuple(scenario._find_contact("lark_17")["position_m"])
    key_script = path / "actions.json"
    write_json(key_script, script(case))
    trace_path = path / "server.jsonl"
    client_path = path / "cockpit.jsonl"
    log_path = path / "godot.log"
    server_errors = []
    started = time.monotonic()
    with trace_path.open("w", encoding="utf-8") as trace, log_path.open("w", encoding="utf-8") as log, FlightServer(
            scenario, 0, trace=trace, wire_version=case.version) as server:
        def run_server():
            try:
                server.run()
            except Exception as exc:
                server_errors.append(exc)

        thread = threading.Thread(target=run_server, daemon=True)
        thread.start()
        gw = ShipApiGateway("127.0.0.1", server.address[1], web_port=0) if case.mixed else None
        proc = None
        try:
            if gw:
                _, port = await gw.start()
            command = [godot, "--headless", "--path", str(ROOT / "cockpit"), "--",
                       "--host", "127.0.0.1", "--port", str(server.address[1]), "--station", case.seat,
                       "--fps", str(case.fps), "--key-script", str(key_script), "--trace", str(client_path)]
            write_json(path / "launch.json", command)
            proc = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
            if gw:
                await web_escort(gw, port, scenario.primary_ship_id)
            status = await asyncio.to_thread(proc.wait, timeout=60)
        finally:
            try:
                if proc is not None and proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=5)
                if gw:
                    await gw.close()
            finally:
                server.stop()
                thread.join(timeout=3)
    require(not thread.is_alive() and not server_errors, f"Server failed or did not stop: {server_errors!r}")
    log_text = log_path.read_text(encoding="utf-8", errors="replace")
    require(not GODOT_ERROR.search(log_text), f"Godot reported an error. See {log_path}")
    require(status == 0 and scenario.outcome == case.outcome,
            f"Godot exit {status}, outcome {scenario.outcome}, expected {case.outcome}. See {log_path}")
    events = [e for row in records(trace_path) for e in row["events"]]
    client_choices = verify_client(case, client_path, events)
    receipt = verify_receipt(case, scenario, positions, events)
    return dict(fixture=case.fixture, seed=scenario.seed, fps=case.fps, version=case.version,
                seat=case.seat, mixed=case.mixed, replay_ticks=replay(trace_path),
                client_choices=client_choices, outcome=scenario.outcome, receipt=receipt,
                wall_seconds=round(time.monotonic() - started, 3),
                actions_sha256=hashlib.sha256(key_script.read_bytes()).hexdigest())


def checkout_identity():
    def git(*argv):
        return subprocess.check_output(("git", *argv), cwd=ROOT)

    diff = git("diff", "HEAD", "--binary", "--no-ext-diff")
    untracked = [Path(p.decode()) for p in git("ls-files", "--others", "--exclude-standard", "-z").split(b"\0") if p]
    digest = hashlib.sha256(diff)
    for path in untracked:
        digest.update(b"\0" + str(path).encode() + b"\0")
        digest.update((ROOT / path).read_bytes())
    return dict(
        head=git("rev-parse", "HEAD").decode().strip(),
        dirty=bool(diff or untracked),
        worktree_sha256=digest.hexdigest(),
    )


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--godot", default="godot")
    by_fixture = {case.fixture: case for case in PROGRESSION}
    parser.add_argument("--case", choices=("all", *FAST, *by_fixture), default="all",
                        help="run a single fixture or keep the default set")
    parser.add_argument("--progression", action="store_true", help="run all 16 fixtures sequentially")
    args = parser.parse_args()
    executable = shutil.which(args.godot)
    if executable is None:
        parser.error(f"Godot executable not found: {args.godot}")
    godot = str(Path(executable).absolute())
    root = ROOT / "build" / ("tactical-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
    root.mkdir(parents=True)
    print(root, flush=True)
    if args.case == "all":
        chosen = by_fixture if args.progression else FAST
    else:
        chosen = {args.case: (FAST | by_fixture)[args.case]}
    start_identity = checkout_identity()
    summary = {"checkout_start": start_identity, "godot": godot, "results": {}}
    write_json(root / "progression.json", summary)
    for name, case in chosen.items():
        path = root / name
        print(f"Starting {case.fixture}", flush=True)
        try:
            result = await run_case(path, godot, case)
            result["passed"] = True
        except Exception as exc:
            result = {"fixture": case.fixture, "passed": False, "error": f"{type(exc).__name__}: {exc}"}
        result["checkout"] = start_identity
        write_json(path / "result.json", result)
        summary["results"][name] = result
        write_json(root / "progression.json", summary)
        print(json.dumps(result), flush=True)
    summary["checkout_end"] = checkout_identity()
    summary["checkout_stable"] = summary["checkout_end"] == start_identity
    write_json(root / "progression.json", summary)
    if not summary["checkout_stable"]:
        print("The checkout changed during this run. Inspect the recorded fingerprints.", flush=True)
    return 0 if all(r["passed"] for r in summary["results"].values()) and summary["checkout_stable"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
