"""Production headless dedicated server CLI entrypoint (Sprint 36 / ADR-040)."""
from __future__ import annotations

import argparse
import secrets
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
    args = parser.parse_args(argv)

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

    old_argv = sys.argv
    try:
        sys.argv = ["flight_lab.server", *forwarded]
        server_mod.main()
    finally:
        sys.argv = old_argv


if __name__ == "__main__":
    main()
