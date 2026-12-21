"""Start one private server and its cockpit. F5 resets both to a fresh epoch."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def launch(args):
    generation = 0
    while True:
        generation += 1
        command = [
            sys.executable, "-m", "flight_lab.server",
            "--port", "0", "--ceiling", str(args.ceiling),
            "--scenario", args.scenario, "--bind", args.bind,
        ]
        if args.hull:
            command.extend(["--hull", args.hull])
        if args.loadout:
            command.extend(["--loadout", args.loadout])
        if args.difficulty != "spacer":
            command.extend(["--difficulty", args.difficulty])
        if getattr(args, "attribute_pack", None):
            command.extend(["--attribute-pack", args.attribute_pack])
        if args.sector_save:
            save_path = Path(args.sector_save)
            save_path.parent.mkdir(parents=True, exist_ok=True)
            command.extend(["--sector-save", str(save_path)])
        if args.load_save:
            command.extend(["--load-save", args.load_save])
        if args.crew:
            command.append("--crew")
        if args.wire_v3:
            command.append("--wire-v3")
        if args.comms_delay:
            command.append("--comms-delay")
        if args.nl_provider != "http":
            command.extend(["--nl-provider", args.nl_provider])
        if args.nl_backend != "gemini":
            command.extend(["--nl-backend", args.nl_backend])
        if args.nl_endpoint:
            command.extend(["--nl-endpoint", args.nl_endpoint])
        if args.nl_model:
            command.extend(["--nl-model", args.nl_model])
        if args.nl_litert_model:
            command.extend(["--nl-litert-model", args.nl_litert_model])
        if args.nl_vertex:
            command.append("--nl-vertex")
        if args.allow_remote_nl:
            command.append("--allow-remote-nl")
        if args.join_token:
            command.extend(["--join-token", args.join_token])
        for flag, filename in (("--trace", args.server_trace), ("--stats", args.stats)):
            if filename:
                path = Path(filename).resolve()
                if generation > 1:
                    path = path.with_stem(f"{path.stem}.{generation}")
                command.extend([flag, str(path)])
        with subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE, text=True) as server:
            try:
                ready = server.stdout.readline()
                if not ready:
                    raise RuntimeError("flight server exited before announcing its loopback port")
                port = json.loads(ready)["port"]
                command = [args.godot, "--path", str(ROOT / "cockpit")]
                if args.headless:
                    command.append("--headless")
                else:
                    command.append("--single-window")
                if args.rendering_driver:
                    command.extend(["--rendering-driver", args.rendering_driver])
                client_env = dict(os.environ)
                if (
                    not args.headless
                    and sys.platform.startswith("linux")
                    and client_env.get("XDG_SESSION_TYPE", "x11") != "wayland"
                ):
                    client_env.setdefault("__GL_THREADED_OPTIMIZATIONS", "0")
                client_options = list(args.client)
                if generation > 1 and "--trace" in client_options:
                    index = client_options.index("--trace") + 1
                    path = Path(client_options[index])
                    client_options[index] = str(path.with_stem(f"{path.stem}.{generation}"))
                extra = []
                if args.station:
                    extra.extend(["--station", args.station])
                if args.ship:
                    extra.extend(["--ship", args.ship])
                if args.join_token:
                    extra.extend(["--token", args.join_token])
                if args.lobby:
                    extra.extend(["--lobby", "1"])
                command.extend(["--", "--port", str(port), *extra, *client_options])
                print(f"Flight lab [{args.scenario}] on {args.bind}:{port} (ceiling {args.ceiling:.0%})", flush=True)
                gw_proc = None
                gw_ready_path = None
                if args.web_gateway:
                    gw_ready_fd, gw_ready_str = tempfile.mkstemp(prefix="ssv3_gw_", suffix=".json")
                    os.close(gw_ready_fd)
                    gw_ready_path = Path(gw_ready_str)
                    gw_ready_path.unlink(missing_ok=True)
                    gw_cmd = [
                        sys.executable, "-m", "flight_lab.api_gateway",
                        "--sim-host", "127.0.0.1", "--sim-port", str(port),
                        "--web-bind", args.web_bind, "--web-port", str(args.web_port),
                        "--ready-file", str(gw_ready_path),
                    ]
                    if args.join_token:
                        gw_cmd.extend(["--sim-token", args.join_token])
                    if args.web_admin_token:
                        gw_cmd.extend(["--admin-token", args.web_admin_token])
                    gw_proc = subprocess.Popen(gw_cmd, cwd=ROOT)
                    deadline = time.monotonic() + 5.0
                    while not gw_ready_path.exists() and gw_proc.poll() is None and time.monotonic() < deadline:
                        time.sleep(0.05)
                    if gw_ready_path.exists():
                        try:
                            ginfo = json.loads(gw_ready_path.read_text(encoding="utf-8"))
                            if getattr(args, "salvage_job", False):
                                save_disp = args.sector_save or "build/saves/salvage_job_01.json"
                                print(
                                    f"\n=== SALVAGE JOB 01 READY [{args.scenario}] ===\n"
                                    f"  1. Native Helm / Tug:    Godot window launching (Enter to claim & arm, F7 Ops, T Grapple, F9 Save)\n"
                                    f"  2. Web Helm & Salvage:   http://{ginfo.get('web_host')}:{ginfo.get('web_port')}/helm?pin={ginfo.get('initial_pin')}\n"
                                    f"  3. Web CIC / Ops:        {ginfo.get('ops_url', ginfo.get('url'))}\n"
                                    f"  4. Web Engineering:      {ginfo.get('engineering_url', ginfo.get('url'))}\n"
                                    f"  Checkpoint Save Path:    {save_disp}  (reload with: python3 -m flight_lab.launch --salvage-job --load-save {save_disp})\n",
                                    flush=True,
                                )
                            elif getattr(args, "knife_fight", False):
                                print(
                                    f"\n=== VALKYRIE PASS COMBAT DUEL READY [{args.scenario}] ===\n"
                                    f"  1. Helm / Weapons (Native): Godot window launching (Enter to arm, F7 Ops, Space Railgun, F9 Save)\n"
                                    f"  2. Web CIC / Fire-Control:  {ginfo.get('ops_url', ginfo.get('url'))}\n"
                                    f"  3. Web Engineering:         {ginfo.get('engineering_url', ginfo.get('url'))}\n"
                                    f"  4. Web MFD Studio:          http://{ginfo.get('web_host')}:{ginfo.get('web_port')}/studio?pin={ginfo.get('initial_pin')}\n"
                                    f"  5. Hub / All Stations:      http://{ginfo.get('web_host')}:{ginfo.get('web_port')}/?pin={ginfo.get('initial_pin')}\n",
                                    flush=True,
                                )
                            elif getattr(args, "campaign", False):
                                save_disp = args.sector_save or f"build/saves/{args.scenario}.json"
                                print(
                                    f"\n=== IRON IN THE DUST CAMPAIGN READY [{args.scenario}] ===\n"
                                    f"  1. Native Bridge (Helm):    Godot window launching (Enter to arm, F2 Comms, F7 Ops, F12 Command, F9 Save)\n"
                                    f"  2. Web Captain's Pad:       http://{ginfo.get('web_host')}:{ginfo.get('web_port')}/command?pin={ginfo.get('initial_pin')}\n"
                                    f"  3. Web CIC / Fire-Control:  {ginfo.get('ops_url', ginfo.get('url'))}\n"
                                    f"  4. Web Engineering:         {ginfo.get('engineering_url', ginfo.get('url'))}\n"
                                    f"  5. Web MFD Studio:          http://{ginfo.get('web_host')}:{ginfo.get('web_port')}/studio?pin={ginfo.get('initial_pin')}\n"
                                    f"  Checkpoint Save Path:       {save_disp}\n",
                                    flush=True,
                                )
                            elif getattr(args, "sandbox", False):
                                save_disp = args.sector_save or "build/saves/sector_sandbox_v2.json"
                                print(
                                    f"\n=== LIVING BELT SANDBOX READY [{args.scenario}] ===\n"
                                    f"  1. Native Bridge (Helm):    Godot window launching (Enter to arm, F6 Eng, F7 Ops, F9 Save)\n"
                                    f"  2. Web Captain's Pad:       http://{ginfo.get('web_host')}:{ginfo.get('web_port')}/command?pin={ginfo.get('initial_pin')}\n"
                                    f"  3. Web CIC / Fire-Control:  {ginfo.get('ops_url', ginfo.get('url'))}\n"
                                    f"  4. Web Engineering:         {ginfo.get('engineering_url', ginfo.get('url'))}\n"
                                    f"  5. Web MFD Studio:          http://{ginfo.get('web_host')}:{ginfo.get('web_port')}/studio?pin={ginfo.get('initial_pin')}\n"
                                    f"  Checkpoint Save Path:       {save_disp}\n",
                                    flush=True,
                                )
                            else:
                                print(
                                    f"\n=== 3-SEAT CREW BRIDGE READY [{args.scenario}] ===\n"
                                    f"  1. Helm (Native):        Godot window launching (Enter to claim & arm)\n"
                                    f"  2. CIC / Ops (Browser):  {ginfo.get('ops_url', ginfo.get('url'))}\n"
                                    f"  3. Engineering (Browser):{ginfo.get('engineering_url', ginfo.get('url'))}\n"
                                    f"  Hub / All Stations:      http://{ginfo.get('web_host')}:{ginfo.get('web_port')}/?pin={ginfo.get('initial_pin')}\n",
                                    flush=True,
                                )
                        except Exception:
                            pass
                try:
                    with subprocess.Popen(command, env=client_env) as client:
                        try:
                            result = client.wait()
                        finally:
                            if client.poll() is None:
                                client.terminate()
                finally:
                    if gw_ready_path is not None:
                        gw_ready_path.unlink(missing_ok=True)
                    if gw_proc is not None and gw_proc.poll() is None:
                        gw_proc.terminate()
                        try:
                            gw_proc.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            gw_proc.kill()
            finally:
                if server.poll() is None:
                    server.terminate()
                try:
                    server.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    server.kill()
            if result != 42:
                return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--godot", default="godot")
    parser.add_argument("--scenario", "--fixture", dest="scenario", default="flight_lab_01")
    parser.add_argument("--hull")
    parser.add_argument("--loadout")
    parser.add_argument("--difficulty", choices=["rookie", "spacer", "belter_hardcore"], default="spacer")
    parser.add_argument("--attribute-pack", default=None)
    parser.add_argument("--sector-save")
    parser.add_argument("--load-save")
    parser.add_argument("--ceiling", type=float, default=1.0)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--join-token")
    parser.add_argument("--crew", action="store_true")
    parser.add_argument("--wire-v3", action="store_true")
    parser.add_argument("--comms-delay", action="store_true")
    parser.add_argument("--nl-provider", choices=["http", "antigravity"], default="http")
    parser.add_argument("--nl-backend", choices=["gemini", "local_openai", "litert"], default="gemini")
    parser.add_argument("--nl-endpoint")
    parser.add_argument("--nl-model", default=None)
    parser.add_argument("--nl-litert-model")
    parser.add_argument("--nl-vertex", action="store_true")
    parser.add_argument("--allow-remote-nl", action="store_true")
    parser.add_argument("--station", choices=["helm", "engineering", "ops", "command", "tactical"])
    parser.add_argument("--ship", help="initial ship_id to bind in multi-ship fleet scenarios")
    parser.add_argument("--lobby", action="store_true", help="open Squadron Lobby overlay on startup")
    parser.add_argument("--server-trace")
    parser.add_argument("--stats")
    parser.add_argument("--web-gateway", action="store_true", help="opt-in: spawn decoupled Ship API Gateway + Web Cockpit")
    parser.add_argument(
        "--crew-shakedown",
        action="store_true",
        help="One-command 3-seat crew launch: encounter_01 with --crew, --wire-v3, native Helm & Web CIC/Engineering consoles",
    )
    parser.add_argument(
        "--salvage-job",
        action="store_true",
        help="One-command salvage job launch: salvage_job_01 with --wire-v3, disk checkpointing (F9), native Helm & Web stations",
    )
    parser.add_argument(
        "--knife-fight",
        action="store_true",
        help="One-command tactical duel launch: knife_fight_01 (Valkyrie Pass missile duel & PDC knife-fight) with native Helm + Web CIC/Engineering",
    )
    parser.add_argument(
        "--campaign",
        action="store_true",
        help="One-command Iron in the Dust campaign launch (default M1; pair with --campaign-mission 1..14) with Wire v=3, checkpointing & Web Cockpit",
    )
    parser.add_argument(
        "--campaign-mission",
        type=int,
        choices=range(1, 15),
        default=None,
        metavar="1..14",
        help="Select Iron in the Dust campaign mission number (1..14); implies --campaign",
    )
    parser.add_argument(
        "--sandbox",
        action="store_true",
        help="One-command Living Belt Sandbox launch (sector_sandbox_v2) with Wire v=3, checkpointing & Web Cockpit",
    )
    parser.add_argument("--web-bind", default="127.0.0.1")
    parser.add_argument("--web-port", type=int, default=8765)
    parser.add_argument("--web-admin-token", default=None)
    parser.add_argument("--headless", action="store_true")
    parser.add_argument(
        "--rendering-driver",
        choices=["opengl3", "vulkan"],
        default=None,
        help="Optional Godot rendering driver override, e.g. vulkan on Linux/NVIDIA X11",
    )
    parser.add_argument("client", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.campaign_mission is not None:
        args.campaign = True
    if args.campaign:
        m_num = args.campaign_mission or 1
        if args.scenario == "flight_lab_01":
            args.scenario = f"campaign_m{m_num:02d}"
        args.wire_v3 = True
        args.web_gateway = True
        if not args.sector_save:
            args.sector_save = f"build/saves/{args.scenario}.json"
        if not args.station:
            args.station = "helm"
    if args.sandbox:
        if args.scenario == "flight_lab_01":
            args.scenario = "sector_sandbox_v2"
        args.wire_v3 = True
        args.web_gateway = True
        if not args.sector_save:
            args.sector_save = "build/saves/sector_sandbox_v2.json"
        if not args.station:
            args.station = "helm"
    if args.knife_fight:
        if args.scenario == "flight_lab_01":
            args.scenario = "knife_fight_01"
        args.wire_v3 = True
        args.web_gateway = True
        if not args.station:
            args.station = "helm"
    if args.salvage_job:
        if args.scenario == "flight_lab_01":
            args.scenario = "salvage_job_01"
        args.wire_v3 = True
        args.web_gateway = True
        if not args.sector_save:
            args.sector_save = "build/saves/salvage_job_01.json"
        if not args.station:
            args.station = "helm"
    if args.crew_shakedown:
        if args.scenario == "flight_lab_01":
            args.scenario = "encounter_01"
        args.crew = True
        args.wire_v3 = True
        args.web_gateway = True
        if not args.station:
            args.station = "helm"
    if args.client[:1] == ["--"]:
        args.client.pop(0)
    def interrupt(_signal, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    try:
        return launch(args)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
