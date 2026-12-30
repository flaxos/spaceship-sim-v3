"""Measure the production Sol serve loop before and during authenticated civilian traffic."""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from contextlib import redirect_stdout, suppress
import json
import math
import os
from pathlib import Path
import platform
import shutil
from resource import RUSAGE_SELF, getrusage
import sys
import tempfile
from time import perf_counter, process_time, thread_time
from unittest.mock import patch

from flight_lab import universe_cli
from flight_lab.universe.ceres_world import CeresPersistentWorld, create_sol_universe, open_ceres_universe
from flight_lab.universe.civilian_watch import CivilianWatch
from flight_lab.universe.gateway_v2 import PersistentApiGateway, _ws_encode_text
from flight_lab.ws_client import AsyncWsClient, http_json


def distribution(values):
    ordered = sorted(values)
    return {
        key: round(ordered[math.ceil(len(ordered) * rank) - 1], 3)
        for key, rank in (("p50", .5), ("p99", .99), ("max", 1))
    } if ordered else {}


async def play(port, ship, token, stats, latencies):
    base = f"http://127.0.0.1:{port}"
    path = f"{base}/api/v2/ships/{ship}"
    replies = set()
    stream = AsyncWsClient("127.0.0.1", port, "/ws/v2/stream")

    async def request(route, body=None):
        before = perf_counter()
        status, headers, res = await asyncio.to_thread(
            http_json, path + route, token=token, body=body, method="POST" if body else "GET",
        )
        latencies.append((perf_counter() - before) * 1000)
        stats["rest_requests"] += 1
        stats["rest_body_bytes"] += int(headers["content-length"])
        assert status == 200, (route, status, res)
        return res

    async def receive():
        while True:
            msg = await stream.recv_json(timeout=8)
            assert msg is not None, "WebSocket closed during load"
            kind = msg["type"]
            assert kind in ("keyframe", "delta", "pong"), kind
            stats[f"ws_{kind}"] += 1
            stats["ws_frame_bytes"] += len(_ws_encode_text(msg))

    async def poll():
        while True:
            await stream.send_json({"type": "poll"})
            stats["ws_polls"] += 1
            await asyncio.sleep(1.2)

    async def browse():
        while True:
            await request("/state")
            deck = await request("/comms")
            history = [row["id"] for row in deck["comms_history"]]
            assert len(history) == len(set(history)) <= 8, history
            stats["max_comms_history"] = max(stats["max_comms_history"], len(history))
            hail = deck["active_hail"]
            if hail and hail["id"].startswith("hail_civ_") and hail["id"] not in replies:
                payload = {"hail_id": hail["id"], "choice_id": "decline", "command_id": f"soak-{hail['id']}"}
                original = await request("/comms/reply", payload)
                replay = await request("/comms/reply", payload)
                assert replay == {**original, "replayed": True}, (original, replay)
                replies.add(hail["id"])
                stats["civilian_declines"] += 1
            if len(history) == 8:
                stats["full_comms_samples"] += 1
            await asyncio.sleep(1.2)

    tasks = []
    try:
        assert await stream.connect(origin=base) == 101
        assert (await stream.recv_json())["type"] == "hello"
        await stream.send_json({"type": "auth", "token": token})
        assert (await stream.recv_json())["type"] == "auth_ok"
        await stream.send_json({"type": "subscribe", "ship_id": ship})
        tasks = [asyncio.create_task(fn()) for fn in (receive, poll, browse)]
        await asyncio.gather(*tasks)
    finally:
        for job in tasks:
            job.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await stream.close()


async def render_native(db, port, token):
    """Use play.sh with a SceneTree driver and the disposable save's profile."""
    executable = shutil.which(os.environ.get("GODOT", "godot"))
    if not executable:
        raise RuntimeError("Set GODOT to the normal Godot executable")
    root = Path(__file__).resolve().parents[1]
    launcher = db.with_name("godot-render")
    launcher.write_text(
        '#!/bin/sh\nexec "$SOL_A2_GODOT" --audio-driver Dummy '
        '--script res://tests/run_a2_render_probe.gd "$@"\n',
        encoding="utf-8",
    )
    launcher.chmod(0o700)
    env = {
        **os.environ,
        "XDG_DATA_HOME": str(db.parent / "data"),
        "XDG_CONFIG_HOME": str(db.parent / "config"),
        "XDG_CACHE_HOME": str(db.parent / "cache"),
        "GODOT": str(launcher),
        "SOL_A2_GODOT": executable,
        "SOL_A2_NATIVE_URL": f"http://127.0.0.1:{port}",
        "SOL_A2_NATIVE_TOKEN": token,
        "RESOLUTION": os.environ.get("RESOLUTION", "1280x760"),
    }
    process = await asyncio.create_subprocess_exec(
        str(root / "play.sh"), cwd=root, env=env,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )
    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout=85)
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    log = output.decode(errors="replace").replace(token, "<disposable token>")
    if process.returncode:
        raise RuntimeError(f"Native render probe exited with {process.returncode}:\n{log}")
    renderer = [line for line in log.splitlines() if line.startswith(("Vulkan ", "OpenGL "))]
    prefix = "SOL_A2_RENDER "
    for line in log.splitlines():
        if line.startswith(prefix):
            return {**json.loads(line.removeprefix(prefix)), "renderer": renderer}
    raise RuntimeError(f"Native render probe did not report rendered frames:\n{log}")


async def run(db, idle_s, active_s, sample_s, native=False):
    world, credentials = create_sol_universe(db, seed=2026, player_ships=3, npc_count=105)
    for station in ("ceres_low_depot", "ceres_high_depot"):
        shortage = world.trigger_sector_crisis(
            kind="STATION_SHORTAGE_CRISIS", station_id=station, commodity_id="water_ice_kg",
        )
        assert shortage["ok"], shortage
    world.close()

    gateway_ready = asyncio.get_running_loop().create_future()
    open_world = universe_cli._open_world_or_exit
    start_gateway = PersistentApiGateway.start
    step = universe_cli.step_serve_world_once
    scan = CivilianWatch.advance_to
    persist = CeresPersistentWorld.persist
    owners = (("hesper_01", "captain"), ("kestrel_03", "pilot2"))
    traffic = {ship: (Counter(), []) for ship, _ in owners}
    steps_ms, persist_ms = [], []
    scheduler_cpu = watch_cpu = watch_calls = 0
    debt_ns = 0
    native_result = None
    expected_watch = None

    def opened(*args, **kwargs):
        nonlocal world
        world = open_world(*args, **kwargs)
        return world

    async def ready(gateway):
        address = await start_gateway(gateway)
        gateway_ready.set_result((gateway, address[1]))
        return address

    def timed_step(*args, **kwargs):
        nonlocal scheduler_cpu, debt_ns
        wall, cpu = perf_counter(), thread_time()
        res = step(*args, **kwargs)
        scheduler_cpu += thread_time() - cpu
        steps_ms.append((perf_counter() - wall) * 1000)
        debt_ns = max(debt_ns, res["debt_ns"])
        return res

    def timed_scan(watch, now_ns):
        nonlocal watch_cpu, watch_calls
        cpu = thread_time()
        try:
            return scan(watch, now_ns)
        finally:
            watch_cpu += thread_time() - cpu
            watch_calls += 1

    def timed_persist(*args, **kwargs):
        wall = perf_counter()
        try:
            return persist(*args, **kwargs)
        finally:
            persist_ms.append((perf_counter() - wall) * 1000)

    def sample(gateway):
        clock = world.runtime.clock
        watch = world.ambient_events.civilian_watch
        wal = db.with_name(db.name + "-wal")
        status = Path("/proc/self/status").read_text().splitlines()
        rss = next(int(line.split()[1]) for line in status if line.startswith("VmRSS:"))
        return {
            "sim_seconds": clock.sim_time_ns / 1e9, "logical_tick": clock.tick_index,
            "process_cpu_s": process_time(), "scheduler_cpu_s": scheduler_cpu,
            "civilian_cpu_s": watch_cpu, "civilian_calls": watch_calls,
            "rss_kib": rss, "peak_rss_kib": getrusage(RUSAGE_SELF).ru_maxrss,
            "db_bytes": db.stat().st_size, "wal_bytes": wal.stat().st_size if wal.exists() else 0,
            "civilian_templates": {account: len(rows) for account, rows in watch.journal.items()},
            "retained_hails": len(world.comms.hails),
            "gateway_ws_sessions": len(gateway._ws_sessions),
            "gateway_ws_accounts": sorted({s["account_id"] for s in gateway._ws_sessions.values()}),
        }

    async def phase(gateway, label, seconds, jobs=()):
        nonlocal debt_ns
        windows = []
        deadline = perf_counter() + seconds
        while True:
            steps_ms.clear()
            persist_ms.clear()
            debt_ns = 0
            before = sample(gateway)
            client_before = {
                ship: (stats.copy(), len(latencies)) for ship, (stats, latencies) in traffic.items()
            }
            now = perf_counter()
            timeout = min(sample_s, max(0, deadline - now))
            done, _ = await asyncio.wait(jobs, timeout=timeout)
            for job in done:
                job.result()
                raise RuntimeError(f"Soak task exited during {label}: {job.get_name()}")
            after = sample(gateway)
            finished = perf_counter()
            wall = finished - now
            clients = {}
            for ship, (stats, latencies) in traffic.items():
                prior, offset = client_before[ship]
                delta = stats - prior
                delta.pop("max_comms_history", None)
                if delta:
                    clients[ship] = {**delta, "rest_ms": distribution(latencies[offset:])}
            window = {
                "wall_s": round(wall, 3),
                "observed_rate": round((after["sim_seconds"] - before["sim_seconds"]) / wall, 3),
                "deltas": {k: round(after[k] - before[k], 6) for k in (
                    "sim_seconds", "logical_tick", "process_cpu_s", "scheduler_cpu_s",
                    "civilian_cpu_s", "civilian_calls",
                )},
                "scheduler_calls": len(steps_ms), "scheduler_wall_ms": distribution(steps_ms),
                "persist_calls": len(persist_ms), "persist_wall_ms": distribution(persist_ms),
                "max_clock_debt_ms": round(debt_ns / 1e6, 3),
                "start": before, "end": after, "clients": clients,
            }
            windows.append(window)
            print(f"[soak] {label} window {len(windows)}: {json.dumps(window)}", file=sys.stderr, flush=True)
            if finished >= deadline:
                return windows

    async def ordinary_traffic():
        # Wait for both replies before queuing ordinary hails, which can suppress civilian offers.
        async with asyncio.timeout(active_s - 5):
            while not all(stats["civilian_declines"] for stats, _ in traffic.values()):
                await asyncio.sleep(.25)
        wave = 0
        # A short burst every simulated few minutes exercises expiry and mixed history throughout load.
        while True:
            now_ns = world.runtime.clock.sim_time_ns
            for ship, _ in owners:
                for index in range(12):
                    assert world.comms.queue_interactive_hail(
                        ship_id=ship, sender="Fixture Port Control", text=f"Traffic bulletin {wave}-{index}",
                        choices=[], now_ns=now_ns, timeout_s=15, notify=False,
                    )["ok"]
                world._on_comms_mutated(ship)
            wave += 1
            await asyncio.sleep(sample_s)

    args = argparse.Namespace(db=str(db), universe_id=world.runtime.universe_id, bind="127.0.0.1",
                              port=0, rate=4, auto_recover="", daily_backups=False)
    with (
        patch.object(universe_cli, "_open_world_or_exit", opened),
        patch.object(PersistentApiGateway, "start", ready),
        patch.object(universe_cli, "step_serve_world_once", timed_step),
        patch.object(CivilianWatch, "advance_to", timed_scan),
        patch.object(CeresPersistentWorld, "persist", timed_persist),
    ):
        server = asyncio.create_task(universe_cli._serve_loop(args), name="serve")
        clients = []
        render_task = None
        try:
            done, _ = await asyncio.wait((server, gateway_ready), timeout=10, return_when=asyncio.FIRST_COMPLETED)
            assert done, "Server startup timed out"
            if server in done:
                raise RuntimeError(f"Server stopped at startup: {server.result()}")
            gateway, port = gateway_ready.result()
            idle = await phase(gateway, "idle", idle_s, [server])
            accounts = credentials["accounts"]
            clients = [
                asyncio.create_task(play(port, ship, accounts[account]["token"], *traffic[ship]), name=ship)
                for ship, account in owners
            ]
            clients.append(asyncio.create_task(ordinary_traffic(), name="ordinary-hails"))
            if native:
                async def render_when_concurrent():
                    async with asyncio.timeout(10):
                        while len({s["account_id"] for s in gateway._ws_sessions.values()}) < len(owners):
                            await asyncio.sleep(.1)
                    return await render_native(db, port, accounts["captain"]["token"])

                render_task = asyncio.create_task(render_when_concurrent(), name="native-render")
            loaded = await phase(gateway, "loaded", active_s, [server, *clients])
            if render_task is not None:
                if not render_task.done():
                    raise RuntimeError("Native probe did not finish within the active duration")
                native_result = render_task.result()
            for window in loaded:
                assert window["end"]["gateway_ws_accounts"] == sorted(accounts[account]["account_id"]
                                                                     for _, account in owners), window
                for ship, _ in owners:
                    counts = window["clients"][ship]
                    assert counts["ws_polls"] and counts["rest_requests"], counts
            watch = world.ambient_events.civilian_watch
            expected_watch = watch.export_state()
            assert not watch.active
            for rows in watch.journal.values():
                assert len(rows) == 1 and all(row.phase == "declined" for row in rows.values()), rows
            for stats, _ in traffic.values():
                assert stats["ws_keyframe"] and stats["civilian_declines"] == 1 and stats["full_comms_samples"], stats
        finally:
            if render_task is not None:
                render_task.cancel()
                await asyncio.gather(render_task, return_exceptions=True)
            for client in clients:
                client.cancel()
            await asyncio.gather(*clients, return_exceptions=True)
            server.cancel()
            with suppress(asyncio.CancelledError):
                await server

    recovered = open_ceres_universe(db, universe_id=args.universe_id, read_only=True)
    try:
        clock = recovered.runtime.clock
        watch = recovered.ambient_events.civilian_watch
        assert recovered.runtime.clean_shutdown and clock.tick_index >= loaded[-1]["end"]["logical_tick"]
        assert watch.export_state() == expected_watch and not watch.active and not watch.presence
        recovery = {
            "clean_shutdown": True, "logical_tick": clock.tick_index, "civilian_journal_matches": True,
            "civilian_templates": {account: len(rows) for account, rows in watch.journal.items()},
            "db_bytes": db.stat().st_size,
        }
    finally:
        recovered.store.close()

    return {
        **({"native_render": native_result} if native else {}),
        "seed": 2026, "npc_count": 105, "requested_rate": 4, "sample_seconds": sample_s,
        "python": platform.python_version(), "idle": idle, "loaded": loaded, "recovery": recovery,
        "clients": {ship: {**stats, "rest_ms": distribution(latencies)}
                    for ship, (stats, latencies) in traffic.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--idle-seconds", type=float, default=120)
    parser.add_argument("--active-seconds", type=float, default=600)
    parser.add_argument("--sample-seconds", type=float, default=60)
    parser.add_argument("--render-native", action="store_true", help="Render the native client alongside both wire clients")
    args = parser.parse_args()
    if args.render_native and args.active_seconds < 90:
        parser.error("--render-native needs at least 90 active seconds")
    if not (math.isfinite(args.idle_seconds) and args.idle_seconds > 0
            and math.isfinite(args.active_seconds) and args.active_seconds > 5
            and math.isfinite(args.sample_seconds) and args.sample_seconds > 0):
        parser.error("use positive finite durations and more than five active seconds")
    with tempfile.TemporaryDirectory(prefix="sol-a2-") as save_dir, redirect_stdout(sys.stderr):
        result = asyncio.run(run(Path(save_dir) / "world.db", args.idle_seconds,
                                 args.active_seconds, args.sample_seconds, args.render_native))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
