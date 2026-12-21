"""CLI launcher & detached helper for Spaceship Sim V3 Creation Suite (`python3 -m flight_lab.creation_cli`)."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
import urllib.request

from .creation.registry import REPO_ROOT, get_content_registry, resolve_content_dir
from .creation.studio_server import CreatorStudioServer


def _probe_url(url: str, timeout: float = 1.0) -> dict | None:
    try:
        with urllib.request.urlopen(f"{url.rstrip('/')}/ready", timeout=timeout) as resp:
            if resp.status in (200, 503):
                return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None
    return None


async def _serve_forever(host: str, port: int, content_dir: Path) -> int:
    srv = CreatorStudioServer(bind_host=host, port=port, content_dir=content_dir)
    bound_h, bound_p = await srv.start()
    print(
        json.dumps({
            "ok": True,
            "service": "creation_suite",
            "url": f"http://{bound_h}:{bound_p}/creator",
            "content_dir": str(content_dir),
            "content_hash": srv.registry.content_hash,
        }),
        flush=True,
    )
    stop_ev = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_ev.set)
        except NotImplementedError:
            pass
    await stop_ev.wait()
    await srv.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Spaceship Sim V3 Creation Suite CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_srv = sub.add_parser("serve", help="Run Creation Suite Studio HTTP server")
    p_srv.add_argument("--host", default="127.0.0.1")
    p_srv.add_argument("--port", type=int, default=8780)
    p_srv.add_argument("--content-dir", default=None)

    p_qs = sub.add_parser("quickstart", help="Ensure detached local Creation Suite server is running & print URL")
    p_qs.add_argument("--host", default="127.0.0.1")
    p_qs.add_argument("--port", type=int, default=8780)
    p_qs.add_argument("--content-dir", default=None)

    p_stop = sub.add_parser("stop", help="Stop detached local Creation Suite server")
    p_stop.add_argument("--content-dir", default=None)

    p_ls = sub.add_parser("list", help="List stock + custom hulls, engines, weapons, PDCs & loadouts")
    p_ls.add_argument("--content-dir", default=None)

    p_val = sub.add_parser("validate", help="Validate all custom Creation Suite overlay items & report quarantine status")
    p_val.add_argument("--content-dir", default=None)

    p_duel = sub.add_parser("duel", help="Run deterministic N-seed Proving Grounds Monte Carlo combat duel")
    p_duel.add_argument("--alpha", default="corvette_escort", help="Alpha faction lead hull_id")
    p_duel.add_argument("--beta", default="corvette_escort", help="Beta faction lead hull_id")
    p_duel.add_argument("--alpha-wing", default="", help="Alpha wingman hull_id (for 2v2)")
    p_duel.add_argument("--beta-wing", default="", help="Beta wingman hull_id (for 2v2)")
    p_duel.add_argument("--alpha-loadout", default="standard")
    p_duel.add_argument("--beta-loadout", default="standard")
    p_duel.add_argument("--alpha-doctrine", default="AGGRESSIVE")
    p_duel.add_argument("--beta-doctrine", default="AGGRESSIVE")
    p_duel.add_argument("--mode", choices=("1v1", "2v2"), default="1v1")
    p_duel.add_argument("--range-m", type=float, default=3800.0)
    p_duel.add_argument("--seeds", type=int, default=8)
    p_duel.add_argument("--seed-start", type=int, default=101)
    p_duel.add_argument("--ticks", type=int, default=2400)
    p_duel.add_argument("--difficulty", default="spacer")
    p_duel.add_argument("--attribute-pack", default="")
    p_duel.add_argument("--save-replay", default="", help="Optional replay_id to save median match .jsonl")
    p_duel.add_argument("--content-dir", default=None)

    p_pack = sub.add_parser("pack", help="Package custom overlay items into a checksummed .ssv3pack mod bundle")
    p_pack.add_argument("--pack-id", required=True)
    p_pack.add_argument("--title", default="")
    p_pack.add_argument("--version", default="1.0.0")
    p_pack.add_argument("--author", default="Commander")
    p_pack.add_argument("--description", default="")
    p_pack.add_argument("--out", default="", help="Optional output .ssv3pack file path")
    p_pack.add_argument("--content-dir", default=None)

    p_inst = sub.add_parser("install", help="Inspect (SHA-256 + quarantine gate) and install a .ssv3pack archive")
    p_inst.add_argument("pack_path", help="Path to .ssv3pack archive")
    p_inst.add_argument("--content-dir", default=None)

    args = parser.parse_args(argv)
    cdir = resolve_content_dir(getattr(args, "content_dir", None))

    if args.cmd == "serve":
        return asyncio.run(_serve_forever(args.host, args.port, cdir))

    if args.cmd == "validate":
        from .creation.pack_manager import list_packs_status

        reg = get_content_registry(cdir)
        reg.reload(force=True)
        cat = reg.full_catalogue()
        pstat = list_packs_status(cdir)
        quarantined = list(cat["quarantined"])
        ok = len(quarantined) == 0
        print(json.dumps({
            "ok": ok,
            "content_dir": str(cdir),
            "content_hash": cat["content_hash"],
            "custom_counts": {
                "hulls": sum(1 for v in cat["hulls"].values() if not v.get("is_stock")),
                "engines": sum(1 for v in cat["engines"].values() if not v.get("is_stock")),
                "weapons": sum(1 for v in cat["weapons"].values() if not v.get("is_stock")),
                "pdcs": sum(1 for v in cat["pdcs"].values() if not v.get("is_stock")),
                "loadouts": sum(1 for v in cat["loadouts"].values() if not v.get("is_stock")),
                "scenarios": sum(1 for v in cat["scenarios"].values() if not v.get("is_stock")),
                "campaigns": sum(1 for v in cat["campaigns"].values() if not v.get("is_stock")),
                "attributes": sum(1 for v in cat["attributes"].values() if not v.get("is_stock")),
                "catalogues": sum(1 for v in cat["catalogues"].values() if not v.get("is_stock")),
                "kitbash": len(cat["kitbash"]),
                "themes": len(cat.get("themes") or {}),
                "hotas": len(cat.get("hotas") or {}),
                "installed_packs": len(pstat["installed_packs"]),
            },
            "quarantined": quarantined,
            "quarantined_packs": pstat["quarantined_packs"],
        }, indent=2))
        return 0 if ok else 1

    if args.cmd == "duel":
        from .creation.proving_grounds import run_proving_grounds

        res = run_proving_grounds({
            "mode": args.mode,
            "alpha_hull_id": args.alpha,
            "alpha_wing_hull_id": args.alpha_wing or args.alpha,
            "alpha_loadout_id": args.alpha_loadout,
            "alpha_doctrine": args.alpha_doctrine,
            "beta_hull_id": args.beta,
            "beta_wing_hull_id": args.beta_wing or args.beta,
            "beta_loadout_id": args.beta_loadout,
            "beta_doctrine": args.beta_doctrine,
            "range_m": args.range_m,
            "seeds": args.seeds,
            "seed_start": args.seed_start,
            "max_ticks": args.ticks,
            "difficulty": args.difficulty,
            "attribute_pack_id": args.attribute_pack,
            "save_replay": bool(args.save_replay),
            "replay_id": args.save_replay or "proving_cli_01",
        }, content_dir=cdir)
        print(json.dumps(res, indent=2))
        return 0

    if args.cmd == "pack":
        from .creation.pack_manager import build_ssv3pack

        raw_b, manifest = build_ssv3pack({
            "pack_id": args.pack_id,
            "title": args.title or args.pack_id.replace("_", " ").title(),
            "version": args.version,
            "author": args.author,
            "description": args.description,
        }, content_dir=cdir, write_to_overlay=True)
        out_path = Path(args.out).expanduser().resolve() if args.out else (cdir / "packs" / f"{manifest['pack_id']}.ssv3pack")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if out_path != (cdir / "packs" / f"{manifest['pack_id']}.ssv3pack"):
            out_path.write_bytes(raw_b)
        print(json.dumps({
            "ok": True,
            "pack_id": manifest["pack_id"],
            "version": manifest["version"],
            "out_path": str(out_path),
            "archive_bytes": len(raw_b),
            "archive_sha256": manifest["archive_sha256"],
            "file_count": manifest["file_count"],
        }, indent=2))
        return 0

    if args.cmd == "install":
        from .creation.pack_manager import PackQuarantineError, install_ssv3pack

        src_p = Path(args.pack_path).expanduser().resolve()
        if not src_p.is_file():
            print(json.dumps({"ok": False, "error": f"file_not_found:{src_p}"}))
            return 1
        try:
            res = install_ssv3pack(src_p.read_bytes(), content_dir=cdir, source_filename=src_p.name, record_quarantine=True)
            print(json.dumps(res, indent=2))
            return 0
        except PackQuarantineError as exc:
            print(json.dumps({"ok": False, "quarantined": True, "error": str(exc)}, indent=2))
            return 1

    if args.cmd == "list":
        reg = get_content_registry(cdir)
        cat = reg.full_catalogue()
        print(json.dumps({
            "ok": True,
            "content_dir": str(cdir),
            "content_hash": cat["content_hash"],
            "hulls": sorted(cat["hulls"].keys()),
            "engines": sorted(cat["engines"].keys()),
            "weapons": sorted(cat["weapons"].keys()),
            "pdcs": sorted(cat["pdcs"].keys()),
            "loadouts": sorted(cat["loadouts"].keys()),
            "custom_scenarios": [sid for sid, meta in sorted(cat["scenarios"].items()) if not meta.get("is_stock", True)],
            "campaigns": sorted(cat["campaigns"].keys()),
        }, indent=2))
        return 0

    pid_file = cdir / "creator_studio.pid"
    if args.cmd == "stop":
        stopped = False
        if pid_file.exists():
            try:
                pid = int(pid_file.read_text(encoding="utf-8").strip())
                os.kill(pid, signal.SIGTERM)
                stopped = True
            except Exception:
                pass
            pid_file.unlink(missing_ok=True)
        print(json.dumps({"ok": True, "stopped": stopped}))
        return 0

    if args.cmd == "quickstart":
        base_url = f"http://{args.host}:{args.port}"
        existing = _probe_url(base_url)
        if existing is not None:
            print(json.dumps({"ok": True, "already_running": True, "creator_url": f"{base_url}/creator"}))
            return 0
        cdir.mkdir(parents=True, exist_ok=True)
        log_path = cdir / "creator_studio.log"
        env = dict(os.environ)
        env["SSV3_CONTENT_DIR"] = str(cdir)
        with open(log_path, "a", encoding="utf-8") as lf:
            proc = subprocess.Popen(
                [sys.executable, "-m", "flight_lab.creation_cli", "serve", "--host", args.host, "--port", str(args.port), "--content-dir", str(cdir)],
                cwd=str(REPO_ROOT),
                env=env,
                stdout=lf,
                stderr=lf,
                start_new_session=True,
            )
        pid_file.write_text(str(proc.pid), encoding="utf-8")
        for _ in range(30):
            if _probe_url(base_url, timeout=0.4) is not None:
                print(json.dumps({"ok": True, "already_running": False, "pid": proc.pid, "creator_url": f"{base_url}/creator"}))
                return 0
            time.sleep(0.1)
        print(json.dumps({"ok": False, "error": "creator_server_boot_timeout", "log": str(log_path)}))
        return 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
