"""Production headless dedicated server CLI entrypoint (Sprint 36 / ADR-040)."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import secrets
import subprocess
import sys


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python3 -m flight_lab.dedicated",
        description="Spaceship Sim V3 headless dedicated squadron server (Wire v=3).",
    )
    parser.add_argument("--bind", default="127.0.0.1", help="bind IP address (requires --join-token if not 127.0.0.1)")
    parser.add_argument("--port", type=int, default=0, help="listening TCP port (0 = ephemeral OS port)")
    parser.add_argument("--scenario", default="squadron_2v2_01", help="scenario manifest ID")
    parser.add_argument("--difficulty", choices=["rookie", "spacer", "belter_hardcore"], default="spacer")
    parser.add_argument("--crew", action="store_true", help="enforce strict 1-session-per-seat squadron rules")
    parser.add_argument("--no-wire-v3", action="store_true", help="disable Horizon Wire v=3 keyframe/delta streaming")
    parser.add_argument("--join-token", help="session auth token (auto-generated if --bind is non-loopback)")
    parser.add_argument("--ready-file", help="atomically write JSON readiness payload once bound")
    parser.add_argument("--trace", help="write replayable JSONL trace output")
    parser.add_argument("--stats", help="write tick/wire timing stats JSON on shutdown")
    parser.add_argument("--ticks", type=int, help="optional max tick count")
    parser.add_argument("--comms-delay", action="store_true", help="enable distance light-delay comms")
    parser.add_argument("--web-gateway", action="store_true", help="opt-in: spawn decoupled Ship API Gateway + Web Cockpit (ADR-047)")
    parser.add_argument("--web-bind", default="127.0.0.1", help="HTTP/WS bind address for Ship API Gateway")
    parser.add_argument("--web-port", type=int, default=8765, help="HTTP/WS port for Ship API Gateway")
    parser.add_argument("--web-admin-token", default=None, help="explicit admin bearer token for Ship API Gateway")
    parser.add_argument("--universe-db", default=None, help="opt-in Persistent Universe SQLite DB (delegates to flight_lab.universe_cli serve)")
    parser.add_argument("--universe-id", default="ceres_persistent_01", help="universe_id when --universe-db is set")
    parser.add_argument("--auto-recover", choices=["freeze", "advance"], default=None, help="optional outage auto-recovery for --universe-db")
    args = parser.parse_args(argv)

    if args.universe_db:
        from . import universe_cli
        pu_argv = [
            "serve",
            "--db", args.universe_db,
            "--universe-id", args.universe_id,
            "--bind", args.bind,
            "--port", str(args.port),
        ]
        if args.auto_recover:
            pu_argv.extend(["--auto-recover", args.auto_recover])
        raise SystemExit(universe_cli.main(pu_argv))

    token = args.join_token
    if args.bind != "127.0.0.1" and not token:
        token = secrets.token_urlsafe(12)

    forwarded = [
        "--bind", args.bind,
        "--port", str(args.port),
        "--scenario", args.scenario,
        "--difficulty", args.difficulty,
    ]
    if args.crew:
        forwarded.append("--crew")
    if not args.no_wire_v3:
        forwarded.append("--wire-v3")
    if token:
        forwarded.extend(["--join-token", token])
    if args.ready_file:
        forwarded.extend(["--ready-file", args.ready_file])
    if args.trace:
        forwarded.extend(["--trace", args.trace])
    if args.stats:
        forwarded.extend(["--stats", args.stats])
    if args.ticks is not None:
        forwarded.extend(["--ticks", str(args.ticks)])
    if args.comms_delay:
        forwarded.append("--comms-delay")

    from . import server as server_mod

    if args.web_gateway:
        import json as _json
        import tempfile as _tempfile
        import time as _time

        with _tempfile.TemporaryDirectory() as tmp:
            rf = Path(args.ready_file).resolve() if args.ready_file else (Path(tmp) / "dedicated_ready.json")
            sim_cmd = [sys.executable, "-m", "flight_lab.server", *forwarded]
            if not args.ready_file:
                sim_cmd.extend(["--ready-file", str(rf)])
            sub_env = dict(os.environ)
            sub_env.setdefault("SSV3_DIRECTOR_TOKEN", secrets.token_urlsafe(24))
            sim_proc = subprocess.Popen(sim_cmd, cwd=Path(__file__).resolve().parents[1], env=sub_env)
            gw_proc = None
            try:
                deadline = _time.monotonic() + 8.0
                while not rf.exists() and _time.monotonic() < deadline and sim_proc.poll() is None:
                    _time.sleep(0.05)
                if not rf.exists():
                    raise RuntimeError("dedicated server failed to write ready-file")
                rinfo = _json.loads(rf.read_text(encoding="utf-8"))
                gw_cmd = [
                    sys.executable, "-m", "flight_lab.api_gateway",
                    "--sim-host", "127.0.0.1" if rinfo["host"] in ("0.0.0.0", "::") else rinfo["host"],
                    "--sim-port", str(rinfo["port"]),
                    "--web-bind", args.web_bind,
                    "--web-port", str(args.web_port),
                ]
                if token:
                    gw_cmd.extend(["--sim-token", token])
                if args.web_admin_token:
                    gw_cmd.extend(["--admin-token", args.web_admin_token])
                gw_proc = subprocess.Popen(gw_cmd, cwd=Path(__file__).resolve().parents[1], env=sub_env)
                sim_proc.wait()
            finally:
                for p in (gw_proc, sim_proc):
                    if p is not None and p.poll() is None:
                        p.terminate()
                        try:
                            p.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            p.kill()
        return

    old_argv = sys.argv
    try:
        sys.argv = ["flight_lab.server", *forwarded]
        server_mod.main()
    finally:
        sys.argv = old_argv


if __name__ == "__main__":
    main()
