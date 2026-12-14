"""Sprint 77 Live Multi-Process RTX 3060 + Chrome Proof:
Captain's Pad (/command + F12 CommandPanel), Custom MFD Studio (/studio Fire-Control Widget & Valkyrie Wall),
Station Hub (/), ShipOS Terminal (/term + F1 ShipOSPanel), and live knife_fight_01 combat telemetry.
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

OUT_DIR = ROOT / "build" / "sprint77-proof"


def _find_chrome() -> str:
    for name in ("google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    raise RuntimeError("No Chrome/Chromium binary found on PATH")


async def _spawn_server(scenario: str = "knife_fight_01", seed: int = 77) -> tuple[subprocess.Popen, int, tempfile.TemporaryDirectory]:
    tmp = tempfile.TemporaryDirectory(prefix="ssv3-s77-srv-")
    ready_file = Path(tmp.name) / "ready.json"
    proc = subprocess.Popen(
        [
            sys.executable, "-m", "flight_lab.server",
            "--scenario", scenario, "--wire-v3", "--seed", str(seed),
            "--port", "0", "--ready-file", str(ready_file),
        ],
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        if ready_file.is_file():
            return proc, int(json.loads(ready_file.read_text(encoding="utf-8"))["port"]), tmp
        if proc.poll() is not None:
            out, err = proc.communicate(timeout=2)
            raise RuntimeError(f"FlightServer exited early: {out}\n{err}")
        await asyncio.sleep(0.05)
    proc.terminate()
    raise TimeoutError("Timed out waiting for FlightServer")


def _stop_proc(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=4.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=2.0)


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


def _capture_native_command_and_shipos(sim_port: int) -> list[dict]:
    tmp = tempfile.TemporaryDirectory(prefix="ssv3-s77-godot-")
    try:
        shot_cmd = OUT_DIR / "native_command_combat_1920x1080.png"
        shot_sos = OUT_DIR / "native_shipos_combat_1920x1080.png"
        script_path = Path(tmp.name) / "s77_native.json"
        steps = [
            {"wait": {"online": True, "stale": False, "fixture": "knife_fight_01"}, "timeout_ms": 15000},
            {"after_ms": 500, "key": "F12", "down": True},
            {"after_ms": 180, "key": "F12", "down": False},
            {"after_ms": 900, "capture": str(shot_cmd)},
            {"after_ms": 180, "key": "F12", "down": True},
            {"after_ms": 180, "key": "F12", "down": False},
            {"after_ms": 200, "key": "F1", "down": True},
            {"after_ms": 180, "key": "F1", "down": False},
            {"after_ms": 700, "capture": str(shot_sos)},
            {"after_ms": 150, "quit": True},
        ]
        script_path.write_text(json.dumps(steps, indent=2), encoding="utf-8")
        env = dict(os.environ)
        env["DISPLAY"] = env.get("DISPLAY", ":0.0")
        env["__GL_THREADED_OPTIMIZATIONS"] = "0"
        env["XDG_DATA_HOME"] = tmp.name
        g_log = OUT_DIR / "godot_s77_native_1920x1080.log"
        cmd = [
            "godot", "--single-window", "--rendering-driver", "vulkan",
            "--resolution", "1920x1080", "--path", str(ROOT / "cockpit"),
            "--", "--host", LOOPBACK, "--port", str(sim_port),
            "--station", "helm", "--fps", "60", "--key-script", str(script_path),
        ]
        res = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=60)
        g_log.write_text(res.stdout + "\n--- STDERR ---\n" + res.stderr, encoding="utf-8")
        if res.returncode != 0 or not shot_cmd.is_file() or not shot_sos.is_file():
            raise RuntimeError(f"Native GPU capture failed (rc={res.returncode}):\n{res.stdout}\n{res.stderr}")
        return [
            {"file": str(shot_cmd.relative_to(ROOT)), "view": "Native F12 CommandPanel 1920x1080"},
            {"file": str(shot_sos.relative_to(ROOT)), "view": "Native F1 ShipOSPanel 1920x1080"},
        ]
    finally:
        tmp.cleanup()


async def run_proof() -> dict:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    srv, sim_port, srv_tmp = await _spawn_server("knife_fight_01", seed=77)
    gw = ShipApiGateway(
        LOOPBACK, sim_port,
        web_bind=LOOPBACK, web_port=0,
        admin_token="s77-proof-admin",
    )
    _host, web_port = await gw.start()
    base_url = f"http://{LOOPBACK}:{web_port}"
    captures: list[dict] = []
    checks: dict = {}

    try:
        await asyncio.sleep(0.4)
        ship_id = "vanguard"

        # Issue full-bridge crew PINs via create_pin
        chrome_bin = _find_chrome()
        pin_ops = gw.registry.create_pin(
            label="s77-studio-ops",
            ships=(ship_id,),
            scopes=("seat:ops", "seat:command", "seat:engineering", "seat:cut", "shipos:exec"),
            rate_limit_hz=20.0,
        ).pin
        pin_cmd = gw.registry.create_pin(
            label="s77-captain",
            ships=(ship_id,),
            scopes=("seat:command", "shipos:exec"),
            rate_limit_hz=20.0,
        ).pin

        async with chrome(chrome_bin, OUT_DIR, "studio-ops") as br:
            # 1. /studio — Load Valkyrie Knife-Fight Wall, lock via widget, fire ripple x2 + PDC burst!
            await _set_view(br, 1920, 1080, "1")
            await br.navigate(f"{base_url}/studio?pin={pin_ops}&ship={ship_id}")
            await _wait_js(br, "Boolean(document.querySelector('select[aria-label=\"Wallboard preset\"]'))", label="/studio toolbar")
            await br.evaluate(
                """(() => {
                  const sel = document.querySelector('select[aria-label="Wallboard preset"]');
                  sel.value = 'valkyrie_combat_wall';
                  const btn = [...document.querySelectorAll('button')].find((b) => b.textContent === 'LOAD PRESET');
                  btn.click();
                })()"""
            )
            await _wait_js(br, "Boolean(document.querySelector('progress.fc-progress'))", label="Studio fire_control widget")
            await _wait_js(br, "document.querySelector('#topbar')?.textContent?.includes('LIVE · s77-studio-ops')", label="/studio WS LIVE")

            # Claim ops seat directly via the Studio fire_control CLAIM OPS button!
            await _wait_js(
                br,
                "Boolean([...document.querySelectorAll('#workspace button')].find((b) => b.textContent === 'CLAIM OPS' && !b.hidden))",
                label="Studio CLAIM OPS button",
            )
            await br.evaluate(
                """(() => {
                  const btn = [...document.querySelectorAll('#workspace button')].find((b) => b.textContent === 'CLAIM OPS');
                  if (!btn) throw new Error('Studio CLAIM OPS button missing');
                  btn.click();
                })()"""
            )
            await _wait_js(
                br,
                "document.querySelector('#workspace')?.textContent?.includes('OPS: YOUR STATION')",
                label="Studio OPS: YOUR STATION",
            )
            await _wait_js(
                br,
                "Boolean(document.querySelector('select[aria-label=\"Fire-control target\"]')?.value)",
                label="Studio hostile target populated",
            )
            # Click LOCK TGT inside Studio fire_control widget & wait for SOLID LOCK
            await br.evaluate(
                """(() => {
                  const btn = [...document.querySelectorAll('#workspace button')].find((b) => b.textContent === 'LOCK TGT');
                  if (!btn) throw new Error('Studio LOCK TGT button missing');
                  btn.click();
                })()"""
            )
            await _wait_js(
                br,
                "(() => Number(document.querySelector('progress.fc-progress')?.value || 0) >= 99)()",
                timeout=10.0,
                label="Studio SOLID LOCK >= 99%",
            )
            checks["studio_solid_lock"] = True

            # Fire guarded RIPPLE x2 and PDC BURST from Studio fire_control widget
            _c, _, pre_w = await asyncio.to_thread(http_json, f"{base_url}/api/v1/ships/{ship_id}/sections/weapons", token="s77-proof-admin")
            await br.evaluate(
                """(() => {
                  const sw = [...document.querySelectorAll('#workspace expanse-guarded-switch')].find((e) => e.getAttribute('label') === 'RIPPLE ×2');
                  if (!sw || !sw.shadowRoot) throw new Error('Studio RIPPLE x2 switch missing');
                  sw.shadowRoot.querySelector('button.guard').click();
                  sw.shadowRoot.querySelector('button.fire').click();
                  const pdc = [...document.querySelectorAll('#workspace button')].find((b) => b.textContent === 'PDC BURST');
                  if (pdc) pdc.click();
                })()"""
            )
            await asyncio.sleep(0.85)
            _c, _, post_w = await asyncio.to_thread(http_json, f"{base_url}/api/v1/ships/{ship_id}/sections/weapons", token="s77-proof-admin")
            checks["studio_ripple_x2_ammo"] = {"before": pre_w.get("ordnance_ammo"), "after": post_w.get("ordnance_ammo")}
            if int(pre_w.get("ordnance_ammo", 0)) - int(post_w.get("ordnance_ammo", 0)) < 2:
                raise AssertionError(f"Expected >=2 missiles launched from Studio RIPPLE x2: {checks['studio_ripple_x2_ammo']}")

            # Lock wallboard to RUN mode and capture 1920x1080 + 1280x760!
            await br.evaluate(
                """(() => {
                  const b = [...document.querySelectorAll('button')].find((x) => x.textContent.includes('LOCK WALLBOARD'));
                  if (b) b.click();
                })()"""
            )
            m_st_1080 = await _set_view(br, 1920, 1080, "1")
            p_st_1080 = OUT_DIR / "chrome_studio_valkyrie_1920x1080.png"
            await br.screenshot(p_st_1080)
            captures.append({"file": str(p_st_1080.relative_to(ROOT)), "view": "Chrome /studio Valkyrie Wall 1920x1080", **m_st_1080})

            m_st_760 = await _set_view(br, 1280, 760, "1")
            p_st_760 = OUT_DIR / "chrome_studio_valkyrie_1280x760.png"
            await br.screenshot(p_st_760)
            captures.append({"file": str(p_st_760.relative_to(ROOT)), "view": "Chrome /studio Valkyrie Wall 1280x760", **m_st_760})

            # 2. Capture Native RTX 3060 F12 CommandPanel + F1 ShipOSPanel while combat lock & threats are live!
            native_caps = await asyncio.to_thread(_capture_native_command_and_shipos, sim_port)
            captures.extend(native_caps)

            # 3. / Hub + /term checks & captures (already authenticated via session token in same profile)
            await br.navigate(f"{base_url}/?ship={ship_id}")
            await _wait_js(br, "document.body.textContent.includes('COMBAT / LOCK') && document.body.textContent.includes('UCS Vanguard')", label="/ Hub clean ship label & combat card")
            m_hub = await _set_view(br, 1280, 760, "1")
            p_hub = OUT_DIR / "chrome_hub_1280x760.png"
            await br.screenshot(p_hub)
            captures.append({"file": str(p_hub.relative_to(ROOT)), "view": "Chrome / Hub 1280x760", **m_hub})

            await br.navigate(f"{base_url}/term?ship={ship_id}")
            await _wait_js(br, "Boolean([...document.querySelectorAll('button')].find((b) => b.textContent === 'pdcburst'))", label="/term combat quick-chips")
            await br.evaluate("([...document.querySelectorAll('button')].find((b) => b.textContent === 'status')).click()")
            await _wait_js(br, "document.querySelector('.term-log')?.textContent?.includes('PDC')", label="/term status output")
            m_term = await _set_view(br, 1280, 760, "1")
            p_term = OUT_DIR / "chrome_term_1280x760.png"
            await br.screenshot(p_term)
            captures.append({"file": str(p_term.relative_to(ROOT)), "view": "Chrome /term 1280x760", **m_term})

            if br.errors:
                raise AssertionError(f"Chrome console/page errors on /studio / /term: {br.errors}")

        # 4. Separate Chrome profile for /command Captain's Pad (verify CMD: YOUR STATION + live combat strip + 135% text)
        async with chrome(chrome_bin, OUT_DIR, "captain-cmd") as br_cmd:
            await _set_view(br_cmd, 1280, 760, "1")
            await br_cmd.navigate(f"{base_url}/command?pin={pin_cmd}&ship={ship_id}")
            await _wait_js(br_cmd, "document.querySelector('#topbar')?.textContent?.includes('LIVE · s77-captain')", label="/command WS LIVE")
            await _wait_js(br_cmd, "document.body.textContent.includes('FIRE-CONTROL LOCK')", label="/command combat strip")
            await br_cmd.evaluate("([...document.querySelectorAll('button')].find((b) => b.textContent === 'CLAIM CMD')).click()")
            await _wait_js(br_cmd, "document.body.textContent.includes('CMD: YOUR STATION')", label="/command CMD: YOUR STATION")
            checks["command_seat_claimed"] = True

            m_c760 = await _set_view(br_cmd, 1280, 760, "1")
            p_c760 = OUT_DIR / "chrome_command_combat_1280x760.png"
            await br_cmd.screenshot(p_c760)
            captures.append({"file": str(p_c760.relative_to(ROOT)), "view": "Chrome /command 1280x760 100%", **m_c760})

            m_c135 = await _set_view(br_cmd, 1280, 760, "1.35")
            p_c135 = OUT_DIR / "chrome_command_combat_135pct_1280x760.png"
            await br_cmd.screenshot(p_c135)
            captures.append({"file": str(p_c135.relative_to(ROOT)), "view": "Chrome /command 1280x760 135%", **m_c135})

            m_c1080 = await _set_view(br_cmd, 1920, 1080, "1")
            p_c1080 = OUT_DIR / "chrome_command_combat_1920x1080.png"
            await br_cmd.screenshot(p_c1080)
            captures.append({"file": str(p_c1080.relative_to(ROOT)), "view": "Chrome /command 1920x1080", **m_c1080})

            if br_cmd.errors:
                raise AssertionError(f"Chrome console/page errors on /command: {br_cmd.errors}")

        report = {"ok": True, "checks": checks, "captures": captures}
        (OUT_DIR / "proof_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"SPRINT 77 LIVE RTX + CHROME PROOF PASSED ({len(captures)} captures in {OUT_DIR.relative_to(ROOT)})")
        return report
    finally:
        await gw.close()
        _stop_proc(srv)
        srv_tmp.cleanup()


if __name__ == "__main__":
    asyncio.run(run_proof())
