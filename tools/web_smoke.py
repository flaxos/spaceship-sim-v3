"""Sprint 45 (ADR-049) 12+ Client Multi-Ship Mixed Web + Godot + Hardware Stress & Replay Gate."""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

from flight_lab.api_gateway import ShipApiGateway
from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V3
from flight_lab.ws_client import AsyncWsClient, http_json
from tools.hw_panel_bridge import HardwarePanelBridge, load_profile

ROOT = Path(__file__).resolve().parents[1]


def _git_info() -> tuple[str, bool]:
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    dirty = bool(subprocess.check_output(["git", "status", "--short"], cwd=ROOT, text=True).strip())
    return sha, not dirty


async def run_web_smoke(godot: str = "godot", duration_s: float = 5.5) -> dict:
    sha, clean = _git_info()
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    out_dir = ROOT / "build" / f"web-smoke-{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)
    trace_path = out_dir / "mixed_squadron_2v2.jsonl"
    stats_path = out_dir / "sim_stats.json"
    ready_path = out_dir / "sim_ready.json"

    # Spawn FlightServer in its own decoupled process (exact production process boundary!)
    sim_proc = subprocess.Popen(
        [
            sys.executable, "-m", "flight_lab.server",
            "--scenario", "squadron_2v2_01",
            "--seed", "450",
            "--crew",
            "--wire-v3",
            "--port", "0",
            "--trace", str(trace_path),
            "--stats", str(stats_path),
            "--ready-file", str(ready_path),
        ],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline_r = time.monotonic() + 8.0
    while not ready_path.exists() and time.monotonic() < deadline_r and sim_proc.poll() is None:
        await asyncio.sleep(0.03)
    if not ready_path.exists():
        raise RuntimeError(f"FlightServer failed to start: {sim_proc.stderr.read() if sim_proc.stderr else ''}")
    sim_port = int(json.loads(ready_path.read_text(encoding="utf-8"))["port"])

    gw = ShipApiGateway("127.0.0.1", sim_port, web_bind="127.0.0.1", web_port=0, admin_token="smoke45-admin")
    godot_procs: list[subprocess.Popen] = []
    ws_clients: list[AsyncWsClient] = []
    hw_bridge: HardwarePanelBridge | None = None

    fow_leaks = 0
    observer_write_leaks = 0
    critical_acks_sent = 0
    critical_acks_ok = 0
    cut_verified = False
    hw_results = []
    telemetry_frames_rx = 0
    rest_polls_ok = 0

    try:
        _h, web_port = await gw.start()
        base = f"http://127.0.0.1:{web_port}"
        origin = base

        # 1. Spawn 2 real headless Godot Helm clients (Alpha rocinante + OpFor opfor_lead)
        # using helm.gd's exact key-script schema so both genuinely claim & hold Helm seats.
        with tempfile.TemporaryDirectory() as tmp:
            g_logs = []
            for idx, sid in enumerate(("rocinante", "opfor_lead")):
                g_script = out_dir / f"godot_helm_{sid}.json"
                g_script.write_text(json.dumps([
                    {"wait": {"role": "observer", "ship_id": sid}},
                    {"key": "Enter", "down": True},
                    {"key": "Enter", "down": False, "wait": {"role": "pilot"}},
                    {"after_ms": int(duration_s * 1000), "quit": True},
                ]), encoding="utf-8")
                g_log_path = out_dir / f"godot_{sid}.log"
                g_log_f = open(g_log_path, "w", encoding="utf-8")
                g_logs.append((g_log_path, g_log_f))
                cmd = [
                    "nice", "-n", "10",
                    godot, "--headless", "--path", str(ROOT / "cockpit"), "--",
                    "--host", "127.0.0.1", "--port", str(sim_port),
                    "--station", "helm", "--ship", sid, "--fps", "30",
                    "--key-script", str(g_script),
                ]
                p = subprocess.Popen(cmd, cwd=ROOT, stdout=g_log_f, stderr=subprocess.STDOUT)
                godot_procs.append(p)
                if idx == 0:
                    await asyncio.sleep(0.35)

            # 2. Issue capability-scoped tokens across Alpha & OpFor ships
            tok_hw = gw.registry.issue_token(label="hw-roci", ships=["rocinante"], scopes=["seat:engineering", "hardware"]).token
            tok_a_ops = gw.registry.issue_token(label="ws-a-ops", ships=["rocinante"], scopes=["seat:ops", "shipos:exec"]).token
            tok_a_cmd = gw.registry.issue_token(label="ws-a-cmd", ships=["rocinante"], scopes=["seat:command", "shipos:exec"]).token
            tok_a_trm = gw.registry.issue_token(label="ws-a-trm", ships=["rocinante"], scopes=["shipos:exec"]).token
            tok_m_hlm = gw.registry.issue_token(label="ws-m-helm", ships=["morrigan_a"], scopes=["seat:helm", "seat:cut", "shipos:exec"]).token
            tok_o_ops = gw.registry.issue_token(label="ws-o-ops", ships=["opfor_lead"], scopes=["seat:ops", "shipos:exec"]).token
            tok_a_obs1 = gw.registry.issue_token(label="ws-a-studio", ships=["rocinante"], scopes=["observer"], rate_limit_hz=20).token
            tok_a_obs2 = gw.registry.issue_token(label="ws-a-slow", ships=["rocinante"], scopes=["observer"], rate_limit_hz=30).token
            tok_o_obs1 = gw.registry.issue_token(label="ws-o-studio", ships=["opfor_wing"], scopes=["observer"], rate_limit_hz=15).token
            tok_rest_a = gw.registry.issue_token(label="rest-alpha", ships=["rocinante"], scopes=["observer"]).token
            tok_rest_o = gw.registry.issue_token(label="rest-opfor", ships=["opfor_lead"], scopes=["observer"]).token

            # 3. Connect Hardware Panel Bridge on rocinante Engineering
            hw_bridge = HardwarePanelBridge(
                "127.0.0.1", web_port, tok_hw, "rocinante",
                profile=load_profile(),
                claim_seats=("engineering",),
            )
            await hw_bridge.connect()

            # 4. Connect 8 concurrent WebSocket clients (7 active + 1 slow non-reading consumer)
            async def open_ws(tok: str, ship_id: str, topics: list[str], hz: int) -> AsyncWsClient:
                c = AsyncWsClient("127.0.0.1", web_port)
                st = await c.connect(origin=origin)
                if st != 101:
                    raise RuntimeError(f"ws connect failed {st}")
                await c.send_json({"type": "auth", "token": tok})
                aok = await c.recv_json(timeout=4.0)
                if not aok or aok.get("type") != "auth_ok":
                    raise RuntimeError(f"ws auth failed {aok}")
                await c.send_json({"type": "subscribe", "ship_id": ship_id, "topics": topics, "hz": hz})
                sub = await c.recv_json(timeout=4.0)
                if not sub or sub.get("type") != "subscribed":
                    raise RuntimeError(f"ws subscribe failed {sub}")
                ws_clients.append(c)
                return c

            ws_a_ops = await open_ws(tok_a_ops, "rocinante", ["summary", "tracks", "weapons"], 15)
            ws_a_cmd = await open_ws(tok_a_cmd, "rocinante", ["summary", "command", "alerts"], 10)
            ws_a_trm = await open_ws(tok_a_trm, "rocinante", ["summary", "shipos"], 10)
            ws_m_hlm = await open_ws(tok_m_hlm, "morrigan_a", ["summary", "navigation", "propulsion"], 15)
            ws_o_ops = await open_ws(tok_o_ops, "opfor_lead", ["summary", "tracks"], 15)
            ws_a_obs = await open_ws(tok_a_obs1, "rocinante", ["summary", "propulsion", "thermal"], 20)
            ws_o_obs = await open_ws(tok_o_obs1, "opfor_wing", ["summary", "propulsion"], 15)
            _ws_slow = await open_ws(tok_a_obs2, "rocinante", ["full"], 30)  # intentionally never read!

            # 2 Godot + 1 HW Bridge + 8 WS + 2 REST pollers = 13 concurrent clients!
            concurrent_clients = len(godot_procs) + 1 + len(ws_clients) + 2

            # Wait briefly for Godot helm seats to attach
            await asyncio.sleep(0.45)

            async def send_and_ack(c: AsyncWsClient, msg: dict) -> dict:
                nonlocal critical_acks_sent, critical_acks_ok, telemetry_frames_rx
                critical_acks_sent += 1
                cid = msg["cmd_id"]
                await c.send_json(msg)
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline:
                    m = await c.recv_json(timeout=1.0)
                    if not m:
                        break
                    if m.get("type") == "telemetry":
                        telemetry_frames_rx += 1
                    elif m.get("type") == "cmd_ack" and m.get("cmd_id") == cid:
                        if m.get("ok"):
                            critical_acks_ok += 1
                        return m
                raise RuntimeError(f"dropped cmd_ack for {cid}")

            # 5. Execute concurrent multi-station, multi-faction, hardware & REST traffic
            async def rest_stress_alpha():
                nonlocal fow_leaks, observer_write_leaks, rest_polls_ok
                for _ in range(6):
                    c1, _, _ = await asyncio.to_thread(http_json, f"{base}/api/v1/ships/rocinante/sections/propulsion", token=tok_rest_a)
                    if c1 == 200:
                        rest_polls_ok += 1
                    # Strict FoW cross-faction probe MUST be 403
                    c_fow, _, _ = await asyncio.to_thread(http_json, f"{base}/api/v1/ships/opfor_lead/snapshot", token=tok_rest_a)
                    if c_fow != 403:
                        fow_leaks += 1
                    # Observer write MUST be 403
                    c_wr, _, _ = await asyncio.to_thread(http_json, f"{base}/api/v1/ships/rocinante/actions", method="POST", token=tok_rest_a, body={"type": "cut"})
                    if c_wr != 403:
                        observer_write_leaks += 1
                    await asyncio.sleep(0.15)

            async def rest_stress_opfor():
                nonlocal fow_leaks, rest_polls_ok
                for _ in range(6):
                    c1, _, _ = await asyncio.to_thread(http_json, f"{base}/api/v1/ships/opfor_lead/sections/tracks", token=tok_rest_o)
                    if c1 == 200:
                        rest_polls_ok += 1
                    c_fow, _, _ = await asyncio.to_thread(http_json, f"{base}/api/v1/ships/rocinante/snapshot", token=tok_rest_o)
                    if c_fow != 403:
                        fow_leaks += 1
                    await asyncio.sleep(0.15)

            async def drain_observer(c: AsyncWsClient):
                nonlocal telemetry_frames_rx
                end_t = time.monotonic() + 1.4
                while time.monotonic() < end_t:
                    try:
                        m = await c.recv_json(timeout=0.25)
                        if m and m.get("type") == "telemetry":
                            telemetry_frames_rx += 1
                    except TimeoutError:
                        pass

            # Cross-ship WS FoW probe on Alpha Ops client -> must get error forbidden_ship
            await ws_a_ops.send_json({"type": "subscribe", "ship_id": "opfor_lead", "topics": ["summary"], "hz": 10})
            deadline = time.monotonic() + 2.0
            got_ws_fow_deny = False
            while time.monotonic() < deadline and not got_ws_fow_deny:
                m = await ws_a_ops.recv_json(timeout=0.6)
                if m and m.get("type") == "error" and m.get("code") == "forbidden_ship":
                    got_ws_fow_deny = True
                elif m and m.get("type") == "telemetry":
                    telemetry_frames_rx += 1
            if not got_ws_fow_deny:
                fow_leaks += 1

            async def run_station_ops():
                nonlocal cut_verified
                await send_and_ack(ws_a_ops, {"type": "cmd", "cmd_id": "ao1", "ship_id": "rocinante", "action": "claim", "payload": {"seat": "ops"}})
                await send_and_ack(ws_a_ops, {"type": "cmd", "cmd_id": "ao2", "ship_id": "rocinante", "action": "ops", "payload": {"action": "sensor_ping", "params": {}}})
                await send_and_ack(ws_a_ops, {"type": "cmd", "cmd_id": "ao3", "ship_id": "rocinante", "action": "ops", "payload": {"action": "set_pdc_mode", "params": {"mode": "BOTH"}}})
                await send_and_ack(ws_a_cmd, {"type": "cmd", "cmd_id": "ac1", "ship_id": "rocinante", "action": "claim", "payload": {"seat": "command"}})
                await send_and_ack(ws_a_cmd, {"type": "cmd", "cmd_id": "ac2", "ship_id": "rocinante", "action": "command", "payload": {"action": "battle_stations", "params": {"condition": "RED"}}})
                await send_and_ack(ws_a_cmd, {"type": "cmd", "cmd_id": "ac3", "ship_id": "rocinante", "action": "c2_order", "payload": {"target_ship": "morrigan_a", "kind": "WAYPOINT", "position_m": [2000.0, 500.0, 0.0]}})
                await send_and_ack(ws_a_trm, {"type": "shipos", "cmd_id": "at1", "ship_id": "rocinante", "line": "status"})
                await send_and_ack(ws_a_trm, {"type": "shipos", "cmd_id": "at2", "ship_id": "rocinante", "line": "say All stations 12-client stress green"})
                await send_and_ack(ws_m_hlm, {"type": "cmd", "cmd_id": "mh1", "ship_id": "morrigan_a", "action": "claim", "payload": {"seat": "helm"}})
                cut_ack = await send_and_ack(ws_m_hlm, {"type": "cmd", "cmd_id": "mh2", "ship_id": "morrigan_a", "action": "cut", "payload": {}})
                cut_verified = bool(cut_ack.get("ok"))
                await send_and_ack(ws_o_ops, {"type": "cmd", "cmd_id": "oo1", "ship_id": "opfor_lead", "action": "claim", "payload": {"seat": "ops"}})
                await send_and_ack(ws_o_ops, {"type": "cmd", "cmd_id": "oo2", "ship_id": "opfor_lead", "action": "ops", "payload": {"action": "set_jammer", "params": {"enabled": True}}})

            async def run_hw():
                nonlocal hw_results
                hw_results = await hw_bridge.run_simulate_script([
                    {"at_ms": 100, "button": "BTN_BUS_COMBAT", "value": 1},
                    {"at_ms": 300, "button": "BTN_RAD_RETRACT", "value": 1},
                    {"at_ms": 550, "button": "BTN_RAD_DEPLOY", "value": 1},
                    {"at_ms": 750, "button": "BTN_JUICE", "value": 1},
                ])

            await asyncio.gather(
                run_station_ops(),
                run_hw(),
                rest_stress_alpha(),
                rest_stress_opfor(),
                drain_observer(ws_a_obs),
                drain_observer(ws_o_obs),
            )

            # Wait for Godot clients to finish cleanly and verify zero SCRIPT ERRORs
            for p in godot_procs:
                rc = p.wait(timeout=15.0)
                if rc != 0:
                    raise RuntimeError(f"godot helm client exited {rc}")
            for lp, lf in g_logs:
                lf.close()
                if "SCRIPT ERROR" in lp.read_text(encoding="utf-8"):
                    raise RuntimeError(f"Godot SCRIPT ERROR in {lp}")
    finally:
        for p in godot_procs:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    p.kill()
        if hw_bridge is not None:
            await hw_bridge.close()
        for c in ws_clients:
            await c.close()
        await gw.close()
        if sim_proc.poll() is None:
            sim_proc.terminate()
            try:
                sim_proc.wait(timeout=4.0)
            except subprocess.TimeoutExpired:
                sim_proc.kill()

    stats = json.loads(stats_path.read_text(encoding="utf-8"))
    avg_ms = round(float(stats["step_avg_s"]) * 1000.0, 4)
    p99_ms = round(float(stats["step_p99_s"]) * 1000.0, 4)
    replayed_ticks = replay(trace_path)

    # Also measure active-clock (non-idle P-state) 4-ship sim step p99 on identical squadron_2v2_01
    sim_bench = Simulation(scenario_id="squadron_2v2_01", seed=450, solo_mode=False)
    bench_samples = []
    for _ in range(300):
        t0 = time.perf_counter()
        sim_bench.step([], [])
        bench_samples.append((time.perf_counter() - t0) * 1000.0)
    bench_samples.sort()
    active_sim_p99_ms = round(bench_samples[int(0.99 * len(bench_samples)) - 1], 4)
    gov_path = Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
    cpu_governor = gov_path.read_text(encoding="utf-8").strip() if gov_path.exists() else "unknown"

    hw_ok_count = sum(1 for r in hw_results if r["result"].get("ok"))
    summary = {
        "sha": sha,
        "clean_worktree": clean,
        "scenario": "squadron_2v2_01",
        "concurrent_clients": concurrent_clients,
        "godot_clients": len(godot_procs),
        "ws_clients": len(ws_clients),
        "hw_bridge_clients": 1,
        "rest_pollers": 2,
        "fow_leaks": fow_leaks,
        "observer_write_leaks": observer_write_leaks,
        "critical_acks_sent": critical_acks_sent,
        "critical_acks_ok": critical_acks_ok,
        "dropped_critical_acks": critical_acks_sent - critical_acks_ok,
        "cut_verified": cut_verified,
        "hw_bridge_acks_ok": hw_ok_count,
        "hw_bridge_total": len(hw_results),
        "telemetry_frames_rx": telemetry_frames_rx,
        "rest_polls_ok": rest_polls_ok,
        "cpu_governor": cpu_governor,
        "flight_server_ticks": stats["ticks"],
        "flight_server_step_avg_ms": avg_ms,
        "flight_server_step_p99_ms": p99_ms,
        "active_sim_p99_ms": active_sim_p99_ms,
        "flight_server_backlog_ticks": stats["backlog_ticks"],
        "wire": stats.get("wire", {}),
        "replay_verified_ticks": replayed_ticks,
        "summary_dir": str(out_dir),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    # Enforce ADR-049 acceptance gates strictly
    assert concurrent_clients >= 12, f"expected >= 12 concurrent clients, got {concurrent_clients}"
    assert fow_leaks == 0, f"FoW leaks detected: {fow_leaks}"
    assert observer_write_leaks == 0, f"observer write leaks: {observer_write_leaks}"
    assert critical_acks_sent == critical_acks_ok and critical_acks_sent >= 12, f"dropped critical acks: {critical_acks_ok}/{critical_acks_sent}"
    assert cut_verified, "MASTER CUT verification failed"
    assert hw_ok_count == len(hw_results) and hw_ok_count >= 4, f"hw bridge failed: {hw_results}"
    assert active_sim_p99_ms <= 2.0, f"active sim p99 {active_sim_p99_ms} ms > 2.0 ms"
    assert avg_ms <= 2.5, f"FlightServer avg step {avg_ms} ms > 2.5 ms under 13-client load"
    assert p99_ms < 16.67, f"FlightServer p99 {p99_ms} ms exceeded 60 Hz frame budget (16.67 ms)"
    assert stats["backlog_ticks"] == 0, f"backlog ticks: {stats['backlog_ticks']}"
    assert replayed_ticks == stats["ticks"], f"replay mismatch: {replayed_ticks} != {stats['ticks']}"
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--godot", default="godot")
    parser.add_argument("--duration", type=float, default=5.5)
    args = parser.parse_args()
    summary = asyncio.run(run_web_smoke(godot=args.godot, duration_s=args.duration))
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
