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

    args = parser.parse_args(argv)
    cdir = resolve_content_dir(getattr(args, "content_dir", None))

    if args.cmd == "serve":
        return asyncio.run(_serve_forever(args.host, args.port, cdir))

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
