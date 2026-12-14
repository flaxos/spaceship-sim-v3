"""Sprint 78 Live RTX 3060 + Chrome Proof:
- Live RTX 3060 Vulkan Forward+ captures of MainMenu (campaign_m14 live briefing),
  HotasWizard (upgraded Dual-VKB + 9-row keybind suite), and Squadron LobbyPanel (clean ship/hull names)
  at 1280x760 and 1920x1080.
- Live multi-process FlightServer (campaign_m05) + ShipApiGateway + real Google Chrome captures of
  the shared Post-Sortie Mission Debrief Banner on /command (1280x760 100% & 135%) and /helm (1920x1080),
  verifying DISMISS behavior, topbar contactLabel ship selector, compact height, and zero console/overflow errors.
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

OUT_DIR = ROOT / "build" / "sprint78-debrief-lobby-proof"


def _find_chrome() -> str:
    for name in ("google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    raise RuntimeError("No Chrome/Chromium binary found on PATH")


def _run_godot_gpu(tag: str, resolution: str) -> dict:
    tmp = tempfile.TemporaryDirectory(prefix=f"ssv3-s78-gpu-{tag}-")
    try:
        env = dict(os.environ)
        env["DISPLAY"] = env.get("DISPLAY", ":0.0")
        env["__GL_THREADED_OPTIMIZATIONS"] = "0"
        env["XDG_DATA_HOME"] = tmp.name
        cmd = [
            "godot",
            "--path", str(ROOT / "cockpit"),
            "--resolution", resolution,
            "-s", "res://tests/capture_s78_menu_lobby_gpu.gd",
            "--",
            "--out-dir", str(OUT_DIR),
            "--tag", tag,
        ]
        res = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=60)
        if res.returncode != 0:
            raise RuntimeError(f"Godot GPU capture failed ({tag}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
        if f"S78_GPU_CAPTURE_OK: {tag}" not in res.stdout and f"S78_GPU_CAPTURE_OK:{tag}" not in res.stdout:
            raise RuntimeError(f"Missing S78_GPU_CAPTURE_OK marker ({tag}):\n{res.stdout}\n{res.stderr}")
        shots = [
            str(OUT_DIR / f"menu_campaign_m14_{tag}.png"),
            str(OUT_DIR / f"hotas_suite_{tag}.png"),
            str(OUT_DIR / f"squadron_lobby_{tag}.png"),
        ]
        for s in shots:
            if not Path(s).is_file() or Path(s).stat().st_size < 4000:
                raise RuntimeError(f"Missing or tiny GPU capture {s}")
        return {"tag": tag, "resolution": resolution, "shots": shots}
    finally:
        tmp.cleanup()


async def _spawn_server(scenario: str = "campaign_m05", seed: int = 105) -> tuple[subprocess.Popen, int, tempfile.TemporaryDirectory]:
    tmp = tempfile.TemporaryDirectory(prefix="ssv3-s78-srv-")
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


async def _run_chrome_proof() -> dict:
    chrome_bin = _find_chrome()
    srv_proc, sim_port, srv_tmp = await _spawn_server("campaign_m05", seed=105)
    gw = ShipApiGateway(LOOPBACK, sim_port, web_port=0, admin_token="s78-proof-admin")
    try:
        _h, web_port = await gw.start()
        base = f"http://{LOOPBACK}:{web_port}"

        # Wait for inspection hail, claim command, reply comply -> authoritative finished=True + debrief
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            if gw.ship_snapshots.get("rocinante", {}).get("active_hail"):
                break
            await asyncio.sleep(0.05)
        if not gw.ship_snapshots.get("rocinante", {}).get("active_hail"):
            raise RuntimeError("campaign_m05 active_hail did not trigger in time")

        await asyncio.to_thread(
            http_json, f"{base}/api/v1/ships/rocinante/seats/command/claim",
            method="POST", body={}, token="s78-proof-admin",
        )
        await asyncio.to_thread(
            http_json, f"{base}/api/v1/ships/rocinante/actions",
            method="POST", body={"type": "hail_reply", "hail_id": "m05_inspection_trap", "choice": "comply"},
            token="s78-proof-admin",
        )

        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            snap = gw.ship_snapshots.get("rocinante", {})
            if snap.get("finished") and isinstance(snap.get("debrief"), dict):
                break
            await asyncio.sleep(0.05)
        if not gw.ship_snapshots.get("rocinante", {}).get("finished"):
            raise RuntimeError("campaign_m05 did not reach finished=True")

        pin_rec = gw.registry.create_pin(
            label="Command Proof",
            ships=("rocinante",),
            scopes=("admin",),
            rate_limit_hz=20.0,
        )
        results = {"shots": [], "checks": {}}

        async with chrome(chrome_bin, OUT_DIR, "s78-debrief") as br:
            await br.navigate(f"{base}/command?pin={pin_rec.pin}&ship=rocinante")
            await _wait_js(
                br,
                """(() => {
                  const b = document.getElementById('mission-debrief-banner');
                  return b && !b.hidden && (b.textContent || '').includes('TOLL COMPLIED');
                })()""",
                label="mission-debrief-banner visible on /command",
            )

            # Check topbar ship selector displays UCS Meridian (never ROCINANTE)
            ship_opt = await br.evaluate(
                """(() => {
                  const sel = document.querySelector('select[aria-label="Active ship"]');
                  if (!sel || !sel.options.length) return null;
                  return { value: sel.options[0].value, label: sel.options[0].textContent };
                })()"""
            )
            if not ship_opt or "UCS Meridian" not in ship_opt["label"] or "ROCINANTE" in ship_opt["label"]:
                raise AssertionError(f"Expected clean ship selector label UCS Meridian, got {ship_opt}")
            results["checks"]["topbar_ship_selector"] = ship_opt

            # 1. /command @ 1280x760 100%
            await _set_view(br, 1280, 760, "1")
            debrief_info = await br.evaluate(
                """(() => {
                  const b = document.getElementById('mission-debrief-banner');
                  const r = b.getBoundingClientRect();
                  return {
                    text: (b.textContent || '').trim(),
                    height: Math.round(r.height),
                    viewportHeight: window.innerHeight,
                    pctOfViewport: Number(((r.height / window.innerHeight) * 100).toFixed(1)),
                  };
                })()"""
            )
            for tok in ("TOLL COMPLIED", "TIME", "FUEL", "DRIVE", "DISMISS"):
                if tok not in debrief_info["text"]:
                    raise AssertionError(f"Missing {tok!r} in debrief banner: {debrief_info}")
            if debrief_info["pctOfViewport"] >= 15.0:
                raise AssertionError(f"Debrief banner too tall ({debrief_info['pctOfViewport']}% >= 15%): {debrief_info}")
            results["checks"]["command_debrief_1280x760"] = debrief_info
            shot1 = OUT_DIR / "web_command_debrief_1280x760.png"
            await br.screenshot(shot1)
            results["shots"].append(str(shot1))

            # 2. /command @ 1280x760 135% text scale
            await _set_view(br, 1280, 760, "1.35")
            shot2 = OUT_DIR / "web_command_debrief_1280x760_135pct.png"
            await br.screenshot(shot2)
            results["shots"].append(str(shot2))

            # 3. /helm @ 1920x1080 100% (proves shared shell banner works across stations + DISMISS works)
            await br.navigate(f"{base}/helm?ship=rocinante")
            await _wait_js(
                br,
                """(() => {
                  const b = document.getElementById('mission-debrief-banner');
                  return b && !b.hidden && (b.textContent || '').includes('TOLL COMPLIED');
                })()""",
                label="mission-debrief-banner visible on /helm",
            )
            await _set_view(br, 1920, 1080, "1")
            shot3 = OUT_DIR / "web_helm_debrief_1920x1080.png"
            await br.screenshot(shot3)
            results["shots"].append(str(shot3))

            # Click DISMISS and verify it hides and stays hidden across live ticks
            await br.evaluate("document.getElementById('debrief-dismiss-btn').click()")
            await asyncio.sleep(0.5)
            still_hidden = await br.evaluate("document.getElementById('mission-debrief-banner').hidden === true")
            if not still_hidden:
                raise AssertionError("Debrief banner did not remain hidden after clicking DISMISS")
            results["checks"]["dismiss_persisted"] = True

            if br.errors:
                raise AssertionError(f"Chrome console/page errors encountered: {br.errors}")
            results["checks"]["console_errors"] = 0

        return results
    finally:
        await gw.close()
        _stop_proc(srv_proc)
        srv_tmp.cleanup()


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    gpu_1280 = _run_godot_gpu("1280x760", "1280x760")
    gpu_1080 = _run_godot_gpu("1920x1080", "1920x1080")
    web_res = asyncio.run(_run_chrome_proof())
    report = {
        "sprint": 78,
        "gpu_captures": [gpu_1280, gpu_1080],
        "chrome_proof": web_res,
    }
    report_path = OUT_DIR / "report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print("SPRINT_78_PROOF_PASS")


if __name__ == "__main__":
    main()
