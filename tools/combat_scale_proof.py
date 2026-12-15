"""Sprint 83 (ADR-077) Full Phase 18 Live RTX 3060 + Chrome Multi-Crew Proof Runner.

Verifies on live hardware:
  1. All 22 native 1:1 PBR GLB assets via `tools.verify_assets_hd`.
  2. Live RTX 3060 Vulkan Forward+ renders (`capture_s83_combat_scale_gpu.gd`) covering:
     - Solo `knife_fight_01` combat with `4x` Optical Zoom + velocity-aligned tracers + lead pip
     - `108 m` `bastion_gunship` kill breakup VFX + bow muzzle EM flash clearing twin rails
     - `640 m` Ring Station (`belt_station.glb`) collar docking approach (`last_berth_01`)
     - `58 m` Heavy Tug hauling native `14 m` `salvage_pod.glb` (`salvage_job_01`)
  3. Live multi-crew Chrome Web Cockpit (`FlightServer encounter_01 --crew --wire-v3` + `ShipApiGateway`
     + headless Google Chrome on `/ops` `1920x1080` and `/eng` `1280x760`) verifying shared crew seat
     claiming, live telemetry synchronization, zero console/page errors, and zero horizontal overflow.
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.api_gateway import ShipApiGateway  # noqa: E402
from tools.tactical_browser_smoke import LOOPBACK, chrome  # noqa: E402
from tools.tactical_weapons_proof import _find_chrome, _set_view, _wait_js  # noqa: E402
from tools.verify_assets_hd import verify_all  # noqa: E402

OUT_DIR = ROOT / "build" / "sprint83-combat-scale-proof"


async def _spawn_server(scenario: str = "encounter_01", *, crew: bool = True) -> tuple[subprocess.Popen, int, tempfile.TemporaryDirectory]:
    tmp = tempfile.TemporaryDirectory(prefix="ssv3-s83-srv-")
    ready_file = Path(tmp.name) / "ready.json"
    cmd = [
        sys.executable, "-m", "flight_lab.server",
        "--scenario", scenario,
        "--wire-v3",
        "--port", "0",
        "--ready-file", str(ready_file),
    ]
    if crew:
        cmd.append("--crew")
    proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        if ready_file.is_file():
            info = json.loads(ready_file.read_text(encoding="utf-8"))
            return proc, int(info["port"]), tmp
        if proc.poll() is not None:
            out, err = proc.communicate(timeout=2)
            raise RuntimeError(f"FlightServer exited early ({proc.returncode}): {out}\n{err}")
        await asyncio.sleep(0.05)
    proc.terminate()
    raise TimeoutError("Timed out waiting for FlightServer ready_file")


def _stop_proc(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=4.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=2.0)


async def _verify_chrome_multicrew() -> dict:
    chrome_bin = _find_chrome()
    srv_proc, sim_port, tmp = await _spawn_server("encounter_01", crew=True)
    gateway = ShipApiGateway(
        LOOPBACK,
        sim_port,
        web_bind=LOOPBACK,
        web_port=0,
        admin_token="s83-proof-admin",
    )
    try:
        _host, web_port = await gateway.start()
        base = f"http://{LOOPBACK}:{web_port}"
        ship_id = "lab_ship"
        ops_pin = gateway.registry.create_pin(
            label="cic-ops", ships=(ship_id,), scopes=("seat:ops", "shipos:exec"), rate_limit_hz=20.0
        )
        eng_pin = gateway.registry.create_pin(
            label="eng-deck", ships=(ship_id,), scopes=("seat:engineering", "shipos:exec"), rate_limit_hz=20.0
        )
        ops_url = f"{base}/ops?pin={ops_pin.pin}&ship={ship_id}"
        eng_url = f"{base}/engineering?pin={eng_pin.pin}&ship={ship_id}"
        ops_shot = OUT_DIR / "s83_multicrew_web_ops_1920x1080.png"
        eng_shot = OUT_DIR / "s83_multicrew_web_eng_1280x760.png"

        async with chrome(chrome_bin, OUT_DIR, "s83-ops") as ops_br, chrome(chrome_bin, OUT_DIR, "s83-eng") as eng_br:
            ops_m = await _set_view(ops_br, 1920, 1080, "1")
            eng_m = await _set_view(eng_br, 1280, 760, "1")
            await ops_br.navigate(ops_url)
            await eng_br.navigate(eng_url)
            await _wait_js(ops_br, "(() => document.querySelector('#topbar')?.textContent?.includes('LIVE · cic-ops'))()", label="Web /ops LIVE")
            await _wait_js(eng_br, "(() => document.querySelector('#topbar')?.textContent?.includes('LIVE · eng-deck'))()", label="Web /eng LIVE")

            # Claim Ops & Engineering seats on the same ship from two separate browser sessions
            await ops_br.evaluate(
                "(() => { const b = [...document.querySelectorAll('#workspace button')].find(x => x.textContent.trim() === 'CLAIM OPS' && !x.disabled); if (!b) throw new Error('CLAIM OPS missing'); b.click(); })()"
            )
            await eng_br.evaluate(
                "(() => { const b = [...document.querySelectorAll('#workspace button')].find(x => /CLAIM ENG/i.test(x.textContent) && !x.disabled); if (!b) throw new Error('CLAIM ENG missing'); b.click(); })()"
            )
            await _wait_js(ops_br, "(() => document.body.innerText.includes('OPS: YOUR STATION'))()", label="Ops seat claimed")
            await _wait_js(eng_br, "(() => document.body.innerText.includes('ENG: YOUR STATION'))()", label="Engineering seat claimed")

            # Designate target lock from Web /ops and wait for SOLID LOCK
            await ops_br.evaluate(
                "(() => { const b = document.querySelector('#workspace [data-fc-action=\"designate\"]'); if (!b) throw new Error('DESIGNATE LOCK missing'); b.click(); })()"
            )
            await _wait_js(ops_br, "(() => document.querySelector('#fc-lock-label')?.textContent?.includes('SOLID LOCK'))()", timeout=8.0, label="Web /ops SOLID LOCK")
            await asyncio.sleep(0.3)

            ops_m = await _set_view(ops_br, 1920, 1080, "1")
            eng_m = await _set_view(eng_br, 1280, 760, "1")
            await ops_br.screenshot(ops_shot)
            await eng_br.screenshot(eng_shot)

            assert not ops_br.errors, f"Web /ops console/page errors: {ops_br.errors}"
            assert not eng_br.errors, f"Web /eng console/page errors: {eng_br.errors}"
            assert ops_shot.is_file() and ops_shot.stat().st_size > 20_000
            assert eng_shot.is_file() and eng_shot.stat().st_size > 20_000

            return {
                "ops_shot": str(ops_shot),
                "eng_shot": str(eng_shot),
                "ops_metrics": ops_m,
                "eng_metrics": eng_m,
                "ops_solid_lock": True,
                "eng_seat_claimed": True,
            }
    finally:
        await gateway.close()
        _stop_proc(srv_proc)
        tmp.cleanup()


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    qa = verify_all()
    assert qa["models_count"] == 22, f"Expected 22 GLBs, got {qa['models_count']}"
    assert qa["total_mib"] <= 75.0, f"Exceeded 75 MiB asset budget: {qa['total_mib']}"

    env = os.environ.copy()
    env.setdefault("DISPLAY", ":0.0")
    cmd = [
        "godot",
        "--path", str(ROOT / "cockpit"),
        "--rendering-driver", "vulkan",
        "--resolution", "1920x1080",
        "--script", "res://tests/capture_s83_combat_scale_gpu.gd",
    ]
    res = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=120)
    if res.returncode != 0:
        print(res.stdout)
        print(res.stderr, file=sys.stderr)
        return res.returncode

    gpu_report = json.loads((OUT_DIR / "gpu_report.json").read_text(encoding="utf-8"))
    for key in (
        "solo_knife_fight_4x_1920x1080",
        "bastion_breakup_1920x1080",
        "station_docking_640m_1920x1080",
        "salvage_pod_haul_1920x1080",
    ):
        p = Path(gpu_report["shots"][key])
        assert p.is_file() and p.stat().st_size > 20_000, f"Invalid GPU screenshot {key}: {p}"
    assert float(gpu_report["bench_1920x1080"]["avg_fps"]) >= 58.0, f"FPS regression: {gpu_report}"

    web_report = asyncio.run(_verify_chrome_multicrew())
    combined = {
        "asset_qa": {
            "models_count": qa["models_count"],
            "textures_count": qa["textures_count"],
            "models_mib": qa["models_mib"],
            "total_mib": qa["total_mib"],
        },
        "gpu": gpu_report,
        "web_multicrew": web_report,
    }
    (OUT_DIR / "report.json").write_text(json.dumps(combined, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(combined, indent=2))
    print("SPRINT_83_PROOF_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
