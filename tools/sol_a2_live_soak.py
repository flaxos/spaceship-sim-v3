"""Measure the production Sol serve loop before and during authenticated civilian traffic."""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from contextlib import suppress
import json
import math
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
import tempfile
from time import perf_counter, process_time, thread_time
from unittest.mock import patch

from flight_lab import universe_cli
from flight_lab.universe.ceres_world import create_sol_universe
from flight_lab.universe.civilian_watch import CivilianWatch
from flight_lab.universe.gateway_v2 import PersistentApiGateway, _ws_encode_text
from flight_lab.ws_client import AsyncWsClient, http_json


def distribution(values):
    ordered = sorted(values)
    return {
        key: round(ordered[math.ceil(len(ordered) * rank) - 1], 3)
        for key, rank in (("p50", .5), ("p99", .99), ("max", 1))
    } if ordered else {}


async def play(port, ship, token, duration, ordinary_ready):
    base = f"http://127.0.0.1:{port}"
    path = f"{base}/api/v2/ships/{ship}"
    stats = Counter()
    latencies = []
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
            if ordinary_ready.is_set() and len(history) == 8:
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
        done, _ = await asyncio.wait(tasks, timeout=duration, return_when=asyncio.FIRST_COMPLETED)
        for job in done:
            job.result()
    finally:
        for job in tasks:
            job.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await stream.close()
    assert stats["ws_keyframe"] and stats["civilian_declines"] == 1 and stats["full_comms_samples"], stats
    return {**stats, "rest_ms": distribution(latencies)}


async def run(db, idle_s, active_s):
    world, credentials = create_sol_universe(db, seed=2026, player_ships=3, npc_count=105)
    for station in ("ceres_low_depot", "ceres_high_depot"):
        shortage = world.trigger_sector_crisis(
            kind="STATION_SHORTAGE_CRISIS", station_id=station, commodity_id="water_ice_kg",
        )
        assert shortage["ok"], shortage
    world.close()

    gateway_ready = asyncio.get_running_loop().create_future()
    ordinary_ready = asyncio.Event()
    open_world = universe_cli._open_world_or_exit
    start_gateway = PersistentApiGateway.start
    step = universe_cli.step_serve_world_once
    scan = CivilianWatch.advance_to
    steps_ms = []
    scheduler_cpu = watch_cpu = watch_calls = 0
    debt_ns = 0

    def opened(*args, **kwargs):
        nonlocal world
        world = open_world(*args, **kwargs)
        return world

    async def ready(gateway):
        address = await start_gateway(gateway)
        gateway_ready.set_result(address[1])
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

    def sample():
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
        }

    async def phase(seconds, clients=None):
        nonlocal debt_ns
        steps_ms.clear()
        debt_ns = 0
        before = sample()
        now = perf_counter()
        if clients is None:
            await asyncio.sleep(seconds)
            results = []
        else:
            results = await asyncio.gather(*clients)
        wall = perf_counter() - now
        after = sample()
        return {
            "wall_s": round(wall, 3),
            "deltas": {k: round(after[k] - before[k], 6) for k in (
                "sim_seconds", "logical_tick", "process_cpu_s", "scheduler_cpu_s",
                "civilian_cpu_s", "civilian_calls",
            )},
            "scheduler_calls": len(steps_ms), "scheduler_wall_ms": distribution(steps_ms),
            "max_clock_debt_ms": round(debt_ns / 1e6, 3),
            "start": before, "end": after, "clients": results,
        }

    async def ordinary_traffic():
        watch = world.ambient_events.civilian_watch
        async with asyncio.timeout(active_s - 5):
            while sum(len(rows) for rows in watch.journal.values()) != 2 or watch.active:
                await asyncio.sleep(.25)
        # Fixture burst after both private replies, so ordinary traffic cannot suppress eligibility.
        now_ns = world.runtime.clock.sim_time_ns
        for ship in ("hesper_01", "kestrel_03"):
            for index in range(12):
                assert world.comms.queue_interactive_hail(
                    ship_id=ship, sender="Fixture Port Control", text=f"Traffic bulletin {index}",
                    choices=[], now_ns=now_ns, timeout_s=15, notify=False,
                )["ok"]
            world._on_comms_mutated(ship)
        ordinary_ready.set()

    args = argparse.Namespace(db=str(db), universe_id=world.runtime.universe_id, bind="127.0.0.1",
                              port=0, rate=4, auto_recover="", daily_backups=False)
    with (
        patch.object(universe_cli, "_open_world_or_exit", opened),
        patch.object(PersistentApiGateway, "start", ready),
        patch.object(universe_cli, "step_serve_world_once", timed_step),
        patch.object(CivilianWatch, "advance_to", timed_scan),
    ):
        server = asyncio.create_task(universe_cli._serve_loop(args))
        try:
            done, _ = await asyncio.wait((server, gateway_ready), timeout=10, return_when=asyncio.FIRST_COMPLETED)
            assert done, "Server startup timed out"
            if server in done:
                raise RuntimeError(f"Server stopped at startup: {server.result()}")
            port = gateway_ready.result()
            idle = await phase(idle_s)
            accounts = credentials["accounts"]
            clients = [
                play(port, ship, accounts[account]["token"], active_s, ordinary_ready)
                for ship, account in (("hesper_01", "captain"), ("kestrel_03", "pilot2"))
            ]
            loaded = await phase(active_s, [*clients, ordinary_traffic()])
            loaded["clients"].pop()  # The fixture producer has no client traffic.
        finally:
            server.cancel()
            with suppress(asyncio.CancelledError):
                await server

    return {"seed": 2026, "npc_count": 105, "requested_rate": 4, "idle": idle, "loaded": loaded}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--idle-seconds", type=float, default=65)
    parser.add_argument("--active-seconds", type=float, default=80)
    args = parser.parse_args()
    with tempfile.NamedTemporaryFile(prefix="sol-a2-", suffix=".db") as save:
        result = asyncio.run(run(Path(save.name), args.idle_seconds, args.active_seconds))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
