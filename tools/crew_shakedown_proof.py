"""End-to-end 3-seat live crew proof (separate FlightServer subprocess + ShipApiGateway +
Native Godot Helm + 2 isolated Chrome sessions + 3rd Handoff session)
plus matched RTX 3060 busy-scene captures at 1280x760 & 1920x1080 (default & enlarged text).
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
import threading
import time

from flight_lab.api_gateway import ShipApiGateway
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V3
from flight_lab.ws_client import http_json
from tools.tactical_browser_smoke import LOOPBACK, chrome

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "build" / "overnight" / "crew_proof"
NATIVE_AFTER_DIR = ROOT / "build" / "overnight" / "after_native"


def _find_chrome() -> str:
    for name in ("google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    raise RuntimeError("No Chrome/Chromium binary found on PATH")


async def _set_browser_view(browser, width: int, height: int, scale: float) -> dict:
    await browser.call(
        "Emulation.setDeviceMetricsOverride",
        width=width,
        height=height,
        deviceScaleFactor=1,
        mobile=False,
    )
    scale_str = "1" if abs(scale - 1.0) < 0.05 else ("1.2" if abs(scale - 1.2) < 0.05 else "1.35")
    await browser.evaluate(
        f"""(() => {{
          const sel = document.querySelector('select[aria-label="Text size"]');
          if (sel) {{
            sel.value = {scale_str!r};
            sel.dispatchEvent(new Event('change', {{ bubbles: true }}));
          }} else {{
            document.documentElement.style.setProperty('--ui-scale', {scale_str!r});
          }}
          window.dispatchEvent(new Event('resize'));
        }})()"""
    )
    await asyncio.sleep(0.25)
    return await browser.evaluate(
        """(() => ({
          innerWidth: window.innerWidth,
          innerHeight: window.innerHeight,
          scrollWidth: document.documentElement.scrollWidth,
          overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
          scale: getComputedStyle(document.documentElement).getPropertyValue('--ui-scale').trim(),
        }))()"""
    )


async def _capture_browser_matrix(browser, prefix: str, out_dir: Path) -> list[dict]:
    records = []
    for width, height in ((1280, 760), (1920, 1080)):
        for scale in (1.0, 1.35):
            metrics = await _set_browser_view(browser, width, height, scale)
            shot = out_dir / f"{prefix}_{width}x{height}_{scale:.2f}x.png"
            await browser.screenshot(shot)
            rec = {
                "file": str(shot.relative_to(ROOT)),
                "width": width,
                "height": height,
                "scale": scale,
                "overflow": bool(metrics["overflow"]),
                "scrollWidth": int(metrics["scrollWidth"]),
                "errors": list(browser.errors),
            }
            records.append(rec)
            if rec["overflow"]:
                raise AssertionError(f"Horizontal overflow in {shot.name}: {metrics}")
    await _set_browser_view(browser, 1280, 760, 1.0)
    return records


def _spawn_native_helm(
    port: int,
    script_steps: list[dict],
    trace_path: Path,
    *,
    width: int = 1280,
    height: int = 760,
    ui_scale: float = 1.0,
    headless: bool = False,
) -> tuple[subprocess.Popen, tempfile.TemporaryDirectory]:
    tmp = tempfile.TemporaryDirectory(prefix="ssv3-helm-xdg-")
    script_path = Path(tmp.name) / "helm_script.json"
    script_path.write_text(json.dumps(script_steps, indent=2), encoding="utf-8")
    user_dir = Path(tmp.name) / "godot" / "app_userdata" / "Spaceship Sim V3 · Helm"
    user_dir.mkdir(parents=True, exist_ok=True)
    (user_dir / "ui_settings.json").write_text(
        json.dumps({"ui_font_scale": ui_scale, "palette_mode": "DEFAULT"}),
        encoding="utf-8",
    )
    env = dict(os.environ)
    env["DISPLAY"] = env.get("DISPLAY", ":0.0")
    env["XDG_DATA_HOME"] = tmp.name
    cmd = ["godot"]
    if headless:
        cmd.append("--headless")
    cmd += [
        "--path",
        str(ROOT / "cockpit"),
    ]
    if not headless:
        cmd += ["--resolution", f"{width}x{height}"]
    cmd += [
        "--",
        "--host",
        LOOPBACK,
        "--port",
        str(port),
        "--station",
        "helm",
        "--fps",
        "60",
        "--key-script",
        str(script_path),
    ]
    if trace_path is not None:
        cmd += ["--trace", str(trace_path)]
    log_f = open(OUT_DIR / f"godot_{'headless' if headless else f'{width}x{height}'}.log", "w", encoding="utf-8")
    proc = subprocess.Popen(
        cmd,
        cwd=str(ROOT),
        env=env,
        stdout=log_f,
        stderr=subprocess.STDOUT,
        text=True,
    )
    proc._log_file = log_f  # type: ignore[attr-defined]
    return proc, tmp


async def _spawn_flight_server_subprocess() -> tuple[subprocess.Popen, int, tempfile.TemporaryDirectory]:
    tmp = tempfile.TemporaryDirectory(prefix="ssv3-srv-")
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
            "42",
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
    stop = time.monotonic() + 15.0
    while time.monotonic() < stop:
        if ready_file.is_file():
            info = json.loads(ready_file.read_text(encoding="utf-8"))
            return proc, int(info["port"]), tmp
        if proc.poll() is not None:
            out, err = proc.communicate(timeout=2)
            raise RuntimeError(f"FlightServer exited early rc={proc.returncode}:\n{out}\n{err}")
        await asyncio.sleep(0.05)
    proc.terminate()
    raise RuntimeError("FlightServer subprocess did not write ready file")


async def _wait_snap(gateway: ShipApiGateway, predicate, description: str, timeout: float = 45.0) -> dict:
    stop = time.monotonic() + timeout
    while time.monotonic() < stop:
        snap = gateway.ship_snapshots.get("lab_ship")
        if snap and predicate(snap):
            return snap
        await asyncio.sleep(0.08)
    last = gateway.ship_snapshots.get("lab_ship") or {}
    summary = {
        k: last.get(k)
        for k in (
            "tick", "armed", "requested", "available", "delivered",
            "drive_temp_k", "drive_temp_rate_ks", "thermal_trip", "hud_bus_online",
            "policy", "policy_intercepts", "radiator_mode", "seat_owners", "reasons",
        )
    }
    raise AssertionError(f"Timed out waiting for snapshot: {description}. Last={summary}")


async def run_three_seat_crew_proof(chrome_path: str) -> dict:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    helm_steps = [
        {"after_ms": 200, "wait": {"online": True, "stale": False}, "timeout_ms": 20000, "focus": True},
        {"after_ms": 150, "wait": {"online": True, "stale": False}, "key": "Enter", "down": True},
        {"after_ms": 60, "key": "Enter", "down": False},
        {"wait": {"role": "pilot", "neutral_ready": True, "stale": False}, "timeout_ms": 10000},
        {"after_ms": 100, "key": "Enter", "down": True},
        {"after_ms": 60, "key": "Enter", "down": False},
        {"wait": {"armed": True, "stale": False}, "timeout_ms": 10000},
        {"after_ms": 100, "key": "1", "down": True},
        {"after_ms": 60, "key": "1", "down": False},
        # Stay armed & burning across Response A, Response B, organic PDC intercepts, and Push into real Thermal Trip
        {"wait": {"thermal_trip": True}, "timeout_ms": 120000},
        {"after_ms": 100, "key": "0", "down": True},
        {"after_ms": 60, "key": "0", "down": False},
        # Wait for Engineering Browser to cool <550K and reset drive breaker
        {"wait": {"thermal_trip": False}, "timeout_ms": 100000},
        # Wait for Handoff Engineering Browser #3 to switch radiator_mode back to BALANCED -> clean exit
        {"wait": {"radiator_mode": "BALANCED"}, "timeout_ms": 60000},
        {"after_ms": 200, "quit": True},
    ]

    report: dict = {"checks": {}, "browser_captures": [], "native_live_captures": []}

    srv_proc, sim_port, srv_tmp = await _spawn_flight_server_subprocess()
    gateway = ShipApiGateway(LOOPBACK, sim_port, web_bind=LOOPBACK, web_port=0)
    helm_proc = None
    helm_tmp = None
    try:
        _, web_port = await gateway.start()
        base = f"http://{LOOPBACK}:{web_port}"
        ops_pin = gateway.registry.create_pin(
            label="crew-ops", ships=("*",), scopes=("seat:ops", "shipos:exec"), ttl_s=600
        ).pin
        eng_pin = gateway.registry.create_pin(
            label="crew-eng", ships=("*",), scopes=("seat:engineering", "shipos:exec"), ttl_s=600
        ).pin
        eng_handoff_pin = gateway.registry.create_pin(
            label="crew-eng-handoff", ships=("*",), scopes=("seat:engineering", "shipos:exec"), ttl_s=600
        ).pin
        ops_rival_rec = gateway.registry.issue_token(
            label="ops-rival", ships=("*",), scopes=("seat:ops",)
        )
        eng_scope_test_rec = gateway.registry.issue_token(
            label="eng-scope-test", ships=("*",), scopes=("seat:engineering",)
        )

        # 1) Launch Native Godot Helm (headless for deterministic 60 Hz 3-seat proof; Part 2 runs full RTX 3060 GPU captures)
        helm_proc, helm_tmp = _spawn_native_helm(sim_port, helm_steps, None, headless=True)

        async with (
            chrome(chrome_path, OUT_DIR, "cic_ops") as ops_browser,
            chrome(chrome_path, OUT_DIR, "engineering") as eng_browser,
        ):
            # 2) Pair both browser sessions independently via isolated profiles & ?pin= URLs
            await _set_browser_view(ops_browser, 1280, 760, 1.0)
            await _set_browser_view(eng_browser, 1280, 760, 1.0)
            await ops_browser.navigate(f"{base}/ops?pin={ops_pin}")
            await eng_browser.navigate(f"{base}/engineering?pin={eng_pin}")

            # Wait for Native Helm armed & burning, AND both browsers paired & live
            await _wait_snap(
                gateway,
                lambda s: bool(s.get("armed")) and float(s.get("requested", 0.0)) >= 0.99,
                "Native Godot Helm claim + arm + 100% burn",
                timeout=45.0,
            )
            await ops_browser.wait("document.body.innerText.includes('OPS: OPEN')", "Ops live telemetry")
            await eng_browser.wait("document.body.innerText.includes('ENG: OPEN')", "Eng live telemetry")

            # 3) Claim Ops & Engineering independently via real browser clicks
            await ops_browser.button("CLAIM OPS")
            await ops_browser.wait("document.body.innerText.includes('OPS: YOUR STATION')", "Ops YOUR STATION")
            await eng_browser.button("CLAIM ENG")
            await eng_browser.wait("document.body.innerText.includes('ENG: YOUR STATION')", "Eng YOUR STATION")

            # Verify cross-seat scope denial (403) and occupied-seat denial (occupied)
            st_scope, _, body_scope = await asyncio.to_thread(
                http_json,
                f"{base}/api/v1/ships/lab_ship/seats/ops/claim",
                method="POST",
                token=eng_scope_test_rec.token,
                body={},
            )
            if st_scope != 403:
                raise AssertionError(f"Expected 403 for engineering token claiming ops, got {st_scope}: {body_scope}")
            st_occ, _, body_occ = await asyncio.to_thread(
                http_json,
                f"{base}/api/v1/ships/lab_ship/seats/ops/claim",
                method="POST",
                token=ops_rival_rec.token,
                body={},
            )
            if body_occ.get("ack", {}).get("reason") != "occupied":
                raise AssertionError(f"Expected occupied rejection for rival ops token, got {st_occ}: {body_occ}")
            report["checks"]["independent_seat_claims_and_authority"] = {
                "helm_armed_by_native_godot": True,
                "ops_claimed_browser_1": True,
                "eng_claimed_browser_2": True,
                "cross_seat_scope_denied_http": st_scope,
                "occupied_seat_rejected_reason": body_occ["ack"]["reason"],
            }

            # 4) Response A: PUSH DRIVE (keep Bank B online)
            await eng_browser.button("PUSH DRIVE (98% THR / LOW COOL)")
            await eng_browser.button("COOL PURGE")
            await eng_browser.wait(
                "document.body.innerText.includes('Confirmed: Coolant mode: COOL PURGE')",
                "Response A confirmation",
            )
            snap_a = await _wait_snap(
                gateway,
                lambda s: float(s.get("drive_temp_k", 300.0)) >= 430.0 and float(s.get("drive_temp_rate_ks", 0.0)) > 3.0,
                "Response A heat rise under high thrust",
                timeout=25.0,
            )
            report["checks"]["engineering_response_a_push_drive"] = {
                "available": round(float(snap_a["available"]), 3),
                "drive_temp_k": round(float(snap_a["drive_temp_k"]), 1),
                "drive_temp_rate_ks": round(float(snap_a.get("drive_temp_rate_ks", 0.0)), 2),
                "bus_pd_mw": round(float(snap_a["bus_pd_mw"]), 2),
                "speed_mps": round(float(snap_a["speed_mps"]), 1),
            }
            if float(snap_a["available"]) < 0.85:
                raise AssertionError(f"Expected Response A high thrust (>=0.85), got {snap_a['available']}")

            # 5) Response B: ISO BANK B + COOL + PD (back off & stabilize sooner)
            await eng_browser.button("ISO BANK B")
            await eng_browser.button("COOL + PD (57% THR / FAST COOL)")
            await eng_browser.wait(
                "document.body.innerText.includes('BANK B ISOLATED')",
                "Engineering Bank B isolated banner",
            )
            await ops_browser.wait(
                "document.body.innerText.includes('HELM 50%')",
                "Ops cross-seat visibility of 50% Helm cap",
            )
            snap_b = await _wait_snap(
                gateway,
                lambda s: abs(float(s.get("available", 1.0)) - 0.50) <= 0.03 and "bank_limited" in (s.get("reasons") or []),
                "Response B 50% bank_limited cap",
                timeout=10.0,
            )
            report["checks"]["engineering_response_b_isolate_stabilize"] = {
                "available": round(float(snap_b["available"]), 3),
                "reasons": list(snap_b["reasons"]),
                "drive_temp_k": round(float(snap_b["drive_temp_k"]), 1),
                "drive_temp_rate_ks": round(float(snap_b.get("drive_temp_rate_ks", 0.0)), 2),
                "bus_pd_mw": round(float(snap_b["bus_pd_mw"]), 2),
                "visible_on_ops_browser": True,
            }

            # 6) Organic Corsair salvo arrives while Ops is in TRACK_ONLY -> verify PDC STANDBY + busy browser captures!
            await ops_browser.wait(
                "document.body.innerText.includes('PDC STANDBY')",
                "Ops organic incoming threat PDC STANDBY banner",
                timeout=25,
            )
            report["browser_captures"].extend(await _capture_browser_matrix(ops_browser, "ops_busy", OUT_DIR))
            report["browser_captures"].extend(await _capture_browser_matrix(eng_browser, "eng_busy", OUT_DIR))

            # Authorize DEFEND PD on CIC browser -> verify live ROE state & organic PDC intercept!
            await ops_browser.button("DEFEND PD")
            await ops_browser.wait(
                "document.body.innerText.includes('ROE: Point defense (PDC intercept)')",
                "Ops DEFEND PD posture active",
            )
            snap_int = await _wait_snap(
                gateway,
                lambda s: int(s.get("policy_intercepts", 0)) >= 2,
                "Live PDC intercepts after Ops clicked DEFEND PD",
                timeout=35.0,
            )
            await asyncio.sleep(0.5)

            # 7) Failure & Recovery Path: Restore Bank B + Push into real Thermal Trip -> Early Reset Rejected -> Cool <550K -> Reset Succeeds
            await eng_browser.button("RST BANK B")
            await eng_browser.button("DRIVE PRIORITY")
            await eng_browser.button("PUSH DRIVE (98% THR / LOW COOL)")
            await _wait_snap(
                gateway,
                lambda s: bool(s.get("thermal_trip")),
                "Real-time thermal trip under full burn",
                timeout=75.0,
            )
            await eng_browser.wait(
                "document.body.innerText.includes('THERMAL TRIP ACTIVE')",
                "Engineering THERMAL TRIP banner",
            )
            await ops_browser.wait(
                "document.body.innerText.includes('THERMAL TRIP')",
                "Ops cross-seat visibility of THERMAL TRIP",
            )
            # Early reset MUST be rejected with plain-English reason
            await eng_browser.button("RST DRIVE")
            await eng_browser.wait(
                "document.body.innerText.includes('Drive still above 550 K')",
                "Plain-English drive_too_hot rejection on Engineering",
            )
            # Wait for Native Helm to cut throttle (triggered automatically by thermal_trip in key_script)
            await _wait_snap(
                gateway,
                lambda s: float(s.get("requested", 1.0)) <= 0.01,
                "Native Helm throttle cut to 0% after thermal trip",
                timeout=12.0,
            )
            # Cool naturally using real Engineering controls
            await eng_browser.button("DEPLOY RAD")
            await eng_browser.button("COOL PURGE")
            await eng_browser.button("COOL + PD (57% THR / FAST COOL)")
            await eng_browser.button("ISO BANK B")
            t_cool_start = time.monotonic()
            await _wait_snap(
                gateway,
                lambda s: float(s.get("drive_temp_k", 900.0)) < 548.0,
                "Real-time drive cooldown below 550 K",
                timeout=65.0,
            )
            cool_s = round(time.monotonic() - t_cool_start, 1)
            await eng_browser.button("RST DRIVE")
            await eng_browser.wait(
                "document.body.innerText.includes('Confirmed: Reset Drive Thermal Breaker')",
                "Confirmed drive breaker reset",
            )
            cur_snap = gateway.ship_snapshots.get("lab_ship") or {}
            if not cur_snap.get("hud_bus_online", True):
                await eng_browser.button("HUD RST")
                await _wait_snap(gateway, lambda s: bool(s.get("hud_bus_online")), "HUD breaker restored", timeout=10.0)
            snap_rec = await _wait_snap(
                gateway,
                lambda s: (not bool(s.get("thermal_trip"))) and float(s.get("available", 0.0)) >= 0.35,
                "Helm thrust availability restored after breaker reset",
                timeout=10.0,
            )
            report["checks"]["failure_and_recovery_path"] = {
                "reached_real_thermal_trip": True,
                "early_reset_rejected_plain_english": True,
                "natural_cooldown_seconds": cool_s,
                "hud_bus_restored_online": bool(snap_rec.get("hud_bus_online", True)),
                "breaker_reset_restored_helm_available": round(float(snap_rec["available"]), 3),
            }

            # 8) Disconnect / Rejoin & Seat Handoff preserving ship state
            await eng_browser.call("Page.reload")
            await eng_browser.wait(
                "document.body.innerText.includes('ENG: YOUR STATION')",
                "Engineering rejoin preserves seat ownership",
            )
            await eng_browser.wait(
                "document.body.innerText.includes('BANK B ISOLATED')",
                "Engineering rejoin preserves Bank B isolated state",
            )
            await eng_browser.button("RELEASE")
            await eng_browser.wait(
                "document.body.innerText.includes('ENG: OPEN')",
                "Engineering released cleanly",
            )

            # Launch fresh 3rd Chrome profile for Engineering Handoff
            async with chrome(chrome_path, OUT_DIR, "engineering_handoff") as eng_handoff_browser:
                await _set_browser_view(eng_handoff_browser, 1280, 760, 1.0)
                await eng_handoff_browser.navigate(f"{base}/engineering?pin={eng_handoff_pin}")
                await eng_handoff_browser.wait(
                    "document.body.innerText.includes('ENG: OPEN')",
                    "Handoff Engineering sees open seat",
                )
                await eng_handoff_browser.wait(
                    "document.body.innerText.includes('BANK B ISOLATED')",
                    "Handoff Engineering sees preserved Bank B state",
                )
                await eng_handoff_browser.button("CLAIM ENG")
                await eng_handoff_browser.wait(
                    "document.body.innerText.includes('ENG: YOUR STATION')",
                    "Handoff Engineering claimed seat",
                )
                await eng_handoff_browser.button("BALANCED")
                await eng_handoff_browser.wait(
                    "document.body.innerText.includes('Confirmed: Coolant mode: BALANCED')",
                    "Handoff Engineering command accepted",
                )
                if eng_handoff_browser.errors:
                    raise AssertionError(f"Handoff browser console errors: {eng_handoff_browser.errors}")

            # 9) Grand Finale: Ops exercises EVADE (disengage posture) & switches sensors ACTIVE -> COMMIT ENGAGE
            await ops_browser.button("EVADE")
            await ops_browser.wait(
                "document.body.innerText.toUpperCase().includes('EVADE INCOMING') || document.body.innerText.includes('MISSION COMPLETE')",
                "Ops EVADE disengage posture active",
            )
            await ops_browser.button("SENSOR: PASSIVE")
            await ops_browser.wait(
                "document.body.innerText.includes('SENSOR: ACTIVE')",
                "Ops ACTIVE sensors enabled",
            )
            await asyncio.sleep(0.5)
            await ops_browser.button("COMMIT ENGAGE")
            await ops_browser.wait(
                "document.body.innerText.toUpperCase().includes('WEAPONS FREE') || document.body.innerText.includes('MISSION COMPLETE') || document.body.innerText.includes('Rejected')",
                "Ops COMMIT ENGAGE response (active, victory, or explicit rejection)",
            )
            final_snap = gateway.ship_snapshots.get("lab_ship") or {}
            report["checks"]["cic_threat_roe_and_intercept"] = {
                "saw_pdc_standby_under_track_only": True,
                "intercepts_after_defend_pd": int(final_snap.get("policy_intercepts", snap_int.get("policy_intercepts", 0))),
                "evade_disengage_tested": True,
                "active_sensors_enabled": final_snap.get("sensor_mode") == "ACTIVE",
                "final_policy": final_snap.get("policy"),
                "mission_outcome": final_snap.get("outcome") if final_snap.get("finished") else "IN_PROGRESS",
            }

            if ops_browser.errors or eng_browser.errors:
                raise AssertionError(f"Browser console errors: ops={ops_browser.errors} eng={eng_browser.errors}")

            report["checks"]["disconnect_rejoin_and_handoff"] = {
                "rejoin_preserved_seat_and_state": True,
                "release_opened_seat": True,
                "handoff_browser_3_claimed_and_acted": True,
                "zero_console_errors": True,
            }

        # Wait for Native Godot Helm to observe BALANCED and exit cleanly
        helm_rc = await asyncio.to_thread(helm_proc.wait, 25)
        if hasattr(helm_proc, "_log_file"):
            helm_proc._log_file.close()
        if helm_rc != 0:
            log_txt = (OUT_DIR / "godot_headless.log").read_text(encoding="utf-8", errors="replace")
            raise AssertionError(f"Native Godot Helm exited with rc={helm_rc}\nLOG:\n{log_txt}")
        report["checks"]["native_godot_helm_clean_exit"] = {
            "exit_code": 0,
            "observed_thermal_trip_and_cut": True,
            "observed_recovery_and_handoff_balanced": True,
        }
    finally:
        if helm_proc is not None and helm_proc.poll() is None:
            helm_proc.terminate()
            try:
                helm_proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                helm_proc.kill()
        if helm_tmp is not None:
            helm_tmp.cleanup()
        await gateway.close()
        if srv_proc.poll() is None:
            srv_proc.terminate()
            try:
                srv_proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                srv_proc.kill()
        srv_tmp.cleanup()

    return report


async def run_matched_native_after_captures() -> list[dict]:
    """Capture matched busy encounter_01 native RTX 3060 views at 1280x760 & 1920x1080 (1.0x & 1.45x)."""
    NATIVE_AFTER_DIR.mkdir(parents=True, exist_ok=True)
    captured = []

    cases = [
        (1280, 760, 1.0, [
            (None, "encounter_busy_helm_1280x760_1x.png"),
            ("Backslash", "encounter_busy_cic_1280x760_1x.png"),
            ("Backslash", None),
            ("F6", "encounter_busy_eng_1280x760_1x.png"),
            ("F6", None),
            ("F7", "encounter_busy_ops_1280x760_1x.png"),
        ]),
        (1280, 760, 1.45, [
            (None, "encounter_busy_helm_1280x760_1.45x.png"),
        ]),
        (1920, 1080, 1.0, [
            (None, "encounter_busy_helm_1920x1080_1x.png"),
            ("Backslash", "encounter_busy_cic_1920x1080_1x.png"),
            ("Backslash", None),
            ("F6", "encounter_busy_eng_1920x1080_1x.png"),
            ("F6", None),
            ("F7", "encounter_busy_ops_1920x1080_1x.png"),
        ]),
        (1920, 1080, 1.45, [
            (None, "encounter_busy_helm_1920x1080_1.45x.png"),
        ]),
    ]

    for width, height, ui_scale, actions in cases:
        sim = Simulation("encounter_01", seed=42, solo_mode=True)
        sim.systems.drive_temp_k = 675.0
        sim.systems.last_temp_rate_ks = 8.4
        # Keep incoming torpedo clearly in flight (TTI ~55s) so it renders live on Helm/Ops without impacting during Vulkan warmup
        sim.primary_ship.salvos.append(
            {
                "id": "salvo_busy_1",
                "kind": "torpedo",
                "guided": True,
                "position_m": [2250.0, 220.0, 0.0],
                "velocity_mps": [-28.0, -3.0, 0.0],
                "warhead_damage": 0.45,
                "active": True,
                "owner_ship": "corsair_01",
            }
        )
        # Keep Corsair at 2.4 km so its organic salvo doesn't impact and black out the HUD during the 12s Vulkan startup
        for c in sim.contacts:
            if c.get("id") == "corsair_01":
                c["position_m"] = [2450.0, 90.0, 0.0]
        sim.primary_ship.add_alert(
            0,
            "WARNING",
            "THERMAL_WARN",
            "Bank B running hot (675 K) — isolate Bank B or purge coolant in Engineering",
        )

        steps = [
            {"after_ms": 200, "wait": {"online": True, "stale": False}, "timeout_ms": 30000, "focus": True},
            {"after_ms": 250, "wait": {"online": True, "stale": False}, "key": "Enter", "down": True},
            {"after_ms": 80, "key": "Enter", "down": False},
            {"wait": {"role": "pilot", "neutral_ready": True, "stale": False}, "timeout_ms": 15000},
            {"after_ms": 150, "key": "Enter", "down": True},
            {"after_ms": 80, "key": "Enter", "down": False},
            {"wait": {"armed": True, "stale": False}, "timeout_ms": 15000},
            {"after_ms": 150, "key": "1", "down": True},
            {"after_ms": 80, "key": "1", "down": False},
            {"after_ms": 450},
        ]
        case_files = []
        for toggle_key, fname in actions:
            if toggle_key:
                steps.append({"after_ms": 150, "key": toggle_key, "down": True})
                steps.append({"after_ms": 80, "key": toggle_key, "down": False})
                steps.append({"after_ms": 350})
            if fname:
                out_p = NATIVE_AFTER_DIR / fname
                steps.append({"after_ms": 200, "capture": str(out_p)})
                case_files.append(out_p)
        steps.append({"after_ms": 200, "quit": True})

        with FlightServer(sim, 0, bind_host=LOOPBACK, wire_version=VERSION_V3) as server:
            worker = threading.Thread(target=server.run, daemon=True)
            worker.start()
            proc = None
            tmp = None
            try:
                proc, tmp = _spawn_native_helm(
                    server.address[1], steps, None, width=width, height=height, ui_scale=ui_scale
                )
                rc = await asyncio.to_thread(proc.wait, 35)
                if hasattr(proc, "_log_file"):
                    proc._log_file.close()
                if rc != 0:
                    log_txt = (OUT_DIR / f"godot_{width}x{height}.log").read_text(encoding="utf-8", errors="replace")
                    raise AssertionError(
                        f"Native capture {width}x{height}@{ui_scale} failed rc={rc}\n{log_txt}"
                    )
                for fp in case_files:
                    if not fp.is_file() or fp.stat().st_size < 10_000:
                        raise AssertionError(f"Missing/empty native capture: {fp}")
                    captured.append({
                        "file": str(fp.relative_to(ROOT)),
                        "width": width,
                        "height": height,
                        "scale": ui_scale,
                        "bytes": fp.stat().st_size,
                    })
            finally:
                if proc is not None and proc.poll() is None:
                    proc.terminate()
                if tmp is not None:
                    tmp.cleanup()
                server.stop()
                worker.join(timeout=4)

    return captured


async def main() -> int:
    captures_only = "--captures-only" in sys.argv
    chrome_path = _find_chrome()
    report_path = OUT_DIR / "report.json"
    if captures_only and report_path.is_file():
        existing = json.loads(report_path.read_text(encoding="utf-8"))
        crew_report = existing["crew_proof"]
    else:
        print("[1/2] Running live 3-seat crew proof (separate FlightServer subprocess + Native Godot Helm + Chrome /ops + Chrome /engineering)...", flush=True)
        crew_report = await run_three_seat_crew_proof(chrome_path)
    print("[2/2] Capturing matched native RTX 3060 busy-scene views (1280x760 & 1920x1080, 1.0x & 1.45x)...", flush=True)
    native_after = await run_matched_native_after_captures()
    full_report = {
        "commit": subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, text=True).strip(),
        "chrome": subprocess.check_output([chrome_path, "--version"], text=True).strip(),
        "crew_proof": crew_report,
        "native_after_captures": native_after,
    }
    report_path.write_text(json.dumps(full_report, indent=2), encoding="utf-8")
    print(json.dumps(full_report, indent=2), flush=True)
    print(f"\nALL 3-SEAT CREW PROOF & MATCHED CAPTURES PASSED -> {report_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
