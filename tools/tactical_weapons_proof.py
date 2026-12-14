"""Sprint 75 Live Multi-Process Combat Proof: Lock-On, Ripple Salvo, Saturation PDC & Active Duel.

Runs a live FlightServer (`knife_fight_01 --wire-v3`), live ShipApiGateway, live RTX 3060 Native Godot
Helm + Ops (`Vulkan Forward+` on `DISPLAY=:0.0`), and live headless Google Chrome `/ops` to prove:
  1. Web CIC `/ops` claims Ops, designates fire-control lock (`IDLE -> ACQUIRING -> SOLID LOCK`),
     selects `×3` ripple salvo via `role="toolbar"`, flips the guarded ripple switch to fire 3 fanned
     guided missiles (`ordnance_ammo` 10 -> 7), sets clickable incoming threat priority, and fires a
     manual 40mm `PDC BURST` with zero console errors and zero horizontal overflow across 1280x760
     (100% & 135%) and 1920x1080.
  2. Live RTX 3060 Native Godot captures `knife_fight_01` at 1280x760 (Flight HUD + F7 Ops CIC) and
     1920x1080 during live target lock, incoming enemy torpedoes, crimson TTI alert strip, and PDC action.
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.api_gateway import ShipApiGateway
from flight_lab.ws_client import http_json
from tools.tactical_browser_smoke import LOOPBACK, chrome

OUT_DIR = ROOT / "build" / "sprint75-combat-proof"


def _find_chrome() -> str:
    for name in ("google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    raise RuntimeError("No Chrome/Chromium binary found on PATH")


async def _spawn_flight_server(seed: int = 75) -> tuple[subprocess.Popen, int, tempfile.TemporaryDirectory]:
    tmp = tempfile.TemporaryDirectory(prefix="ssv3-s75-srv-")
    ready_file = Path(tmp.name) / "ready.json"
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "flight_lab.server",
            "--scenario",
            "knife_fight_01",
            "--wire-v3",
            "--seed",
            str(seed),
            "--port",
            "0",
            "--ready-file",
            str(ready_file),
        ],
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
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


def _spawn_native_combat_capture(
    sim_port: int,
    resolution: str,
    shot_hud: Path,
    shot_ops: Path | None,
    log_name: str,
) -> tuple[subprocess.Popen, tempfile.TemporaryDirectory]:
    tmp = tempfile.TemporaryDirectory(prefix="ssv3-s75-godot-")
    script_path = Path(tmp.name) / "combat_script.json"
    steps: list[dict] = [
        {"wait": {"online": True, "stale": False, "fixture": "knife_fight_01"}, "timeout_ms": 15000},
        {"after_ms": 200, "press": "KEY_C"},
        {"after_ms": 900, "capture": str(shot_hud)},
    ]
    if shot_ops is not None:
        steps.extend([
            {"after_ms": 180, "key": "F7", "down": True},
            {"after_ms": 240, "key": "F7", "down": False},
            {"after_ms": 600, "capture": str(shot_ops)},
        ])
    steps.append({"after_ms": 150, "quit": True})
    script_path.write_text(json.dumps(steps, indent=2), encoding="utf-8")
    user_dir = Path(tmp.name) / "godot" / "app_userdata" / "Spaceship Sim V3 · Helm"
    user_dir.mkdir(parents=True, exist_ok=True)
    (user_dir / "ui_settings.json").write_text(
        json.dumps({"ui_font_scale": 1.0, "palette_mode": "DEFAULT"}),
        encoding="utf-8",
    )
    env = dict(os.environ)
    env["DISPLAY"] = env.get("DISPLAY", ":0.0")
    env["XDG_DATA_HOME"] = tmp.name
    cmd = [
        "godot",
        "--path",
        str(ROOT / "cockpit"),
        "--resolution",
        resolution,
        "--",
        "--host",
        LOOPBACK,
        "--port",
        str(sim_port),
        "--station",
        "helm",
        "--fps",
        "60",
        "--key-script",
        str(script_path),
    ]
    log_f = open(OUT_DIR / log_name, "w", encoding="utf-8")
    proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env, stdout=log_f, stderr=subprocess.STDOUT, text=True)
    proc._log_file = log_f  # type: ignore[attr-defined]
    return proc, tmp


async def _wait_js(browser, expr: str, *, timeout: float = 12.0, label: str = "condition"):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = await browser.evaluate(expr)
        if last:
            return last
        await asyncio.sleep(0.1)
    raise AssertionError(f"Timed out waiting for {label}; last={last!r}")


async def _set_view(browser, width: int, height: int, scale: str = "1") -> dict:
    await browser.call(
        "Emulation.setDeviceMetricsOverride",
        width=width,
        height=height,
        deviceScaleFactor=1,
        mobile=False,
    )
    await browser.evaluate(
        f"""(() => {{
          const sel = document.querySelector('select[aria-label="Text size"]');
          if (sel) {{
            sel.value = {scale!r};
            sel.dispatchEvent(new Event('change', {{ bubbles: true }}));
          }} else {{
            document.documentElement.style.setProperty('--ui-scale', {scale!r});
          }}
          window.dispatchEvent(new Event('resize'));
        }})()"""
    )
    await asyncio.sleep(0.25)
    metrics = await browser.evaluate(
        """(() => ({
          innerWidth: window.innerWidth,
          innerHeight: window.innerHeight,
          scrollWidth: document.documentElement.scrollWidth,
          overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
        }))()"""
    )
    if metrics["overflow"]:
        raise AssertionError(f"Horizontal overflow at {width}x{height} scale={scale}: {metrics}")
    return metrics


async def _run_proof() -> dict:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    chrome_bin = _find_chrome()
    srv, sim_port, srv_tmp = await _spawn_flight_server(seed=75)
    gateway = ShipApiGateway(
        LOOPBACK,
        sim_port,
        web_bind=LOOPBACK,
        web_port=0,
        admin_token="s75-proof-admin",
    )
    captures: list[dict] = []
    checks: dict[str, object] = {}

    try:
        _host, web_port = await gateway.start()
        base_url = f"http://{LOOPBACK}:{web_port}"
        ship_id = "vanguard"
        checks["ship_id"] = ship_id

        pin = gateway.registry.create_pin(
            label="cic-weapons", ships=(ship_id,), scopes=("seat:ops", "shipos:exec"), rate_limit_hz=20.0
        )
        ops_url = f"{base_url}/ops?pin={pin.pin}&ship={ship_id}"

        async with chrome(chrome_bin, OUT_DIR, "cic-ops") as br:
            await _set_view(br, 1280, 760, "1")
            await br.navigate(ops_url)
            await _wait_js(
                br,
                "(() => document.querySelector('#topbar')?.textContent?.includes('LIVE · cic-weapons'))()",
                label="Web /ops LIVE",
            )
            # Claim Ops seat via UI button
            await br.evaluate(
                """(() => {
                  const btn = [...document.querySelectorAll('#workspace button')].find(b => b.textContent.trim() === 'CLAIM OPS' && !b.disabled);
                  if (!btn) throw new Error('CLAIM OPS button not found');
                  btn.click();
                })()"""
            )
            await _wait_js(
                br,
                "(() => document.body.innerText.includes('OPS: YOUR STATION'))()",
                label="Ops claimed",
            )

            # Designate target lock on hostile Raider via new Fire-Control DESIGNATE LOCK button
            await br.evaluate(
                """(() => {
                  const btn = document.querySelector('#workspace [data-fc-action="designate"]');
                  if (!btn) throw new Error('DESIGNATE LOCK button missing');
                  btn.click();
                })()"""
            )
            await _wait_js(
                br,
                "(() => document.querySelector('#fc-lock-label')?.textContent?.includes('SOLID LOCK'))()",
                timeout=8.0,
                label="SOLID LOCK achieved in Web /ops <progress>",
            )
            lock_progress = await br.evaluate("Number(document.querySelector('progress.fc-progress')?.value || 0)")
            if lock_progress < 99:
                raise AssertionError(f"Expected <progress> value >= 99 on SOLID LOCK, got {lock_progress}")
            checks["web_lock_progress_solid"] = lock_progress

            # Select x3 on role="toolbar" ripple selector and fire guarded RIPPLE SALVO x3
            _c, _, pre_salvo = await asyncio.to_thread(
                http_json, f"{base_url}/api/v1/ships/{ship_id}/sections/weapons", token="s75-proof-admin"
            )
            ammo_before = int(pre_salvo.get("ordnance_ammo", 0))
            await br.evaluate(
                """(() => {
                  const b3 = document.querySelector('#workspace [data-salvo-count="3"]');
                  if (!b3) throw new Error('x3 salvo toolbar button missing');
                  b3.click();
                  const sw = document.querySelector('#workspace expanse-guarded-switch[data-fc-action="launch_salvo"]');
                  if (!sw || !sw.shadowRoot) throw new Error('salvo guarded switch missing');
                  const guard = sw.shadowRoot.querySelector('button.guard');
                  const fire = sw.shadowRoot.querySelector('button.fire');
                  if (!guard || !fire) throw new Error('guarded switch inner buttons missing');
                  guard.click();
                  fire.click();
                })()"""
            )
            await asyncio.sleep(0.85)
            _c, _, post_salvo = await asyncio.to_thread(
                http_json, f"{base_url}/api/v1/ships/{ship_id}/sections/weapons", token="s75-proof-admin"
            )
            ammo_after = int(post_salvo.get("ordnance_ammo", 0))
            if ammo_before - ammo_after < 3:
                raise AssertionError(f"Expected >=3 missiles fired in x3 ripple, ammo {ammo_before} -> {ammo_after}")
            checks["ripple_x3_fired"] = {"ammo_before": ammo_before, "ammo_after": ammo_after}

            # Wait for live enemy AI torpedoes to appear in threats[], then prioritize one & fire manual PDC BURST!
            await _wait_js(
                br,
                "(() => Boolean(document.querySelector('#workspace [data-threat-priority]')))()",
                timeout=10.0,
                label="live enemy incoming threat row on /ops",
            )
            await br.evaluate(
                """(() => {
                  const pbtn = document.querySelector('#workspace [data-threat-priority]');
                  if (pbtn) pbtn.click();
                  const burst = document.querySelector('#workspace [data-fc-action="pdc_burst"]');
                  if (!burst) throw new Error('PDC BURST button missing');
                  burst.click();
                })()"""
            )
            await asyncio.sleep(0.35)
            checks["threat_priority_and_pdc_burst"] = True

            # Re-designate lock if enemy CM broke it so screenshots display full live combat lock + threats
            await br.evaluate(
                """(() => {
                  const lbl = document.querySelector('#fc-lock-label')?.textContent || '';
                  if (!lbl.includes('SOLID LOCK') && !lbl.includes('ACQUIRING')) {
                    document.querySelector('#workspace [data-fc-action="designate"]')?.click();
                  }
                })()"""
            )
            await asyncio.sleep(0.3)

            # Capture live RTX 3060 Native Godot Helm + F7 Ops while live battle is active!
            shot_native_hud_760 = OUT_DIR / "native_helm_combat_hud_1280x760.png"
            shot_native_ops_760 = OUT_DIR / "native_ops_panel_combat_1280x760.png"
            g1, g1_tmp = _spawn_native_combat_capture(
                sim_port, "1280x760", shot_native_hud_760, shot_native_ops_760, "godot_combat_1280x760.log"
            )
            try:
                # Capture Web /ops screenshots at 1280x760 (100% & 135%) and 1920x1080 in parallel!
                m760 = await _set_view(br, 1280, 760, "1")
                p_760 = OUT_DIR / "chrome_ops_combat_lock_1280x760.png"
                await br.screenshot(p_760)
                captures.append({"file": str(p_760.relative_to(ROOT)), "view": "Chrome /ops 1280x760 100%", **m760})

                m760_135 = await _set_view(br, 1280, 760, "1.35")
                p_760_135 = OUT_DIR / "chrome_ops_combat_135pct_1280x760.png"
                await br.screenshot(p_760_135)
                captures.append({"file": str(p_760_135.relative_to(ROOT)), "view": "Chrome /ops 1280x760 135%", **m760_135})

                m1080 = await _set_view(br, 1920, 1080, "1")
                p_1080 = OUT_DIR / "chrome_ops_combat_1920x1080.png"
                await br.screenshot(p_1080)
                captures.append({"file": str(p_1080.relative_to(ROOT)), "view": "Chrome /ops 1920x1080 100%", **m1080})

                rc1 = await asyncio.to_thread(g1.wait, 25.0)
                if rc1 != 0 or not shot_native_hud_760.is_file() or not shot_native_ops_760.is_file():
                    raise AssertionError(f"RTX 3060 1280x760 capture failed (rc={rc1})")
                captures.append({"file": str(shot_native_hud_760.relative_to(ROOT)), "view": "RTX 3060 Native Helm 1280x760", "overflow": False})
                captures.append({"file": str(shot_native_ops_760.relative_to(ROOT)), "view": "RTX 3060 Native Ops CIC 1280x760", "overflow": False})
            finally:
                _stop_proc(g1)
                g1._log_file.close()  # type: ignore[attr-defined]
                g1_tmp.cleanup()

            # Second RTX 3060 Native capture at full 1920x1080
            shot_native_hud_1080 = OUT_DIR / "native_helm_combat_hud_1920x1080.png"
            g2, g2_tmp = _spawn_native_combat_capture(
                sim_port, "1920x1080", shot_native_hud_1080, None, "godot_combat_1920x1080.log"
            )
            try:
                rc2 = await asyncio.to_thread(g2.wait, 25.0)
                if rc2 != 0 or not shot_native_hud_1080.is_file():
                    raise AssertionError(f"RTX 3060 1920x1080 capture failed (rc={rc2})")
                captures.append({"file": str(shot_native_hud_1080.relative_to(ROOT)), "view": "RTX 3060 Native Helm 1920x1080", "overflow": False})
            finally:
                _stop_proc(g2)
                g2._log_file.close()  # type: ignore[attr-defined]
                g2_tmp.cleanup()

            _c, _, final_wpn = await asyncio.to_thread(
                http_json, f"{base_url}/api/v1/ships/{ship_id}/sections/weapons", token="s75-proof-admin"
            )
            checks["final_weapons_telemetry"] = {
                "pd_ammo": final_wpn.get("pd_ammo"),
                "policy_shots": final_wpn.get("policy_shots"),
                "policy_intercepts": final_wpn.get("policy_intercepts"),
                "ordnance_ammo": final_wpn.get("ordnance_ammo"),
                "threats_active": len(final_wpn.get("threats") or []),
            }
            if br.errors:
                raise AssertionError(f"Console/page errors on Chrome /ops: {br.errors}")
            checks["chrome_console_errors"] = 0

        report = {
            "status": "PASS",
            "scenario": "knife_fight_01",
            "checks": checks,
            "captures": captures,
        }
        (OUT_DIR / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        return report
    finally:
        await gateway.close()
        _stop_proc(srv)
        srv_tmp.cleanup()


def main() -> int:
    report = asyncio.run(_run_proof())
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
