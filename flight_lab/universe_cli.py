"""Dedicated loopback-default Persistent Universe server & admin CLI (PU-07).

Usage:
  python3 -m flight_lab.universe_cli create --db ./local_universe.db --out-tokens ./local_tokens.json
  python3 -m flight_lab.universe_cli serve --db ./local_universe.db --port 8770
  python3 -m flight_lab.universe_cli status --db ./local_universe.db
  python3 -m flight_lab.universe_cli recovery --db ./local_universe.db --mode freeze --commit
  python3 -m flight_lab.universe_cli backup --db ./local_universe.db --dest ./backup.db --verify
  python3 -m flight_lab.universe_cli import --db ./local_universe.db --source ./save.json --dry-run
"""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import signal
import sys
import time

from .universe.ceres_world import (
    DEFAULT_UNIVERSE_ID,
    create_ceres_universe,
    open_ceres_universe,
)
from .universe.clock import NS_PER_SECOND
from .universe.gateway_v2 import PersistentApiGateway
from .universe.importer import import_legacy_checkpoint
from .universe.storage import UniverseStore


async def _serve_loop(args: argparse.Namespace) -> int:
    world = open_ceres_universe(args.db, universe_id=args.universe_id, require_recovery_if_unclean=True)
    if world.runtime.lifecycle == "RECOVERY_REQUIRED" and args.auto_recover:
        mode = str(args.auto_recover).upper()
        prev = world.recovery.preview(
            mode=mode,
            duration_ns=int(args.recover_duration_s * NS_PER_SECOND) if args.recover_duration_s is not None else None,
        )
        if not prev.get("ok"):
            print(json.dumps({"error": "auto_recover_preview_failed", **prev}, indent=2), file=sys.stderr)
            world.store.close()
            return 2
        com = world.recovery.commit(prev["preview_hash"])
        if not com.get("ok"):
            print(json.dumps({"error": "auto_recover_commit_failed", **com}, indent=2), file=sys.stderr)
            world.store.close()
            return 2
        world.runtime = com["runtime"]
        world.auth.runtime = world.runtime

    if world.runtime.lifecycle == "READY":
        world.runtime.start()
        if args.rate in (1, 4, 8):
            world.runtime.set_shared_rate(int(args.rate), 1, principal_id="acc_admin", reason="cli_startup_rate")

    gw = PersistentApiGateway(
        world.runtime,
        world.store,
        world.auth,
        world.catalogue,
        bind_host=args.bind,
        port=int(args.port),
        recovery_mgr=world.recovery,
        planner_handler=world.autonomy.request_transfer_plans,
        autonomy_handler=world.autonomy,
        service_handler=world.services,
    )
    host, port = await gw.start()
    print(
        f"[PU] Serving {world.runtime.universe_id} on http://{host}:{port} "
        f"(Web UI: http://{host}:{port}/universe, lifecycle={world.runtime.lifecycle}, rate={world.runtime.clock.rate_num}x)",
        flush=True,
    )

    stop_ev = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_ev.set)
        except NotImplementedError:
            pass

    last_wall = time.monotonic()
    last_ckpt = last_wall
    try:
        while not stop_ev.is_set():
            await asyncio.sleep(0.25)
            now = time.monotonic()
            dt_wall = now - last_wall
            last_wall = now
            # Reload runtime ref if admin committed recovery over REST!
            if gw.runtime is not world.runtime:
                world.runtime = gw.runtime
                if world.runtime.lifecycle == "READY":
                    world.runtime.start()
            if world.runtime.lifecycle == "RUNNING" and not world.runtime.clock.paused:
                rate = world.runtime.clock.rate_num / max(1, world.runtime.clock.rate_den)
                world.advance_by_seconds(dt_wall * rate)
            if now - last_ckpt >= 10.0:
                world.persist(clean_shutdown=False, create_checkpoint=True)
                last_ckpt = now
    finally:
        await gw.close()
        world.close(clean_shutdown=True)
        print("[PU] Clean shutdown committed.", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="flight_lab.universe_cli", description="Spaceship Sim V3 Persistent Universe CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_create = sub.add_parser("create", help="Initialize a new Dawn Ceres persistent SQLite universe")
    p_create.add_argument("--db", required=True, help="Target SQLite database path")
    p_create.add_argument("--universe-id", default=DEFAULT_UNIVERSE_ID)
    p_create.add_argument("--seed", type=int, default=2026)
    p_create.add_argument("--out-tokens", default="", help="Optional JSON file path to save initial credentials (0600)")

    p_serve = sub.add_parser("serve", help="Run loopback-default Persistent Universe server + /api/v2 + /universe Web UI")
    p_serve.add_argument("--db", required=True)
    p_serve.add_argument("--universe-id", default=DEFAULT_UNIVERSE_ID)
    p_serve.add_argument("--bind", default="127.0.0.1", help="Bind address (default 127.0.0.1 loopback only)")
    p_serve.add_argument("--port", type=int, default=8770)
    p_serve.add_argument("--rate", type=int, default=1, choices=(1, 4, 8))
    p_serve.add_argument("--auto-recover", choices=("freeze", "advance"), default="")
    p_serve.add_argument("--recover-duration-s", type=float, default=None)

    p_status = sub.add_parser("status", help="Inspect persisted universe metadata & outage status")
    p_status.add_argument("--db", required=True)
    p_status.add_argument("--universe-id", default=DEFAULT_UNIVERSE_ID)

    p_rec = sub.add_parser("recovery", help="Preview or commit staged admin outage recovery")
    p_rec.add_argument("--db", required=True)
    p_rec.add_argument("--universe-id", default=DEFAULT_UNIVERSE_ID)
    p_rec.add_argument("--mode", required=True, choices=("freeze", "advance"))
    p_rec.add_argument("--duration-s", type=float, default=None)
    p_rec.add_argument("--commit", action="store_true")

    p_bak = sub.add_parser("backup", help="Create online SQLite backup & optionally verify isolated restore")
    p_bak.add_argument("--db", required=True)
    p_bak.add_argument("--dest", required=True)
    p_bak.add_argument("--universe-id", default=DEFAULT_UNIVERSE_ID)
    p_bak.add_argument("--verify", action="store_true")

    p_imp = sub.add_parser("import", help="Read-only import of a legacy v1/v2 scenario checkpoint")
    p_imp.add_argument("--db", required=True)
    p_imp.add_argument("--source", required=True)
    p_imp.add_argument("--universe-id", default=DEFAULT_UNIVERSE_ID)
    p_imp.add_argument("--owner", default="acc_captain")
    p_imp.add_argument("--dry-run", action="store_true")

    args = ap.parse_args(argv)

    if args.cmd == "create":
        world, tokens = create_ceres_universe(args.db, universe_id=args.universe_id, seed=args.seed)
        world.close(clean_shutdown=True)
        if args.out_tokens:
            p = Path(args.out_tokens)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(tokens, indent=2), encoding="utf-8")
            p.chmod(0o600)
        print(json.dumps(tokens, indent=2))
        return 0

    if args.cmd == "serve":
        return asyncio.run(_serve_loop(args))

    if args.cmd == "status":
        world = open_ceres_universe(args.db, universe_id=args.universe_id, require_recovery_if_unclean=True)
        try:
            out = {
                "outage": world.recovery.inspect_outage(),
                "lifecycle": world.runtime.lifecycle,
                "sim_time_ns": str(world.runtime.clock.sim_time_ns),
                "ships": {sid: n.to_dict() for sid, n in world.scheduler.nodes.items()},
                "services": world.services.export_state(),
            }
            print(json.dumps(out, indent=2))
        finally:
            world.store.close()
        return 0

    if args.cmd == "recovery":
        world = open_ceres_universe(args.db, universe_id=args.universe_id, require_recovery_if_unclean=True)
        try:
            prev = world.recovery.preview(
                mode=args.mode.upper(),
                duration_ns=int(args.duration_s * NS_PER_SECOND) if args.duration_s is not None else None,
            )
            if not prev.get("ok") or not args.commit:
                print(json.dumps(prev, indent=2))
                return 0 if prev.get("ok") else 1
            com = world.recovery.commit(prev["preview_hash"])
            out = {k: v for k, v in com.items() if k != "runtime"}
            print(json.dumps(out, indent=2))
            return 0 if com.get("ok") else 1
        finally:
            world.store.close()

    if args.cmd == "backup":
        with UniverseStore(args.db) as store:
            b = store.backup_to(args.dest)
            if args.verify:
                b["verified"] = UniverseStore.verify_backup(args.dest, args.universe_id)
            print(json.dumps(b, indent=2))
        return 0

    if args.cmd == "import":
        world = open_ceres_universe(args.db, universe_id=args.universe_id, require_recovery_if_unclean=False)
        try:
            rep = import_legacy_checkpoint(
                world.store, world.runtime, args.source, owner_account_id=args.owner, dry_run=args.dry_run
            )
            print(json.dumps(rep, indent=2))
            return 0 if rep.get("ok") else 1
        finally:
            world.store.close()

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
