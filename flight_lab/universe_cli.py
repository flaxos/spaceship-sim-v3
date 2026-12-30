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
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from .universe.auth import VALID_CREW_ROLES
from .universe.ceres_world import (
    CeresPersistentWorld,
    DEFAULT_UNIVERSE_ID,
    create_ceres_universe,
    migrate_universe_catalogue,
    open_ceres_universe,
)
from .universe.clock import NS_PER_SECOND
from .universe.ephemeris import CATALOGUE_VERSION_CERES, CATALOGUE_VERSION_SOL
from .universe.gateway_v2 import PersistentApiGateway
from .universe.importer import import_legacy_checkpoint
from .universe.storage import SingleWriterLockError, UniverseStore

DEFAULT_PU_DIR = Path.home() / ".local" / "share" / "spaceship-sim-v3" / "pu"


def _resolve_cli_catalogue_version(raw_cat: str | None) -> str:
    val = str(raw_cat or "ceres").strip().lower()
    if val in ("sol", CATALOGUE_VERSION_SOL):
        return CATALOGUE_VERSION_SOL
    if val in ("ceres", CATALOGUE_VERSION_CERES):
        return CATALOGUE_VERSION_CERES
    from .creation.registry import get_content_registry

    if not get_content_registry().has_catalogue(val):
        raise ValueError(f"unknown_catalogue:{val} (expected 'ceres', 'sol', or a saved CS-06 custom catalogue ID)")
    return val


def _probe_health(host: str, port: int, timeout_s: float = 0.7) -> dict | None:
    try:
        with urlopen(f"http://{host}:{port}/health", timeout=timeout_s) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None
    return None


def _probe_ready(base_url: str, timeout_s: float = 0.7) -> tuple[int, dict | None]:
    url = base_url.rstrip("/") + "/ready"
    try:
        with urlopen(url, timeout=timeout_s) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except HTTPError as err:
        try:
            return err.code, json.loads(err.read().decode("utf-8"))
        except Exception:
            return err.code, None
    except Exception:
        return 0, None


def _verify_token_live(base_url: str, token: str, timeout_s: float = 0.8) -> dict | None:
    if not token:
        return None
    req = Request(
        base_url.rstrip("/") + "/api/v2/universe",
        headers={"Authorization": f"Bearer {token.strip()}"},
        method="GET",
    )
    try:
        with urlopen(req, timeout=timeout_s) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None
    return None


def _candidate_token_files(extra_paths: list[Path] | None = None) -> list[Path]:
    raw: list[Path] = []
    if extra_paths:
        raw.extend(extra_paths)
    raw.extend([
        DEFAULT_PU_DIR / "ceres_tokens.json",
        Path.home() / "ceres_tokens.json",
        Path.cwd() / "ceres_tokens.json",
    ])
    seen: set[str] = set()
    out: list[Path] = []
    for p in raw:
        try:
            key = str(p.expanduser().resolve())
        except Exception:
            key = str(p)
        if key not in seen:
            seen.add(key)
            out.append(p.expanduser())
    return out


def _discover_matching_tokens(
    base_url: str,
    extra_paths: list[Path] | None = None,
) -> tuple[Path | None, dict | None, dict | None]:
    """Find the local ceres_tokens.json file whose credentials actually authenticate with base_url (HTTP 200)."""
    for path in _candidate_token_files(extra_paths):
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, dict) or not isinstance(data.get("accounts"), dict):
            continue
        accounts = data["accounts"]
        # Prefer captain, then crew, then admin, then any role
        probe_order = ["captain", "crew", "admin"] + [k for k in accounts.keys() if k not in ("captain", "crew", "admin")]
        for role_key in probe_order:
            acc = accounts.get(role_key)
            if not isinstance(acc, dict):
                continue
            tok = str(acc.get("token", "")).strip()
            info = _verify_token_live(base_url, tok)
            if info is not None:
                return path, data, info
    return None, None, None


def _build_web_url(base_url: str, accounts: dict, ship_id: str) -> str:
    cap_tok = str((accounts.get("captain") or {}).get("token", "")).strip()
    adm_tok = str((accounts.get("admin") or {}).get("token", "")).strip()
    if not cap_tok:
        return f"{base_url}/universe"
    frag = f"token={quote(cap_tok, safe='')}&ship={quote(ship_id, safe='')}"
    if adm_tok:
        frag += f"&admin_token={quote(adm_tok, safe='')}"
    return f"{base_url}/universe#{frag}"


def _discover_local(args: argparse.Namespace) -> int:
    base_url = str(args.url or "http://127.0.0.1:8770").strip().rstrip("/")
    extra = [Path(args.tokens)] if getattr(args, "tokens", "") else []
    status, ready_doc = _probe_ready(base_url)
    if status == 0 or ready_doc is None:
        print(json.dumps({
            "ok": True,
            "online": False,
            "ready": False,
            "lifecycle": "OFFLINE",
            "server_url": base_url,
            "matched": False,
            "reason": "server_offline",
            "accounts": {},
        }, indent=2))
        return 0
    matched_path, tokens, info = _discover_matching_tokens(base_url, extra)
    if matched_path is not None and tokens is not None:
        ship_id = str(tokens.get("ship_id", "hesper_01"))
        accounts = tokens.get("accounts", {})
        print(json.dumps({
            "ok": True,
            "online": True,
            "ready": bool(ready_doc.get("ready", False)),
            "lifecycle": str(ready_doc.get("lifecycle", "UNKNOWN")),
            "server_url": base_url,
            "matched": True,
            "tokens_path": str(matched_path),
            "ship_id": ship_id,
            "universe_id": str((info or {}).get("universe_id", tokens.get("universe_id", DEFAULT_UNIVERSE_ID))),
            "web_url": _build_web_url(base_url, accounts, ship_id),
            "accounts": accounts,
        }, indent=2))
        return 0
    print(json.dumps({
        "ok": True,
        "online": True,
        "ready": bool(ready_doc.get("ready", False)),
        "lifecycle": str(ready_doc.get("lifecycle", "UNKNOWN")),
        "server_url": base_url,
        "matched": False,
        "reason": "no_matching_local_tokens",
        "accounts": {},
    }, indent=2))
    return 0


_WRITER_LOCKED_EXIT = 4


def _report_quickstart_lock() -> int:
    print(json.dumps({
        "ok": False,
        "reason": "universe_db_locked",
        "message": (
            "Another process holds this universe save's writer lock. "
            "If it is your running Persistent Universe server, enter its Server URL "
            "and matching Account Token, then click CONNECT PERSISTENT UNIVERSE."
        ),
    }, indent=2))
    return _WRITER_LOCKED_EXIT


def _quickstart_local(args: argparse.Namespace) -> int:
    pu_dir = Path(args.dir) if args.dir else DEFAULT_PU_DIR
    db_path = Path(args.db) if args.db else (pu_dir / "ceres_pu.db")
    tok_path = Path(args.tokens) if args.tokens else (pu_dir / "ceres_tokens.json")
    pid_path = pu_dir / "ceres_server.pid"
    log_path = pu_dir / "ceres_server.log"

    host = str(args.bind)
    port = int(args.port)
    base_url = f"http://{host}:{port}"

    # 1. Check whether a Persistent Universe server is ALREADY healthy on host:port BEFORE creating any DB!
    health = _probe_health(host, port)
    already_running = health is not None
    created_now = False
    pid = None

    if already_running:
        # Probe local token files live against /api/v2/universe so we NEVER return mismatched 401 tokens!
        extra_search = [tok_path] if args.tokens else [tok_path]
        matched_path, matched_tokens, _info = _discover_matching_tokens(base_url, extra_search)
        if matched_path is None or matched_tokens is None:
            print(json.dumps({
                "ok": False,
                "reason": "port_in_use_token_mismatch",
                "server_url": base_url,
                "message": (
                    f"A Persistent Universe server is already running at {base_url}, "
                    "but none of your local ceres_tokens.json files authenticate with it. "
                    "Connect with the matching Account Token or supply its --tokens file."
                ),
            }, indent=2))
            return 3
        tok_path = matched_path
        tokens = matched_tokens
        if pid_path.exists():
            try:
                pid = int(pid_path.read_text(encoding="utf-8").strip())
            except Exception:
                pid = None
    else:
        # Check an existing lock without changing its contents or opening the save.
        try:
            with Path(f"{db_path}.lock").open("rb") as lock:
                fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except FileNotFoundError:
            pass
        except BlockingIOError:
            return _report_quickstart_lock()

        pu_dir.mkdir(parents=True, exist_ok=True)
        if not db_path.exists():
            cat_ver = _resolve_cli_catalogue_version(getattr(args, "catalogue", "ceres"))
            req_npcs = int(getattr(args, "npcs", -1))
            if req_npcs >= 0:
                npc_n = req_npcs
            else:
                npc_n = 105 if cat_ver == CATALOGUE_VERSION_SOL else (0 if cat_ver == CATALOGUE_VERSION_CERES else 16)
            starter_drv = str(getattr(args, "drive", "") or "epstein_torch").strip()
            req_pships = int(getattr(args, "player_ships", 3))
            world, tokens = create_ceres_universe(
                db_path,
                universe_id=args.universe_id,
                seed=args.seed,
                catalogue_version=cat_ver,
                npc_count=npc_n,
                starter_drive=starter_drv,
                player_ships=max(1, req_pships),
            )
            if args.economy:
                world.logistics.enable_economy()
            world.close(clean_shutdown=True)
            tok_path.write_text(json.dumps(tokens, indent=2), encoding="utf-8")
            tok_path.chmod(0o600)
            created_now = True
        elif tok_path.exists():
            tokens = json.loads(tok_path.read_text(encoding="utf-8"))
        else:
            tokens = {"universe_id": args.universe_id, "ship_id": "hesper_01", "accounts": {}}

        cmd = [
            sys.executable, "-m", "flight_lab.universe_cli", "serve",
            "--db", str(db_path),
            "--universe-id", str(args.universe_id),
            "--bind", host,
            "--port", str(port),
            "--rate", str(int(args.rate)),
        ]
        if args.auto_recover:
            cmd.extend(["--auto-recover", str(args.auto_recover)])
        with open(log_path, "a", encoding="utf-8") as lf:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=lf,
                stderr=lf,
                start_new_session=True,
                close_fds=True,
            )
            pid = int(proc.pid)
        pid_path.write_text(f"{pid}\n", encoding="utf-8")
        deadline = time.monotonic() + 6.0
        healthy = None
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            healthy = _probe_health(host, port, timeout_s=0.5)
            if healthy is not None:
                break
            time.sleep(0.15)
        if healthy is None:
            if proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=2.0)
                except Exception:
                    pass
            pid_path.unlink(missing_ok=True)
            if proc.returncode == _WRITER_LOCKED_EXIT:
                return _report_quickstart_lock()
            print(json.dumps({
                "ok": False,
                "reason": "server_failed_to_become_healthy",
                "log": str(log_path),
                "message": f"Local Persistent Universe did not become healthy. See {log_path}.",
            }, indent=2))
            return 2

        # Verify live auth right after startup so we guarantee 200 OK credentials!
        matched_path, matched_tokens, _info = _discover_matching_tokens(base_url, [tok_path])
        if matched_path is None or matched_tokens is None:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                pass
            pid_path.unlink(missing_ok=True)
            print(json.dumps({
                "ok": False,
                "reason": "tokens_file_missing_or_stale",
                "server_url": base_url,
                "db_path": str(db_path),
                "tokens_path": str(tok_path),
                "message": (
                    f"Server started using {db_path}, but {tok_path} does not authenticate against it. "
                    "Restore its original ceres_tokens.json or create a fresh universe."
                ),
            }, indent=2))
            return 3
        tok_path = matched_path
        tokens = matched_tokens

    accounts = tokens.get("accounts", {})
    ship_id = str(tokens.get("ship_id", "hesper_01"))
    web_url = _build_web_url(base_url, accounts, ship_id)
    out = {
        "ok": True,
        "created_now": created_now,
        "already_running": already_running,
        "verified_live": True,
        "pid": pid,
        "server_url": base_url,
        "web_url": web_url,
        "db_path": str(db_path),
        "tokens_path": str(tok_path),
        "log_path": str(log_path),
        "ship_id": ship_id,
        "accounts": accounts,
    }
    print(json.dumps(out, indent=2))
    return 0


def _stop_local(args: argparse.Namespace) -> int:
    pu_dir = Path(args.dir) if args.dir else DEFAULT_PU_DIR
    pid_path = pu_dir / "ceres_server.pid"
    if not pid_path.exists():
        print(json.dumps({"ok": True, "stopped": False, "reason": "no_pid_file"}))
        return 0
    try:
        pid = int(pid_path.read_text(encoding="utf-8").strip())
    except Exception:
        pid_path.unlink(missing_ok=True)
        print(json.dumps({"ok": True, "stopped": False, "reason": "invalid_pid"}))
        return 0
    cmdline_p = Path(f"/proc/{pid}/cmdline")
    if cmdline_p.exists():
        try:
            cmdline = cmdline_p.read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="ignore")
            if "universe_cli" not in cmdline and "flight_lab" not in cmdline:
                pid_path.unlink(missing_ok=True)
                print(json.dumps({"ok": False, "stopped": False, "reason": "pid_reused_mismatch", "pid": pid}))
                return 1
        except Exception:
            pass
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pid_path.unlink(missing_ok=True)
        print(json.dumps({"ok": True, "stopped": False, "reason": "already_exited", "pid": pid}))
        return 0
    deadline = time.monotonic() + 6.0
    exited = False
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
            time.sleep(0.1)
        except ProcessLookupError:
            exited = True
            break
    if not exited:
        print(json.dumps({"ok": False, "stopped": False, "reason": "stop_timeout", "pid": pid}))
        return 1
    pid_path.unlink(missing_ok=True)
    print(json.dumps({"ok": True, "stopped": True, "pid": pid}))
    return 0


def step_serve_world_once(
    world: CeresPersistentWorld,
    gw: PersistentApiGateway | None = None,
    *,
    max_60hz_steps: int = 120,
) -> dict[str, object]:
    """Advance `world` using its shared UniverseClock monotonic target and debt (never clamp elapsed wall time)."""
    if gw is not None and gw.runtime is not world.runtime:
        world.rebind_runtime(gw.runtime)
        if world.runtime.lifecycle == "READY":
            world.runtime.start()
    rt = world.runtime
    clk = rt.clock
    if rt.lifecycle != "RUNNING" or clk.paused:
        return {"advanced": False, "sim_time_ns": int(clk.sim_time_ns), "debt_ns": int(clk.debt_ns)}
    target_ns = clk.target_sim_time_ns()
    if target_ns < clk.next_tick_boundary_ns():
        return {"advanced": False, "sim_time_ns": int(clk.sim_time_ns), "debt_ns": int(clk.debt_ns)}
    res = world.advance_to(target_ns, max_60hz_steps=max_60hz_steps)
    clk._debt_ns = max(0, target_ns - int(clk.sim_time_ns))
    return {"advanced": True, "target_ns": int(target_ns), "debt_ns": int(clk.debt_ns), **res}


def _open_world_or_exit(
    db_path: str | Path,
    *,
    universe_id: str = DEFAULT_UNIVERSE_ID,
    require_recovery_if_unclean: bool = True,
    read_only: bool = False,
) -> CeresPersistentWorld | None:
    try:
        return open_ceres_universe(
            db_path,
            universe_id=universe_id,
            require_recovery_if_unclean=require_recovery_if_unclean,
            read_only=read_only,
        )
    except FileNotFoundError:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "universe_db_not_found",
                    "db_path": str(db_path),
                    "hint": (
                        f"Database '{db_path}' does not exist yet. "
                        f"Initialize it first with: python3 -m flight_lab.universe_cli create --db {db_path} --catalogue sol "
                        "(or run 'make universe' for the default local persistent universe)."
                    ),
                },
                indent=2,
            ),
            file=sys.stderr,
        )
        return None
    except KeyError as exc:
        msg = exc.args[0] if exc.args else str(exc)
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": str(msg),
                    "db_path": str(db_path),
                    "universe_id": str(universe_id),
                    "hint": (
                        f"Universe '{universe_id}' was not found in '{db_path}'. "
                        f"Check --universe-id or initialize a fresh DB with: "
                        f"python3 -m flight_lab.universe_cli create --db {db_path} --catalogue sol"
                    ),
                },
                indent=2,
            ),
            file=sys.stderr,
        )
        return None


async def _serve_loop(args: argparse.Namespace) -> int:
    world = _open_world_or_exit(args.db, universe_id=args.universe_id, require_recovery_if_unclean=True)
    if world is None:
        return 2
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
        world.rebind_runtime(com["runtime"])

    if world.runtime.lifecycle == "READY":
        world.runtime.start()
        if args.rate is not None and args.rate in (1, 4, 8, 16, 64, 256):
            admin_id = sorted(world.runtime.admins)[0] if world.runtime.admins else "acc_admin"
            world.runtime.set_shared_rate(int(args.rate), 1, principal_id=admin_id, reason="cli_startup_rate")

    def _on_gw_recovery(new_rt):
        world.rebind_runtime(new_rt)
        if world.runtime.lifecycle == "READY":
            world.runtime.start()

    gw: PersistentApiGateway | None = None

    def _on_gw_admin_wipe(**kwargs):
        res = world.wipe_and_reinitialize(**kwargs)
        if gw is not None and res.get("ok"):
            gw.runtime = world.runtime
            gw.catalogue = world.catalogue
            gw.auth = world.auth
            gw.auth.on_revocation = gw._on_auth_revocation
            gw.recovery_mgr = world.recovery
            gw.planner_handler = world.autonomy.request_transfer_plans
            gw.autonomy_handler = world.autonomy
            gw.service_handler = world.services
            gw.comms_handler = world.comms
            gw.logistics_handler = world.logistics
            gw.combat_handler = world.combat
            gw.commission_replacement_handler = world.commission_replacement_ship
            gw.metrics_handler = world.collect_operational_metrics
            gw.advance_milestone_handler = world.advance_to_milestone
            gw.on_admin_spawn_ship = world.spawn_player_ship
        return res

    allowed_origins: set[str] = set()
    for raw_o in (getattr(args, "allowed_origin", None) or ()):
        s_o = str(raw_o).strip().rstrip("/")
        if s_o:
            allowed_origins.add(s_o)
    if str(args.bind) not in ("0.0.0.0", "::", ""):
        allowed_origins.add(f"http://{args.bind}:{int(args.port)}")

    pub_hard = bool(getattr(args, "public_hardening", False))
    trusted_px: set[str] = set()
    for raw_px in (getattr(args, "trusted_proxy", None) or ()):
        sp = str(raw_px).strip()
        if sp:
            trusted_px.add(sp)
    if pub_hard and not trusted_px:
        trusted_px = {"127.0.0.1", "::1"}

    gw = PersistentApiGateway(
        world.runtime,
        world.store,
        world.auth,
        world.catalogue,
        bind_host=args.bind,
        port=int(args.port),
        allowed_origins=allowed_origins,
        public_hardening=pub_hard,
        trusted_proxies=trusted_px,
        recovery_mgr=world.recovery,
        planner_handler=world.autonomy.request_transfer_plans,
        autonomy_handler=world.autonomy,
        service_handler=world.services,
        comms_handler=world.comms,
        logistics_handler=world.logistics,
        combat_handler=world.combat,
        commission_replacement_handler=world.commission_replacement_ship,
        metrics_handler=world.collect_operational_metrics,
        advance_milestone_handler=world.advance_to_milestone,
        on_recovery_committed=_on_gw_recovery,
        on_admin_wipe=_on_gw_admin_wipe,
        on_admin_spawn_ship=world.spawn_player_ship,
        director_handler=world.director,
        before_clock_change=lambda: step_serve_world_once(world, gw, max_60hz_steps=600),
    )
    world.director.on_world_rebound = lambda: gw.rebind_from_world(world) if gw is not None else None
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

    last_ckpt_s = world.runtime.clock.monotonic_ns_fn() / float(NS_PER_SECOND)
    daily_bak_enabled = bool(getattr(args, "daily_backups", False) or getattr(args, "backup_dir", ""))
    bak_dir = (
        Path(args.backup_dir)
        if getattr(args, "backup_dir", "")
        else (Path(args.db).resolve().parent / "backups")
    )
    bak_interval_s = max(60.0, float(getattr(args, "backup_interval_hours", 24.0)) * 3600.0)
    bak_keep = max(1, int(getattr(args, "backup_keep", 7)))
    last_bak_s = last_ckpt_s
    try:
        while not stop_ev.is_set():
            clk = world.runtime.clock
            has_ws = bool(getattr(gw, "_ws_sessions", None))
            has_manual = bool(world.runtime._manual_watchdogs)
            has_assist = any(
                getattr(getattr(r.actor, "assist", None), "mode", "MANUAL") != "MANUAL"
                for r in world.runtime.registry.active_ships()
            )
            if has_manual:
                poll_s = 0.008
            elif clk.debt_ns > 0 or has_assist:
                poll_s = 0.016
            elif has_ws:
                poll_s = 0.05
            else:
                poll_s = 0.5
            await asyncio.sleep(poll_s)
            # While a pilot holds armed manual control, cap per-yield step chunks to 2 ticks (~1-4 ms)
            # so asyncio ALWAYS drains incoming WS input heartbeats well within the 250 ms watchdog!
            step_budget = 2 if has_manual else 30
            step_serve_world_once(world, gw, max_60hz_steps=step_budget)
            if has_manual and world.runtime.clock.debt_ns > 0:
                await asyncio.sleep(0)
            now_s = world.runtime.clock.monotonic_ns_fn() / float(NS_PER_SECOND)
            ckpt_elapsed = now_s - last_ckpt_s
            if has_manual and ckpt_elapsed >= 60.0:
                # Durable commands already commit immediately; avoid 500ms checkpoint stall mid-manual burn.
                world.persist(clean_shutdown=False, create_checkpoint=False)
                last_ckpt_s = now_s
            elif (has_ws or has_assist) and ckpt_elapsed >= 30.0:
                world.persist(clean_shutdown=False, create_checkpoint=True)
                last_ckpt_s = now_s
            elif not has_manual and not has_ws and not has_assist and ckpt_elapsed >= 60.0:
                world.persist(clean_shutdown=False, create_checkpoint=True)
                last_ckpt_s = now_s
            if daily_bak_enabled and not has_manual and (now_s - last_bak_s) >= bak_interval_s:
                try:
                    rot = world.store.rotate_backups(
                        bak_dir,
                        universe_id=world.runtime.universe_id,
                        keep=bak_keep,
                        expected_catalogue_hash=world.catalogue.catalogue_hash,
                    )
                    print(f"[PU] Daily backup verified: {rot['created']} (kept={len(rot['kept'])}, pruned={len(rot['pruned'])})", flush=True)
                except Exception as exc:
                    print(f"[PU] WARNING: daily backup failed (existing backups preserved): {exc}", file=sys.stderr, flush=True)
                last_bak_s = now_s
    finally:
        await gw.close()
        clean = world.runtime.lifecycle not in ("RECOVERY_REQUIRED", "PREVIEW", "RECOVERING", "QUARANTINED")
        world.close(clean_shutdown=clean)
        print("[PU] Clean shutdown committed.", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="flight_lab.universe_cli", description="Spaceship Sim V3 Persistent Universe CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_create = sub.add_parser("create", help="Initialize a new Persistent Universe SQLite database")
    p_create.add_argument("--db", required=True, help="Target SQLite database path")
    p_create.add_argument("--universe-id", default=DEFAULT_UNIVERSE_ID)
    p_create.add_argument("--seed", type=int, default=2026)
    p_create.add_argument("--catalogue", default="ceres", help="Catalogue ID: 'ceres', 'sol', or a CS-06 custom catalogue ID")
    p_create.add_argument("--drive", choices=("", "epstein_torch", "fusion_torch", "ceres_courier_ntr"), default="", help="Starter drive (default: epstein_torch on sol, ceres_courier_ntr on ceres)")
    p_create.add_argument("--player-ships", type=int, default=-1, help="Starter player-controllable ships (-1 = auto: 3 on sol, 1 on ceres)")
    p_create.add_argument("--npcs", type=int, default=-1, help="Persistent NPC freighter count (-1 = auto: 0 ceres, 105 sol)")
    p_create.add_argument("--out-tokens", default="", help="Optional JSON file path to save initial credentials (0600)")

    p_serve = sub.add_parser("serve", help="Run loopback-default Persistent Universe server + /api/v2 + /universe Web UI")
    p_serve.add_argument("--db", required=True)
    p_serve.add_argument("--universe-id", default=DEFAULT_UNIVERSE_ID)
    p_serve.add_argument("--bind", default="127.0.0.1", help="Bind address (default 127.0.0.1 loopback only)")
    p_serve.add_argument("--port", type=int, default=8770)
    p_serve.add_argument("--allowed-origin", action="append", default=[], help="Additional trusted browser Origin URL (repeatable, e.g. http://192.168.193.11:8770)")
    p_serve.add_argument("--rate", type=int, default=None, choices=(1, 4, 8, 16, 64, 256))
    p_serve.add_argument("--auto-recover", choices=("freeze", "advance"), default="")
    p_serve.add_argument("--recover-duration-s", type=float, default=None)
    p_serve.add_argument("--daily-backups", action="store_true", help="Enable periodic verified SQLite backup rotation")
    p_serve.add_argument("--backup-dir", default="", help="Directory for rotated backups (defaults to <db_dir>/backups when --daily-backups set)")
    p_serve.add_argument("--backup-interval-hours", type=float, default=24.0, help="Hours between automatic backups")
    p_serve.add_argument("--backup-keep", type=int, default=7, help="Maximum rotated backups to retain")
    p_serve.add_argument("--public-hardening", action="store_true", help="Enable opt-in per-IP rate limiting, strict origin checks, DENY framing & 16 KiB unauth body caps")
    p_serve.add_argument("--trusted-proxy", action="append", default=[], help="Reverse-proxy IP permitted to supply X-Forwarded-For under --public-hardening (repeatable)")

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

    p_brot = sub.add_parser("backup-rotate", help="Create a verified timestamped backup and prune oldest beyond --keep")
    p_brot.add_argument("--db", required=True)
    p_brot.add_argument("--backup-dir", required=True)
    p_brot.add_argument("--keep", type=int, default=7)
    p_brot.add_argument("--universe-id", default=DEFAULT_UNIVERSE_ID)

    p_upchk = sub.add_parser("upgrade-check", help="Dry-run migrations, verify backup & reconcile ledger on an isolated temp copy")
    p_upchk.add_argument("--db", required=True)
    p_upchk.add_argument("--universe-id", default=DEFAULT_UNIVERSE_ID)

    p_cmp = sub.add_parser("compact", help="Compact terminal NPC history, prune excess checkpoints & VACUUM SQLite DB (PU-36)")
    p_cmp.add_argument("--db", required=True)
    p_cmp.add_argument("--universe-id", default=DEFAULT_UNIVERSE_ID)
    p_cmp.add_argument("--keep-checkpoints", type=int, default=4)

    p_imp = sub.add_parser("import", help="Read-only import of a legacy v1/v2 scenario checkpoint")
    p_imp.add_argument("--db", required=True)
    p_imp.add_argument("--source", required=True)
    p_imp.add_argument("--universe-id", default=DEFAULT_UNIVERSE_ID)
    p_imp.add_argument("--owner", default="acc_captain")
    p_imp.add_argument("--dry-run", action="store_true")

    p_mig = sub.add_parser("migrate", help="Migrate an existing verified universe DB to another catalogue version")
    p_mig.add_argument("--db", required=True)
    p_mig.add_argument("--universe-id", default=DEFAULT_UNIVERSE_ID)
    p_mig.add_argument("--to", choices=("ceres", "sol"), default="sol")
    p_mig.add_argument("--backup", default="", help="Optional pre-migration backup DB path")

    p_qs = sub.add_parser("quickstart", help="One-step create (if needed) + detached local PU server")
    p_qs.add_argument("--dir", default="", help="State directory (default ~/.local/share/spaceship-sim-v3/pu)")
    p_qs.add_argument("--db", default="")
    p_qs.add_argument("--tokens", default="")
    p_qs.add_argument("--universe-id", default=DEFAULT_UNIVERSE_ID)
    p_qs.add_argument("--seed", type=int, default=2026)
    p_qs.add_argument("--catalogue", default="ceres", help="Catalogue ID: 'ceres', 'sol', or a CS-06 custom catalogue ID")
    p_qs.add_argument("--drive", choices=("epstein_torch", "fusion_torch", "ceres_courier_ntr"), default="epstein_torch", help="Starter drive for fresh DB (default epstein_torch)")
    p_qs.add_argument("--player-ships", type=int, default=3, help="Starter controllable player ships for fresh DB (default 3)")
    p_qs.add_argument("--npcs", type=int, default=-1)
    p_qs.add_argument("--economy", action="store_true", help="Enable station production and demand in a fresh world even with zero NPC ships")
    p_qs.add_argument("--bind", default="127.0.0.1")
    p_qs.add_argument("--port", type=int, default=8770)
    p_qs.add_argument("--rate", type=int, default=4, choices=(1, 4, 8, 16, 64, 256))
    p_qs.add_argument("--auto-recover", choices=("freeze", "advance", ""), default="freeze")

    p_disc = sub.add_parser("discover", help="Probe a PU server and match local ceres_tokens.json credentials live")
    p_disc.add_argument("--url", default="http://127.0.0.1:8770")
    p_disc.add_argument("--tokens", default="")

    p_stop = sub.add_parser("stop", help="Cleanly stop the detached local PU server (SIGTERM + WAL checkpoint)")
    p_stop.add_argument("--dir", default="")

    p_rot = sub.add_parser("rotate-token", help="Rotate bearer credential for an account (offline --db or live --url)")
    p_rot.add_argument("--db", default="", help="Offline SQLite database path (when server is stopped)")
    p_rot.add_argument("--universe-id", default=DEFAULT_UNIVERSE_ID)
    p_rot.add_argument("--account", required=True, help="Account ID to rotate (e.g. acc_captain, acc_crew, acc_admin)")
    p_rot.add_argument("--url", default="", help="Live PU server base URL (e.g. http://127.0.0.1:8770)")
    p_rot.add_argument("--admin-token", default="", help="Admin bearer token when using --url")
    p_rot.add_argument("--tokens", default="", help="Optional tokens JSON file to update atomically (0600)")

    p_wipe = sub.add_parser("wipe", help="Admin-only UAT server wipe (backs up DB, wipes state, respawns docked ship)")
    p_wipe.add_argument("--db", default="", help="Offline SQLite database path (when server is stopped)")
    p_wipe.add_argument("--universe-id", default=DEFAULT_UNIVERSE_ID)
    p_wipe.add_argument("--url", default="", help="Live PU server base URL (e.g. http://127.0.0.1:8770)")
    p_wipe.add_argument("--admin-token", default="", help="Admin bearer token when using --url")
    p_wipe.add_argument("--catalogue", default=None, help="Optional target catalogue ('ceres', 'sol', or CS-06 custom catalogue ID)")
    p_wipe.add_argument("--drive", choices=("", "epstein_torch", "fusion_torch", "ceres_courier_ntr"), default="", help="Optional starter drive after wipe (default: keep current)")
    p_wipe.add_argument("--player-ships", type=int, default=3, help="Starter controllable player ships after wipe (default 3)")
    p_wipe.add_argument("--npcs", type=int, default=-1, help="Persistent NPC freighter count (-1 = auto)")
    p_wipe.add_argument("--seed", type=int, default=None)
    p_wipe.add_argument("--confirm", required=True, help="Must be literally WIPE_UNIVERSE")
    p_wipe.add_argument("--rotate-credentials", action="store_true", help="Issue brand-new credentials instead of preserving existing tokens")

    p_spawn = sub.add_parser("spawn-ship", help="Admin-only: spawn extra controllable player ship(s) into a live or offline PU DB")
    p_spawn.add_argument("--db", default="", help="Offline SQLite database path (when server is stopped)")
    p_spawn.add_argument("--universe-id", default=DEFAULT_UNIVERSE_ID)
    p_spawn.add_argument("--url", default="", help="Live PU server base URL (e.g. http://127.0.0.1:8770)")
    p_spawn.add_argument("--admin-token", default="", help="Admin bearer token when using --url")
    p_spawn.add_argument("--tokens", default="", help="Optional ceres_tokens.json to update if --ensure-starter-fleet creates pilot2")
    p_spawn.add_argument("--ship-id", default="", help="Optional explicit ship ID (auto-generated if omitted)")
    p_spawn.add_argument("--hull", default="corvette_escort", choices=("lab_courier", "corvette_escort", "kestrel_recon", "morrigan_patrol", "heavy_tug", "bastion_gunship"))
    p_spawn.add_argument("--station", default="ceres_low_depot")
    p_spawn.add_argument("--berth", default="")
    p_spawn.add_argument("--drive", default="epstein_torch", choices=("epstein_torch", "fusion_torch", "ceres_courier_ntr"))
    p_spawn.add_argument("--owner", default="acc_captain")
    p_spawn.add_argument("--ensure-starter-fleet", action="store_true", help="Offline --db: ensure meridian_02, kestrel_03 & acc_pilot2 exist without wiping")

    p_inv = sub.add_parser("create-invite", help="Admin-only: generate a single-use invite code that mints a player token")
    p_inv.add_argument("--db", default="", help="Offline SQLite database path (when server is stopped)")
    p_inv.add_argument("--universe-id", default=DEFAULT_UNIVERSE_ID)
    p_inv.add_argument("--url", default="", help="Live PU server base URL")
    p_inv.add_argument("--admin-token", default="", help="Admin bearer token when using --url")
    p_inv.add_argument("--ship", default="", help="Optional ship_id to grant crew roles on redemption")
    p_inv.add_argument("--role", default="HELM,ENGINEERING,OPS", help="Comma-separated crew roles when --ship is provided")
    p_inv.add_argument("--target-role", choices=("MEMBER", "ADMIN"), default="MEMBER")

    args = ap.parse_args(argv)

    if args.cmd == "quickstart":
        try:
            return _quickstart_local(args)
        except SingleWriterLockError:
            return _report_quickstart_lock()

    if args.cmd == "discover":
        return _discover_local(args)

    if args.cmd == "stop":
        return _stop_local(args)

    if args.cmd == "wipe":
        if str(args.confirm).strip() != "WIPE_UNIVERSE":
            print(json.dumps({"ok": False, "error": "wipe_confirm_required", "expected_confirm": "WIPE_UNIVERSE"}), file=sys.stderr)
            return 2
        preserve_creds = not bool(args.rotate_credentials)
        if args.url:
            if not args.admin_token:
                print(json.dumps({"ok": False, "error": "admin_token_required_for_live_wipe"}), file=sys.stderr)
                return 2
            payload: dict[str, object] = {
                "confirm": "WIPE_UNIVERSE",
                "preserve_credentials": preserve_creds,
            }
            if args.catalogue:
                payload["catalogue"] = args.catalogue
            if getattr(args, "drive", ""):
                payload["drive_profile"] = str(args.drive)
            if int(getattr(args, "player_ships", 3)) >= 1:
                payload["player_ships"] = int(args.player_ships)
            if int(args.npcs) >= 0:
                payload["npc_count"] = int(args.npcs)
            if args.seed is not None:
                payload["seed"] = int(args.seed)
            req = Request(
                args.url.rstrip("/") + "/api/v2/admin/wipe",
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {args.admin_token.strip()}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            try:
                with urlopen(req, timeout=15.0) as resp:
                    res = json.loads(resp.read().decode("utf-8"))
            except HTTPError as err:
                body = err.read().decode("utf-8", errors="ignore")
                print(body or json.dumps({"ok": False, "http_status": err.code}), file=sys.stderr)
                return 1
            print(json.dumps(res, indent=2))
            return 0 if res.get("ok") else 1
        if args.db:
            world = _open_world_or_exit(args.db, universe_id=args.universe_id, require_recovery_if_unclean=False)
            if world is None:
                return 2
            try:
                res = world.wipe_and_reinitialize(
                    catalogue_version=args.catalogue,
                    npc_count=None if int(args.npcs) < 0 else int(args.npcs),
                    seed=args.seed,
                    starter_drive=str(args.drive) if getattr(args, "drive", "") else None,
                    player_ships=int(getattr(args, "player_ships", 3)),
                    preserve_credentials=preserve_creds,
                    admin_principal_id="cli_admin",
                )
                world.persist(clean_shutdown=True, create_checkpoint=True)
            finally:
                world.store.close()
            print(json.dumps(res, indent=2))
            return 0 if res.get("ok") else 1
        print(json.dumps({"ok": False, "error": "either_db_or_url_required"}), file=sys.stderr)
        return 2

    if args.cmd == "rotate-token":
        if args.url:
            if not args.admin_token:
                print(json.dumps({"ok": False, "error": "admin_token_required_for_live_rotate"}), file=sys.stderr)
                return 2
            req = Request(
                args.url.rstrip("/") + "/api/v2/admin/tokens/rotate",
                data=json.dumps({"account_id": args.account}).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {args.admin_token.strip()}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            try:
                with urlopen(req, timeout=3.0) as resp:
                    res = json.loads(resp.read().decode("utf-8"))
            except HTTPError as err:
                body = err.read().decode("utf-8", errors="ignore")
                print(body or json.dumps({"ok": False, "http_status": err.code}), file=sys.stderr)
                return 1
        elif args.db:
            world = _open_world_or_exit(args.db, universe_id=args.universe_id, require_recovery_if_unclean=False)
            if world is None:
                return 2
            try:
                rot = world.auth.rotate_credential(args.account)
                world.runtime._record_event(
                    kind="credential_rotated", priority=0, entity_id=None, principal_id="cli", payload={"account_id": args.account}
                )
                world.persist(clean_shutdown=world.runtime.clean_shutdown, create_checkpoint=False)
                res = {"ok": True, **rot}
            finally:
                world.store.close()
        else:
            print(json.dumps({"ok": False, "error": "either_db_or_url_required"}), file=sys.stderr)
            return 2

        if res.get("ok") and args.tokens:
            tp = Path(args.tokens)
            if tp.exists():
                tdoc = json.loads(tp.read_text(encoding="utf-8"))
                for acc_info in (tdoc.get("accounts") or {}).values():
                    if isinstance(acc_info, dict) and acc_info.get("account_id") == args.account:
                        acc_info["token"] = res["token"]
                tp.write_text(json.dumps(tdoc, indent=2), encoding="utf-8")
                tp.chmod(0o600)
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "spawn-ship":
        if args.url:
            if not args.admin_token:
                print(json.dumps({"ok": False, "error": "admin_token_required_for_live_spawn"}), file=sys.stderr)
                return 2
            payload = {
                "hull_id": str(args.hull),
                "station_id": str(args.station),
                "drive_profile": str(args.drive),
                "owner_account_id": str(args.owner),
            }
            if args.ship_id:
                payload["ship_id"] = str(args.ship_id)
            if args.berth:
                payload["berth_id"] = str(args.berth)
            req = Request(
                args.url.rstrip("/") + "/api/v2/admin/ships",
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {args.admin_token.strip()}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            try:
                with urlopen(req, timeout=10.0) as resp:
                    res = json.loads(resp.read().decode("utf-8"))
            except HTTPError as err:
                body = err.read().decode("utf-8", errors="ignore")
                print(body or json.dumps({"ok": False, "http_status": err.code}), file=sys.stderr)
                return 1
            print(json.dumps(res, indent=2))
            return 0 if res.get("ok") else 1
        if args.db:
            world = _open_world_or_exit(args.db, universe_id=args.universe_id, require_recovery_if_unclean=False)
            if world is None:
                return 2
            try:
                if args.ensure_starter_fleet:
                    res = world.ensure_starter_fleet(player_ships=3, drive_profile=str(args.drive))
                else:
                    res = world.spawn_player_ship(
                        ship_id=args.ship_id or None,
                        hull_id=str(args.hull),
                        station_id=str(args.station),
                        berth_id=args.berth or None,
                        drive_profile=str(args.drive),
                        owner_account_id=str(args.owner),
                        persist_now=False,
                    )
                world.persist(clean_shutdown=True, create_checkpoint=True)
            finally:
                world.store.close()
            if res.get("ok") and args.tokens and res.get("issued_accounts"):
                tp = Path(args.tokens)
                if tp.exists():
                    tdoc = json.loads(tp.read_text(encoding="utf-8"))
                    tdoc.setdefault("accounts", {}).update(res["issued_accounts"])
                    if res.get("player_ships"):
                        tdoc["player_ships"] = res["player_ships"]
                    tp.write_text(json.dumps(tdoc, indent=2), encoding="utf-8")
                    tp.chmod(0o600)
            print(json.dumps(res, indent=2))
            return 0 if res.get("ok") else 1
        print(json.dumps({"ok": False, "error": "either_db_or_url_required"}), file=sys.stderr)
        return 2

    if args.cmd == "create":
        cat_ver = _resolve_cli_catalogue_version(args.catalogue)
        req_npcs = int(getattr(args, "npcs", -1))
        if req_npcs >= 0:
            npc_n = req_npcs
        else:
            npc_n = 105 if cat_ver == CATALOGUE_VERSION_SOL else (0 if cat_ver == CATALOGUE_VERSION_CERES else 16)
        drv_arg = str(getattr(args, "drive", "") or "").strip()
        use_drv = drv_arg if drv_arg else ("ceres_courier_ntr" if cat_ver == CATALOGUE_VERSION_CERES else "epstein_torch")
        req_ps = int(getattr(args, "player_ships", -1))
        ps_n = (1 if cat_ver == CATALOGUE_VERSION_CERES else 3) if req_ps < 0 else max(1, req_ps)
        world, tokens = create_ceres_universe(
            args.db,
            universe_id=args.universe_id,
            seed=args.seed,
            catalogue_version=cat_ver,
            npc_count=npc_n,
            starter_drive=use_drv,
            player_ships=ps_n,
        )
        world.close(clean_shutdown=True)
        if args.out_tokens:
            p = Path(args.out_tokens)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(tokens, indent=2), encoding="utf-8")
            p.chmod(0o600)
        print(json.dumps(tokens, indent=2))
        return 0

    if args.cmd == "serve":
        try:
            return asyncio.run(_serve_loop(args))
        except SingleWriterLockError as exc:
            print(f"SingleWriterLockError: {exc}", file=sys.stderr)
            return _WRITER_LOCKED_EXIT

    if args.cmd == "status":
        world = _open_world_or_exit(args.db, universe_id=args.universe_id, require_recovery_if_unclean=True, read_only=True)
        if world is None:
            return 2
        try:
            out = {
                "outage": world.recovery.inspect_outage(),
                "catalogue_version": world.catalogue.version,
                "catalogue_hash": world.catalogue.catalogue_hash,
                "lifecycle": world.runtime.lifecycle,
                "sim_time_ns": str(world.runtime.clock.sim_time_ns),
                "storage": world.store.storage_telemetry(),
                "ships": {sid: n.to_dict() for sid, n in world.scheduler.nodes.items()},
                "services": world.services.stocks,
                "trade": world.trade.reconcile_ledger(),
                "logistics": world.logistics.public_summary(),
            }
            print(json.dumps(out, indent=2))
        finally:
            world.store.close()
        return 0

    if args.cmd == "migrate":
        t_ver = CATALOGUE_VERSION_SOL if args.to == "sol" else CATALOGUE_VERSION_CERES
        res = migrate_universe_catalogue(
            args.db,
            universe_id=args.universe_id,
            target_version=t_ver,
            backup_path=args.backup or None,
        )
        print(json.dumps(res, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "recovery":
        world = _open_world_or_exit(args.db, universe_id=args.universe_id, require_recovery_if_unclean=True)
        if world is None:
            return 2
        try:
            prev = world.recovery.preview(
                mode=args.mode.upper(),
                duration_ns=int(args.duration_s * NS_PER_SECOND) if args.duration_s is not None else None,
            )
            if not prev.get("ok") or not args.commit:
                print(json.dumps(prev, indent=2))
                return 0 if prev.get("ok") else 1
            com = world.recovery.commit(prev["preview_hash"])
            if com.get("ok"):
                world.rebind_runtime(com["runtime"])
                world.persist(clean_shutdown=True, create_checkpoint=False)
            out = {k: v for k, v in com.items() if k != "runtime"}
            print(json.dumps(out, indent=2))
            return 0 if com.get("ok") else 1
        finally:
            world.store.close()

    if args.cmd == "backup":
        with UniverseStore(args.db, read_only=True) as store:
            b = store.backup_to(args.dest)
            if args.verify:
                b["verified"] = UniverseStore.verify_backup(args.dest, args.universe_id)
            print(json.dumps(b, indent=2))
        return 0

    if args.cmd == "backup-rotate":
        with UniverseStore(args.db, read_only=True) as store:
            rot = store.rotate_backups(args.backup_dir, universe_id=args.universe_id, keep=max(1, int(args.keep)))
            print(json.dumps(rot, indent=2))
        return 0 if rot.get("ok") else 1

    if args.cmd == "upgrade-check":
        src_db = Path(args.db)
        if not src_db.is_file():
            print(json.dumps({"ok": False, "error": "missing_db", "source_db": str(src_db)}, indent=2), file=sys.stderr)
            return 2
        with tempfile.TemporaryDirectory(prefix="ssv3_upgrade_chk_") as td:
            tmp_db = Path(td) / "copy.sqlite"
            with UniverseStore(src_db, read_only=True) as src_store:
                src_store.backup_to(tmp_db)
            import sqlite3 as _sqlite3
            from .universe.migrations import apply_migrations, configure_connection
            with _sqlite3.connect(str(tmp_db), isolation_level=None) as conn:
                configure_connection(conn)
                mig_res = apply_migrations(conn)
            ver = UniverseStore.verify_backup(tmp_db, args.universe_id)
            world = open_ceres_universe(tmp_db, universe_id=args.universe_id, require_recovery_if_unclean=False)
            try:
                rec_ok = bool(world.trade.reconcile_ledger().get("ok"))
                report = {
                    "ok": bool(ver.get("ok") and rec_ok),
                    "source_db": str(src_db),
                    "schema_version": mig_res.get("schema_version"),
                    "applied_migrations": mig_res.get("applied_now", []),
                    "catalogue_version": world.catalogue.version,
                    "catalogue_hash": world.catalogue.catalogue_hash,
                    "lifecycle": world.runtime.lifecycle,
                    "entity_count": len(world.runtime.registry),
                    "ledger_ok": rec_ok,
                    "state_hash": ver.get("state_hash"),
                }
            finally:
                world.store.close()
        print(json.dumps(report, indent=2))
        return 0 if report["ok"] else 1

    if args.cmd == "compact":
        world = _open_world_or_exit(args.db, universe_id=args.universe_id, require_recovery_if_unclean=False)
        if world is None:
            return 2
        try:
            pruned_mem = world.trade.compact_terminal_history(max_keep_terminal_npc=32)
            world.persist(clean_shutdown=True, create_checkpoint=True)
            rep = world.store.compact_database(
                universe_id=args.universe_id,
                keep_checkpoints=max(1, int(args.keep_checkpoints)),
                vacuum=True,
            )
            rep["pruned_trade"] = pruned_mem
            rep["reconcile_ok"] = bool(world.trade.reconcile_ledger().get("ok"))
            print(json.dumps(rep, indent=2))
        finally:
            world.store.close()
        return 0

    if args.cmd == "create-invite":
        roles_list = [r.strip().upper() for r in str(args.role or "").split(",") if r.strip()]
        if args.url:
            payload = {"target_role": str(args.target_role)}
            if args.ship:
                payload["ship_id"] = str(args.ship)
                payload["crew_roles"] = roles_list or ["HELM", "ENGINEERING", "OPS"]
            req = Request(
                f"{args.url.rstrip('/')}/api/v2/admin/invites",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Authorization": f"Bearer {args.admin_token}", "Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urlopen(req, timeout=8.0) as resp:
                    res = json.loads(resp.read().decode("utf-8"))
            except HTTPError as err:
                body = err.read().decode("utf-8", errors="replace")
                print(body or json.dumps({"ok": False, "http_status": err.code}), file=sys.stderr)
                return 1
            print(json.dumps(res, indent=2))
            return 0 if res.get("ok") else 1
        if args.db:
            world = _open_world_or_exit(args.db, universe_id=args.universe_id, require_recovery_if_unclean=False)
            if world is None:
                return 2
            try:
                eff_roles = roles_list or ["HELM", "ENGINEERING", "OPS"]
                if args.ship:
                    rec_g = world.runtime.registry.get(str(args.ship))
                    if rec_g is None or rec_g.kind != "SHIP":
                        print(json.dumps({"ok": False, "error": "unknown_ship", "ship_id": str(args.ship)}), file=sys.stderr)
                        return 1
                    bad_roles = [r for r in eff_roles if r not in VALID_CREW_ROLES]
                    if bad_roles:
                        print(json.dumps({"ok": False, "error": "invalid_crew_roles", "roles": bad_roles}), file=sys.stderr)
                        return 1
                res = world.auth.create_invitation("acc_admin", target_role=str(args.target_role))
                if res.get("ok") and args.ship:
                    gmap = world.runtime.config.setdefault("pu_invite_grants", {})
                    gmap[str(res["invite_id"])] = {"ship_id": str(args.ship), "crew_roles": eff_roles}
                    res["ship_id"] = str(args.ship)
                    res["crew_roles"] = eff_roles
                world.persist(clean_shutdown=True, create_checkpoint=False)
            finally:
                world.store.close()
            print(json.dumps(res, indent=2))
            return 0 if res.get("ok") else 1
        print(json.dumps({"ok": False, "error": "either_db_or_url_required"}), file=sys.stderr)
        return 2

    if args.cmd == "import":
        world = _open_world_or_exit(args.db, universe_id=args.universe_id, require_recovery_if_unclean=False)
        if world is None:
            return 2
        try:
            rep = import_legacy_checkpoint(
                world.store, world.runtime, args.source, owner_account_id=args.owner,
                dry_run=args.dry_run, scheduler=world.scheduler,
            )
            print(json.dumps(rep, indent=2))
            return 0 if rep.get("ok") else 1
        finally:
            world.store.close()

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
