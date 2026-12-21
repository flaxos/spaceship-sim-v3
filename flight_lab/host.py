"""Single-host local/LAN server runner printing exact join commands for crew and ShipOS."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys

from .balance import VALID_DIFFICULTIES
from .engine import Flight
from .nl_bridge import create_nl_translator
from .scenarios import is_valid_scenario
from .server import FlightServer
from .simulation import Simulation
from .wire import VERSION_V3


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", default="last_berth_01", help="stock or Creation Suite custom scenario ID")
    parser.add_argument("--hull", help="optional declarative hull manifest ID")
    parser.add_argument("--loadout", help="optional drydock loadout preset ID")
    parser.add_argument("--sector-save", help="checkpoint output file for docked/rest saves")
    parser.add_argument("--load-save", help="resume host from checkpoint JSON")
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--join-token", help="explicit secret token; auto-generated if binding beyond 127.0.0.1")
    parser.add_argument("--crew", action="store_true", help="enforce separate sessions per seat")
    parser.add_argument("--ceiling", type=float, default=1.0)
    parser.add_argument("--wire-v3", action="store_true", help="enable Horizon Wire v=3 static hello + keyframe/delta streaming")
    parser.add_argument("--comms-delay", action="store_true", help="enable distance-scaled comms light delay and planetoid occlusion")
    parser.add_argument("--nl-provider", choices=["http", "antigravity"], default="http", help="advisory ShipOS ask provider")
    parser.add_argument("--nl-backend", choices=["gemini", "local_openai", "litert"], default="gemini", help="Antigravity SDK backend")
    parser.add_argument("--nl-endpoint", help="optional loopback local-LLM endpoint URL for advisory ShipOS ask")
    parser.add_argument("--nl-model", default=None, help="model name for local-LLM or Antigravity advisory endpoint")
    parser.add_argument("--nl-litert-model", help="local .litertlm checkpoint path when using --nl-backend litert")
    parser.add_argument("--nl-vertex", action="store_true", help="use Gemini Enterprise Agent Platform (Vertex AI)")
    parser.add_argument("--nl-timeout", type=float, default=3.0, help="timeout (s) for advisory translator")
    parser.add_argument("--allow-remote-nl", action="store_true", help="explicitly permit non-loopback nl_bridge endpoint")
    parser.add_argument("--seed", type=int)
    parser.add_argument("--difficulty", choices=VALID_DIFFICULTIES, default="spacer")
    parser.add_argument("--trace")
    parser.add_argument("--stats")
    parser.add_argument("--ticks", type=int)
    parser.add_argument("--web-gateway", action="store_true", help="opt-in: spawn decoupled Ship API Gateway + Web Cockpit (ADR-047)")
    parser.add_argument("--web-bind", default="127.0.0.1", help="bind address for opt-in Ship API Gateway (default 127.0.0.1)")
    parser.add_argument("--web-port", type=int, default=8765, help="HTTP/WS port for opt-in Ship API Gateway")
    parser.add_argument("--web-admin-token", default=None, help="explicit admin bearer token for Ship API Gateway")
    args = parser.parse_args()
    if not args.load_save and not is_valid_scenario(args.scenario):
        parser.error(f"unknown stock or custom overlay scenario: {args.scenario}")

    token = args.join_token
    if args.bind != "127.0.0.1" and not token:
        token = secrets.token_urlsafe(12)

    if args.load_save:
        sim = Simulation.from_checkpoint(args.load_save, solo_mode=not args.crew, join_token=token)
        sim.sector_save_path = args.sector_save
    elif args.scenario == "flight_lab_01" and args.bind == "127.0.0.1" and not args.crew and not token and args.seed is None and not args.hull and not args.loadout and not args.wire_v3 and args.difficulty == "spacer":
        sim = Flight(ceiling=args.ceiling)
    else:
        sim = Simulation(
            scenario_id=args.scenario,
            ceiling=args.ceiling,
            seed=args.seed,
            solo_mode=not args.crew,
            join_token=token,
            hull_id=args.hull,
            loadout_id=args.loadout,
            sector_save_path=args.sector_save,
            comms_delay=args.comms_delay,
            difficulty=args.difficulty,
        )

    nl_translator = create_nl_translator(
        provider=args.nl_provider,
        endpoint=args.nl_endpoint,
        model=args.nl_model,
        timeout_s=args.nl_timeout,
        allow_remote=args.allow_remote_nl,
        backend=args.nl_backend,
        litert_model_path=args.nl_litert_model,
        vertex=args.nl_vertex,
    ) if (args.nl_endpoint or args.nl_provider == "antigravity") else None

    director_tok = (os.environ.get("SSV3_DIRECTOR_TOKEN") or secrets.token_urlsafe(24)) if args.web_gateway else None

    with ExitStack() as stack:
        trace_f = stack.enter_context(open(args.trace, "w", encoding="utf-8", buffering=1024 * 1024)) if args.trace else None
        stats_f = stack.enter_context(open(args.stats, "w", encoding="utf-8")) if args.stats else None
        server = stack.enter_context(
            FlightServer(sim, args.port, bind_host=args.bind, trace=trace_f, stats=stats_f,
                         wire_version=VERSION_V3 if args.wire_v3 else None,
                         async_nl_translator=nl_translator,
                         director_token=director_tok)
        )
        signal.signal(signal.SIGTERM, lambda *_: server.stop())
        signal.signal(signal.SIGINT, lambda *_: server.stop())
        host, port = server.address
        seats = list(getattr(sim.pilot, "enabled_seats", ("helm",)))
        fleet = list(getattr(sim, "ship_ids", (getattr(sim.systems, "hull_id", "lab_ship"),)))
        info = {
            "host": host, "port": port, "scenario": args.scenario, "crew": args.crew,
            "v": server.version, "seats": seats, "ships": fleet,
        }
        print(json.dumps(info), flush=True)
        token_flag = f" --token {token}" if token else ""
        ship_hint = f" [--ship <{'|'.join(fleet)}>]" if len(fleet) > 1 else ""
        ai_hint = (
            f"\n  AI Crewmate: python3 -m tools.agy_crew_agent --host {host} --port {port} --seat engineering{ship_hint}{token_flag}"
            if ("engineering" in seats or "ops" in seats or "command" in seats) else ""
        )
        cmd_hint = (
            f"\n  Command:     godot --path cockpit -- --host {host} --port {port} --station command{ship_hint}{token_flag}"
            if "command" in seats else ""
        )
        gw_proc = None
        web_hint = ""
        if args.web_gateway:
            gw_cmd = [
                sys.executable, "-m", "flight_lab.api_gateway",
                "--sim-host", "127.0.0.1" if host in ("0.0.0.0", "::") else host,
                "--sim-port", str(port),
                "--web-bind", args.web_bind,
                "--web-port", str(args.web_port),
            ]
            if token:
                gw_cmd.extend(["--sim-token", token])
            if args.web_admin_token:
                gw_cmd.extend(["--admin-token", args.web_admin_token])
            gw_env = dict(os.environ)
            if director_tok:
                gw_env["SSV3_DIRECTOR_TOKEN"] = director_tok
            gw_proc = subprocess.Popen(gw_cmd, cwd=Path(__file__).resolve().parents[1], env=gw_env)
            web_hint = f"\n  Web Cockpit: http://{args.web_bind}:{args.web_port}/  (see stderr for initial Pairing PIN)"
        print(
            f"Host ready [{args.scenario}] on {host}:{port} (v={server.version}, ships: {', '.join(fleet)})\n"
            f"  Helm:        godot --path cockpit -- --host {host} --port {port} --station helm{ship_hint}{token_flag}\n"
            f"  Engineering: godot --path cockpit -- --host {host} --port {port} --station engineering{ship_hint}{token_flag}\n"
            f"  Ops:         godot --path cockpit -- --host {host} --port {port} --station ops{ship_hint}{token_flag}{cmd_hint}\n"
            f"  ShipOS CLI:  python3 -m flight_lab.shipos_cli --host {host} --port {port}{ship_hint}{token_flag}{ai_hint}{web_hint}",
            file=sys.stderr, flush=True,
        )
        try:
            server.run(args.ticks)
        finally:
            if gw_proc is not None and gw_proc.poll() is None:
                gw_proc.terminate()
                try:
                    gw_proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    gw_proc.kill()


if __name__ == "__main__":
    main()
