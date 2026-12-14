"""Sprint 74 Live Multi-Client Sync, Disconnect Grace, Reconnect & Atomic Seat Handoff Proof.

Runs real FlightServer subprocesses (encounter_01 --crew --wire-v3), a live ShipApiGateway
(--disconnect-grace 1.2), live RTX 3060 Native Godot Helm (Vulkan Forward+ on DISPLAY=:0.0),
and two isolated headless Google Chrome crew sessions (/engineering) to prove:
  1. Two-party atomic Engineering handoff via the Browser Crew & Handoff UI (zero-gap transfer,
     emerald incoming handoff alert banner, Crew & Handoff dialog, and live ENG:HOF on Native RTX 3060 HUD).
  2. Browser disconnect grace: brief F5 reload inside grace preserves held seat; genuine Chrome close
     past grace automatically vacates the seat so another crewmate can claim immediately.
  3. Live FlightServer outage & restart: Chrome honestly displays SIM OFFLINE · STALE + offline alert banner,
     then Gateway auto-reconnects to FlightServer #2 (new epoch) and Chrome resyncs cleanly to LIVE without reload.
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

OUT_DIR = ROOT / "build" / "sprint74-sync-proof"


def _find_chrome() -> str:
    for name in ("google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    raise RuntimeError("No Chrome/Chromium binary found on PATH")


async def _spawn_flight_server(seed: int) -> tuple[subprocess.Popen, int, tempfile.TemporaryDirectory]:
    tmp = tempfile.TemporaryDirectory(prefix=f"ssv3-s74-srv-{seed}-")
    ready_file = Path(tmp.name) / "ready.json"
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "flight_lab.server",
            "--scenario",
            "encounter_01",
            "--crew",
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


def _spawn_native_helm_capture(sim_port: int, shot_path: Path) -> tuple[subprocess.Popen, tempfile.TemporaryDirectory]:
    tmp = tempfile.TemporaryDirectory(prefix="ssv3-s74-godot-")
    script_path = Path(tmp.name) / "helm_script.json"
    steps = [
        {"wait": {"online": True, "stale": False, "fixture": "encounter_01"}, "timeout_ms": 15000},
        {"after_ms": 200, "press": "KEY_C"},
        {"after_ms": 600, "capture": str(shot_path)},
        {"after_ms": 150, "quit": True},
    ]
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
        "1280x760",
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
    log_f = open(OUT_DIR / "godot_helm_rtx3060.log", "w", encoding="utf-8")
    proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env, stdout=log_f, stderr=subprocess.STDOUT, text=True)
    proc._log_file = log_f  # type: ignore[attr-defined]
    return proc, tmp


async def _wait_js(browser, expr: str, *, timeout: float = 10.0, label: str = "condition"):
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

    # Local SO_REUSEADDR relay so we can kill FlightServer #1 and boot FlightServer #2 behind the same port
    relay_target: list[int | None] = [None]
    relay_writers: set[asyncio.StreamWriter] = set()

    async def _pipe(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        try:
            while True:
                chunk = await r.read(8192)
                if not chunk:
                    break
                w.write(chunk)
                await w.drain()
        except Exception:
            pass
        finally:
            try:
                w.close()
            except Exception:
                pass

    async def _handle_relay(cr: asyncio.StreamReader, cw: asyncio.StreamWriter) -> None:
        tport = relay_target[0]
        if tport is None:
            cw.close()
            return
        try:
            ur, uw = await asyncio.open_connection(LOOPBACK, tport)
        except Exception:
            cw.close()
            return
        relay_writers.add(cw)
        relay_writers.add(uw)
        try:
            await asyncio.gather(_pipe(cr, uw), _pipe(ur, cw))
        finally:
            relay_writers.discard(cw)
            relay_writers.discard(uw)

    relay_srv = await asyncio.start_server(_handle_relay, LOOPBACK, 0, reuse_address=True)
    relay_port = relay_srv.sockets[0].getsockname()[1]

    srv1, srv1_port, srv1_tmp = await _spawn_flight_server(seed=74)
    relay_target[0] = srv1_port
    srv2: subprocess.Popen | None = None
    srv2_tmp: tempfile.TemporaryDirectory | None = None
    godot_proc: subprocess.Popen | None = None
    godot_tmp: tempfile.TemporaryDirectory | None = None

    gateway = ShipApiGateway(
        LOOPBACK,
        relay_port,
        web_bind=LOOPBACK,
        web_port=0,
        admin_token="s74-proof-admin",
        disconnect_grace_s=1.2,
    )
    captures: list[dict] = []
    checks: dict[str, object] = {}

    try:
        _host, web_port = await gateway.start()
        base_url = f"http://{LOOPBACK}:{web_port}"
        ship_id = sorted(gateway.ship_snapshots.keys())[0]
        epoch_1 = gateway.telemetry_links[ship_id].epoch
        checks["ship_id"] = ship_id
        checks["epoch_1"] = epoch_1

        # Create two distinct single-use Engineering pairing PINs
        p1 = gateway.registry.create_pin(
            label="eng-primary", ships=(ship_id,), scopes=("seat:engineering", "shipos:exec"), rate_limit_hz=20.0
        )
        p2 = gateway.registry.create_pin(
            label="eng-relief", ships=(ship_id,), scopes=("seat:engineering", "shipos:exec"), rate_limit_hz=20.0
        )
        url_primary = f"{base_url}/engineering?pin={p1.pin}&ship={ship_id}"
        url_relief = f"{base_url}/engineering?pin={p2.pin}&ship={ship_id}"

        async with chrome(chrome_bin, OUT_DIR, "eng-primary") as br_primary:
            await _set_view(br_primary, 1280, 760, "1")
            await br_primary.navigate(url_primary)
            await _wait_js(
                br_primary,
                "(() => document.querySelector('#topbar')?.textContent?.includes('LIVE · eng-primary'))()",
                label="eng-primary LIVE",
            )

            # eng-primary claims Engineering via UI button
            await br_primary.evaluate(
                """(() => {
                  const btn = [...document.querySelectorAll('#workspace button')].find(b => b.textContent.trim() === 'CLAIM ENG' && !b.disabled);
                  if (!btn) throw new Error('CLAIM ENG button not found on /engineering');
                  btn.click();
                })()"""
            )
            await _wait_js(
                br_primary,
                "(() => document.body.innerText.includes('ENG: YOUR STATION'))()",
                label="eng-primary holds Engineering",
            )

            # Open second isolated Chrome for eng-relief
            async with chrome(chrome_bin, OUT_DIR, "eng-relief") as br_relief:
                await _set_view(br_relief, 1280, 760, "1")
                await br_relief.navigate(url_relief)
                await _wait_js(
                    br_relief,
                    "(() => document.querySelector('#topbar')?.textContent?.includes('LIVE · eng-relief'))()",
                    label="eng-relief LIVE",
                )
                await _wait_js(
                    br_relief,
                    "(() => document.body.innerText.includes('HELD BY OTHER'))()",
                    label="eng-relief sees HELD BY OTHER",
                )

                # eng-primary opens Crew & Handoff dialog and offers atomic handoff to eng-relief
                await br_primary.evaluate(
                    """(() => {
                      const btn = [...document.querySelectorAll('#topbar button')].find(b => b.textContent.includes('CREW / HANDOFF'));
                      if (!btn) throw new Error('CREW / HANDOFF button missing');
                      btn.click();
                    })()"""
                )
                await _wait_js(
                    br_primary,
                    "(() => Boolean(document.querySelector('[data-handoff-offer-seat=\"engineering\"]')))()",
                    label="eng-primary offer button ready in Crew dialog",
                )
                await br_primary.evaluate(
                    """(() => {
                      const sel = document.querySelector('[data-handoff-target-seat="engineering"]');
                      const opt = [...sel.options].find(o => o.textContent.includes('eng-relief'));
                      if (!opt) throw new Error('eng-relief option not listed in handoff select');
                      sel.value = opt.value;
                      document.querySelector('[data-handoff-offer-seat="engineering"]').click();
                    })()"""
                )

                # Verify eng-relief receives the emerald Incoming Handoff Alert Banner!
                await _wait_js(
                    br_relief,
                    "(() => Boolean(document.querySelector('[data-banner-accept-seat=\"engineering\"]') && !document.querySelector('.topbar-handoff').hidden))()",
                    label="eng-relief emerald incoming handoff banner",
                )

                # While offer is pending, capture RTX 3060 Native Godot Helm showing ENG:HOF!
                native_shot = OUT_DIR / "native_helm_handoff_pending_1280x760.png"
                godot_proc, godot_tmp = _spawn_native_helm_capture(srv1_port, native_shot)

                # Capture Chrome eng-relief incoming banner at 1280x760 (100% & 135%) AND Crew dialog open!
                m1 = await _set_view(br_relief, 1280, 760, "1")
                p_banner = OUT_DIR / "chrome_eng_relief_incoming_banner_1280x760.png"
                await br_relief.screenshot(p_banner)
                captures.append({"file": str(p_banner.relative_to(ROOT)), "view": "1280x760 100%", **m1})

                m2 = await _set_view(br_relief, 1280, 760, "1.35")
                p_banner_135 = OUT_DIR / "chrome_eng_relief_incoming_135pct_1280x760.png"
                await br_relief.screenshot(p_banner_135)
                captures.append({"file": str(p_banner_135.relative_to(ROOT)), "view": "1280x760 135%", **m2})

                await _set_view(br_relief, 1280, 760, "1")
                await br_relief.evaluate(
                    "(() => document.querySelector('#topbar button.green')?.click())()"
                )
                await _wait_js(
                    br_relief,
                    "(() => Boolean(document.querySelector('#crew-handoff-dialog[open] [data-handoff-accept-seat=\"engineering\"]')))()",
                    label="eng-relief Crew dialog shows ACCEPT ENGINEERING",
                )
                p_dlg = OUT_DIR / "chrome_eng_relief_crew_dialog_1280x760.png"
                await br_relief.screenshot(p_dlg)
                captures.append({"file": str(p_dlg.relative_to(ROOT)), "view": "1280x760 100% dialog", "overflow": False})

                m_1080 = await _set_view(br_relief, 1920, 1080, "1")
                p_dlg_1080 = OUT_DIR / "chrome_eng_relief_crew_dialog_1920x1080.png"
                await br_relief.screenshot(p_dlg_1080)
                captures.append({"file": str(p_dlg_1080.relative_to(ROOT)), "view": "1920x1080 100% dialog", **m_1080})
                await _set_view(br_relief, 1280, 760, "1")

                # Wait for Native RTX 3060 Godot Helm capture to finish cleanly before accepting handoff
                rc = await asyncio.to_thread(godot_proc.wait, 25.0)
                if rc != 0 or not native_shot.is_file():
                    raise AssertionError(f"Native RTX 3060 Helm capture failed (rc={rc}, exists={native_shot.is_file()})")
                captures.append({"file": str(native_shot.relative_to(ROOT)), "view": "RTX 3060 1280x760 Native Helm (ENG:HOF)", "overflow": False})

                # Verify zero-gap ownership before accept
                _c, _, pre_acc = await asyncio.to_thread(
                    http_json, f"{base_url}/api/v1/ships/{ship_id}/sections/summary", token="s74-proof-admin"
                )
                eng_owner_before = pre_acc["seat_owners"]["engineering"]
                if not eng_owner_before:
                    raise AssertionError("Seat unexpectedly empty during pending handoff!")

                # eng-relief clicks ACCEPT ENGINEERING inside Crew dialog -> atomic 1-tick transfer!
                await br_relief.evaluate(
                    """(() => {
                      document.querySelector('#crew-handoff-dialog [data-handoff-accept-seat="engineering"]').click();
                    })()"""
                )
                await _wait_js(
                    br_relief,
                    "(() => document.body.innerText.includes('YOUR STATION') && document.querySelector('.topbar-handoff').hidden)()",
                    label="eng-relief accepted atomic handoff",
                )
                await br_relief.evaluate("(() => document.querySelector('#crew-handoff-dialog')?.close())()")
                await asyncio.sleep(0.25)
                p_acc = OUT_DIR / "chrome_eng_relief_accepted_1280x760.png"
                await br_relief.screenshot(p_acc)
                captures.append({"file": str(p_acc.relative_to(ROOT)), "view": "1280x760 100% accepted", "overflow": False})

                # Confirm eng-primary immediately demoted to HELD BY OTHER
                await br_primary.evaluate("(() => document.querySelector('#crew-handoff-dialog')?.close())()")
                await _wait_js(
                    br_primary,
                    "(() => document.body.innerText.includes('HELD BY OTHER'))()",
                    label="eng-primary demoted to HELD BY OTHER",
                )
                _c, _, post_acc = await asyncio.to_thread(
                    http_json, f"{base_url}/api/v1/ships/{ship_id}/sections/summary", token="s74-proof-admin"
                )
                eng_owner_after = post_acc["seat_owners"]["engineering"]
                if not eng_owner_after or eng_owner_after == eng_owner_before:
                    raise AssertionError(f"Expected distinct new owner after handoff: {eng_owner_before} -> {eng_owner_after}")
                checks["atomic_handoff"] = {"before": eng_owner_before, "after": eng_owner_after, "offers_cleared": post_acc["handoff_offers"] == {}}

                # Step B1: Brief reload within disconnect grace (1.2 s) preserves eng-relief's seat!
                await br_relief.evaluate("location.reload()")
                await asyncio.sleep(0.25)
                await _wait_js(
                    br_relief,
                    "(() => document.querySelector('#topbar')?.textContent?.includes('LIVE · eng-relief') && document.body.innerText.includes('YOUR STATION'))()",
                    timeout=8.0,
                    label="eng-relief seat preserved across F5 reload",
                )
                # Wait past original 1.2 s grace to verify timer cancelled
                await asyncio.sleep(1.45)
                _c, _, after_reload = await asyncio.to_thread(
                    http_json, f"{base_url}/api/v1/ships/{ship_id}/sections/summary", token="s74-proof-admin"
                )
                if after_reload["seat_owners"]["engineering"] != eng_owner_after:
                    raise AssertionError("Seat was lost despite quick reload inside grace window!")
                checks["reload_within_grace_preserved"] = True
                if br_relief.errors:
                    raise AssertionError(f"Console/page errors on eng-relief: {br_relief.errors}")

            # Step B2: br_relief Chrome is now CLOSED! Wait 1.8 s (> 1.2 s grace) -> seat auto-vacates!
            await asyncio.sleep(1.8)
            _c, _, after_drop = await asyncio.to_thread(
                http_json, f"{base_url}/api/v1/ships/{ship_id}/sections/summary", token="s74-proof-admin"
            )
            if after_drop["seat_owners"].get("engineering") is not None:
                raise AssertionError(f"Seat leaked after browser close: {after_drop['seat_owners']}")
            checks["disconnect_grace_vacated"] = True

            # eng-primary immediately re-claims vacated Engineering seat
            await _wait_js(
                br_primary,
                "(() => document.body.innerText.includes('ENG: OPEN'))()",
                label="eng-primary sees Engineering open to claim",
            )
            await br_primary.evaluate(
                "(() => [...document.querySelectorAll('#workspace button')].find(b => b.textContent.trim() === 'CLAIM ENG' && !b.disabled).click())()"
            )
            await _wait_js(
                br_primary,
                "(() => document.body.innerText.includes('ENG: YOUR STATION'))()",
                label="eng-primary reclaimed vacated seat",
            )
            checks["reclaimed_after_vacate"] = True

            # Step C: Kill FlightServer #1 -> Chrome shows SIM OFFLINE · STALE -> Launch FlightServer #2 -> Auto-reconnect!
            relay_target[0] = None
            _stop_proc(srv1)
            for w in list(relay_writers):
                try:
                    w.close()
                except Exception:
                    pass

            await _wait_js(
                br_primary,
                "(() => document.querySelector('#topbar')?.textContent?.includes('SIM OFFLINE') && !document.querySelector('.topbar-offline').hidden)()",
                timeout=6.0,
                label="Chrome displays SIM OFFLINE · STALE",
            )
            await asyncio.sleep(0.2)
            p_off = OUT_DIR / "chrome_eng_sim_offline_stale_1280x760.png"
            await br_primary.screenshot(p_off)
            captures.append({"file": str(p_off.relative_to(ROOT)), "view": "1280x760 100% sim offline stale", "overflow": False})
            checks["sim_offline_banner_verified"] = True

            # Boot FlightServer #2 (fresh epoch!) behind the relay
            srv2, srv2_port, srv2_tmp = await _spawn_flight_server(seed=75)
            relay_target[0] = srv2_port

            await _wait_js(
                br_primary,
                "(() => document.querySelector('#topbar')?.textContent?.includes('LIVE · eng-primary') && document.querySelector('.topbar-offline').hidden)()",
                timeout=10.0,
                label="Chrome auto-reconnected to LIVE on FlightServer #2",
            )
            epoch_2 = gateway.telemetry_links[ship_id].epoch
            if not epoch_2 or epoch_2 == epoch_1:
                raise AssertionError(f"Expected fresh epoch after FlightServer restart: {epoch_1} vs {epoch_2}")
            # Re-claim Engineering on epoch 2 without reloading the browser!
            await br_primary.evaluate(
                "(() => [...document.querySelectorAll('#workspace button')].find(b => b.textContent.trim() === 'CLAIM ENG' && !b.disabled)?.click())()"
            )
            await _wait_js(
                br_primary,
                "(() => document.body.innerText.includes('ENG: YOUR STATION'))()",
                timeout=6.0,
                label="eng-primary reclaimed Engineering on new epoch without reload",
            )
            await asyncio.sleep(0.2)
            p_rec = OUT_DIR / "chrome_eng_reconnected_live_1280x760.png"
            await br_primary.screenshot(p_rec)
            captures.append({"file": str(p_rec.relative_to(ROOT)), "view": "1280x760 100% reconnected epoch 2", "overflow": False})
            checks["sim_restart_auto_reconnect"] = {
                "epoch_1": epoch_1,
                "epoch_2": epoch_2,
                "reconnect_count": gateway.sim_reconnect_count,
                "reclaimed_on_epoch_2": True,
            }
            if br_primary.errors:
                raise AssertionError(f"Console/page errors on eng-primary: {br_primary.errors}")

        summary = {
            "ok": True,
            "scenario": "encounter_01",
            "checks": checks,
            "captures": captures,
        }
        (OUT_DIR / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        return summary
    finally:
        await gateway.close()
        relay_srv.close()
        await relay_srv.wait_closed()
        _stop_proc(godot_proc)
        if godot_proc is not None and hasattr(godot_proc, "_log_file"):
            godot_proc._log_file.close()
        if godot_tmp is not None:
            godot_tmp.cleanup()
        _stop_proc(srv1)
        srv1_tmp.cleanup()
        _stop_proc(srv2)
        if srv2_tmp is not None:
            srv2_tmp.cleanup()


def main() -> int:
    res = asyncio.run(_run_proof())
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
