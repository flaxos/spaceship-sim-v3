"""PU-07 Live Visual Proof Runner: RTX 3060 Godot Orbital View + Live Chrome /universe Capture."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.universe.ceres_world import create_ceres_universe
from flight_lab.universe.gateway_v2 import PersistentApiGateway


def _find_chrome() -> str | None:
    for cand in ("google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(cand)
        if found:
            return found
    return None


async def _capture_web_universe(out_dir: Path) -> dict:
    chrome = _find_chrome()
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "proof_ceres.db"
        world, tokens = create_ceres_universe(db)
        cap_tok = tokens["accounts"]["captain"]["token"]
        adm_tok = tokens["accounts"]["admin"]["token"]
        # Plan & approve BALANCED Ceres Low -> High transfer, then advance 35 min mid-transfer!
        plans = world.autonomy.request_transfer_plans(
            ship_id="hesper_01",
            principal_id="acc_captain",
            request={"dest_station_id": "ceres_high_depot", "dest_berth_id": "berth_alpha"},
        )
        bal = next(c for c in plans["candidates"] if c["profile_name"] == "BALANCED")
        world.autonomy.approve_plan(
            bal["plan_id"], "acc_captain", {"candidate_hash": bal["candidate_hash"], "allow_offline_execution": True}
        )
        world.runtime.start()
        world.runtime.set_shared_rate(4, 1, principal_id="acc_admin", reason="proof_rate")
        world.advance_by_seconds(2100.0)  # 35 min into Ceres Low -> High transfer!

        gw = PersistentApiGateway(
            world.runtime, world.store, world.auth, world.catalogue, port=0,
            recovery_mgr=world.recovery,
            planner_handler=world.autonomy.request_transfer_plans,
            autonomy_handler=world.autonomy,
            service_handler=world.services,
        )
        host, port = await gw.start()
        web_png = out_dir / "pu07_web_universe_1080p.png"
        web_401_png = out_dir / "pu07_web_universe_401_1080p.png"
        try:
            url = f"http://{host}:{port}/universe#token={cap_tok}&ship=hesper_01&admin_token={adm_tok}"
            url_401 = f"http://{host}:{port}/universe#token=invalid_demo_token_401&ship=hesper_01"
            if chrome:
                for shot_path, target_url in [(web_png, url), (web_401_png, url_401)]:
                    with tempfile.TemporaryDirectory(prefix="pu-shot-") as prof:
                        proc = await asyncio.create_subprocess_exec(
                            chrome,
                            "--headless=new",
                            "--disable-gpu",
                            "--no-sandbox",
                            f"--user-data-dir={prof}",
                            "--window-size=1920,1080",
                            "--virtual-time-budget=3000",
                            f"--screenshot={shot_path}",
                            target_url,
                            stdout=asyncio.subprocess.PIPE,
                            stderr=asyncio.subprocess.PIPE,
                        )
                        await asyncio.wait_for(proc.communicate(), timeout=25.0)
                        if proc.returncode != 0:
                            raise RuntimeError(f"chrome_screenshot_failed:rc={proc.returncode}")
            return {
                "chrome": chrome,
                "web_png": str(web_png) if web_png.exists() else None,
                "web_401_png": str(web_401_png) if web_401_png.exists() else None,
                "ship_fidelity": world.scheduler.nodes["hesper_01"].fidelity,
                "sim_time_s": round(world.runtime.clock.sim_time_ns / 1e9, 1),
                "plan_status": world.autonomy.active_plan_for_ship("hesper_01").status if world.autonomy.active_plan_for_ship("hesper_01") else "NONE",
            }
        finally:
            await gw.close()
            world.close(clean_shutdown=True)


def main() -> int:
    out_dir = ROOT / "build" / "pu07-ceres-proof"
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Live RTX 3060 Godot Vulkan capture (1920x1080 1.00x & 1280x760 1.45x)
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0.0")
    godot_cmd = [
        "godot", "--path", str(ROOT / "cockpit"),
        "--script", "res://tests/capture_pu07_gpu.gd",
        "--", f"--out={out_dir}",
    ]
    g_res = subprocess.run(godot_cmd, env=env, capture_output=True, text=True, timeout=60)
    if g_res.returncode != 0:
        print(g_res.stdout)
        print(g_res.stderr, file=sys.stderr)
        return g_res.returncode

    # 2. Live Chromium capture of /universe backed by real PersistentApiGateway
    web_info = asyncio.run(_capture_web_universe(out_dir))
    summary = {
        "godot_1080p": str(out_dir / "pu07_godot_orbital_1080p.png"),
        "godot_760p_145x": str(out_dir / "pu07_godot_orbital_760p_145x.png"),
        **web_info,
    }
    (out_dir / "proof_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
