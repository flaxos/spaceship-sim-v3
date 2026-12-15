"""Sprint 90 Phase 20 Full Acceptance Proof Runner.

Runs live on flax-lab (DISPLAY=:0.0, NVIDIA GeForce RTX 3060):
  1. Live RTX 3060 Vulkan Forward+ captures + uncapped 1920x1080 frame-time benchmarks
     across Lesson 2A (tactical_lesson_01), Lesson 2B (tactical_weapons_01),
     Ceres Shadow Ambush (probe_ambush_01), and Knife Fight (knife_fight_01) at
     1920x1080 (1.00x) and 1280x760 (1.45x max text scale).
  2. Live 3-session multi-crew proof against ONE `FlightServer --crew --wire-v3 --scenario knife_fight_01`
     + `ShipApiGateway` + isolated Chrome `/ops` + isolated Chrome `/engineering` + live Native Godot `helm`:
       - Chrome `/ops` clicks `LAUNCH PROBE` -> verifies probe appears on Native Helm & ammo drops 4 -> 3.
       - Chrome `/ops` clicks `REQ HELM RAIL ALIGN` -> verifies `HELM_CUE` delivered to Native Helm
         with `assist_mode == "MANUAL"` (zero seat theft / zero control override) & `0` Chrome errors!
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
from tools.cic_fullscreen_proof import _spawn_server, _stop_proc  # noqa: E402
from tools.tactical_browser_smoke import LOOPBACK, chrome  # noqa: E402
from tools.tactical_weapons_proof import _find_chrome, _set_view, _wait_js  # noqa: E402

OUT_DIR = ROOT / "build" / "sprint90-phase20-proof"


async def _run_gpu_proof() -> dict:
    p_2a, port_2a, t_2a = await _spawn_server("tactical_lesson_01", crew=False)
    p_2b, port_2b, t_2b = await _spawn_server("tactical_weapons_01", crew=False)
    p_amb, port_amb, t_amb = await _spawn_server("probe_ambush_01", crew=False)
    p_kf, port_kf, t_kf = await _spawn_server("knife_fight_01", crew=False)
    try:
        env = os.environ.copy()
        env.setdefault("DISPLAY", ":0.0")
        env["S90_OUT_DIR"] = str(OUT_DIR)
        env["S90_PORT_2A"] = str(port_2a)
        env["S90_PORT_2B"] = str(port_2b)
        env["S90_PORT_AMB"] = str(port_amb)
        env["S90_PORT_KF"] = str(port_kf)
        res = subprocess.run(
            ["godot", "--path", "cockpit", "-s", "res://tests/capture_s90_phase20_gpu.gd"],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
        )
        if res.returncode != 0:
            raise RuntimeError(f"capture_s90_phase20_gpu failed ({res.returncode}):\n{res.stdout}\n{res.stderr}")
        return json.loads((OUT_DIR / "gpu_report.json").read_text(encoding="utf-8"))
    finally:
        for p in (p_2a, p_2b, p_amb, p_kf):
            _stop_proc(p)
        for t in (t_2a, t_2b, t_amb, t_kf):
            t.cleanup()


_NATIVE_HELM_POLL_GD = """extends SceneTree
const HelmScene = preload("res://helm.gd")
func _init() -> void:
\tcall_deferred("_run")
func _run() -> void:
\tvar port := int(OS.get_environment("S90_CREW_PORT"))
\tvar ready_p := OS.get_environment("S90_HELM_READY")
\tvar done_p := OS.get_environment("S90_HELM_DONE")
\tvar scene := HelmScene.new()
\tscene.set_meta("disable_autostart", true)
\troot.add_child(scene)
\tawait process_frame
\tawait process_frame
\tif scene._main_menu != null:
\t\tscene._main_menu.visible = false
\tscene._link.connect_to("127.0.0.1", port)
\tvar t0 := Time.get_ticks_usec()
\twhile float(Time.get_ticks_usec() - t0) / 1e6 < 8.0:
\t\tif scene._link.online and not scene._buffer.latest.is_empty():
\t\t\tbreak
\t\tawait process_frame
\tscene._send("claim", {"seat": "helm"})
\tfor _i in range(20):
\t\tawait process_frame
\tvar rf := FileAccess.open(ready_p, FileAccess.WRITE)
\trf.store_string("READY")
\trf.close()
\tvar saw_probe := false
\tvar saw_cue := false
\tvar cue_mode := ""
\tvar assist_during_cue := ""
\tvar t1 := Time.get_ticks_usec()
\twhile float(Time.get_ticks_usec() - t1) / 1e6 < 12.0:
\t\tvar sn: Dictionary = scene._buffer.latest
\t\tvar probes_v: Variant = sn.get("probes", [])
\t\tif probes_v is Array and not (probes_v as Array).is_empty():
\t\t\tsaw_probe = true
\t\tvar rar_v: Variant = sn.get("rail_align_request")
\t\tif rar_v is Dictionary:
\t\t\tsaw_cue = true
\t\t\tcue_mode = str((rar_v as Dictionary).get("mode", ""))
\t\t\tassist_during_cue = str(sn.get("assist_mode", "MANUAL"))
\t\tif saw_probe and saw_cue:
\t\t\tbreak
\t\tawait process_frame
\tvar out := {
\t\t"online": scene._link.online,
\t\t"held_seats": scene._buffer.latest.get("held_seats", []),
\t\t"seat_owners": scene._buffer.latest.get("seat_owners", {}),
\t\t"saw_probe": saw_probe,
\t\t"saw_cue": saw_cue,
\t\t"cue_mode": cue_mode,
\t\t"assist_during_cue": assist_during_cue,
\t\t"probe_ammo": int(scene._buffer.latest.get("probe_ammo", -1)),
\t}
\tvar df := FileAccess.open(done_p, FileAccess.WRITE)
\tdf.store_string(JSON.stringify(out))
\tdf.close()
\tscene._link.disconnect_link()
\tquit(0)
"""


async def _run_multicrew_probe_and_rail_cue() -> dict:
    chrome_bin = _find_chrome()
    srv_proc, sim_port, tmp = await _spawn_server("knife_fight_01", crew=True)
    gateway = ShipApiGateway(
        LOOPBACK, sim_port, web_bind=LOOPBACK, web_port=0, admin_token="s90-crew-admin",
    )
    nat_script = Path(tmp.name) / "native_helm_s90.gd"
    ready_p = Path(tmp.name) / "helm_ready.txt"
    done_p = Path(tmp.name) / "helm_done.json"
    nat_script.write_text(_NATIVE_HELM_POLL_GD, encoding="utf-8")
    nat_proc: subprocess.Popen | None = None
    try:
        _host, web_port = await gateway.start()
        base = f"http://{LOOPBACK}:{web_port}"
        ops_pin = gateway.registry.create_pin(
            label="cic-ops-s90", ships=("vanguard",), scopes=("seat:ops", "shipos:exec"), rate_limit_hz=20.0
        )
        eng_pin = gateway.registry.create_pin(
            label="eng-s90", ships=("vanguard",), scopes=("seat:engineering", "shipos:exec"), rate_limit_hz=20.0
        )
        ops_url = f"{base}/ops?pin={ops_pin.pin}&ship=vanguard"
        eng_url = f"{base}/engineering?pin={eng_pin.pin}&ship=vanguard"

        # Launch Native Godot Helm concurrently so Helm holds the seat while Chrome /ops acts!
        nat_env = os.environ.copy()
        nat_env["S90_CREW_PORT"] = str(sim_port)
        nat_env["S90_HELM_READY"] = str(ready_p)
        nat_env["S90_HELM_DONE"] = str(done_p)
        nat_proc = subprocess.Popen(
            ["godot", "--headless", "--path", "cockpit", "-s", str(nat_script)],
            cwd=str(ROOT), env=nat_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        deadline = time.monotonic() + 12.0
        while time.monotonic() < deadline and not ready_p.is_file():
            await asyncio.sleep(0.05)
        if not ready_p.is_file():
            raise RuntimeError("Native Helm did not reach READY state")

        async with chrome(chrome_bin, OUT_DIR, "s90-ops") as c_ops, chrome(chrome_bin, OUT_DIR, "s90-eng") as c_eng:
            await _set_view(c_ops, 1280, 760, "1")
            await _set_view(c_eng, 1280, 760, "1")
            await c_ops.navigate(ops_url)
            await c_eng.navigate(eng_url)
            await _wait_js(c_ops, "(() => document.querySelector('#topbar')?.textContent?.includes('LIVE · cic-ops-s90'))()", label="Web /ops LIVE")
            await _wait_js(c_eng, "(() => document.querySelector('#topbar')?.textContent?.includes('LIVE · eng-s90'))()", label="Web /eng LIVE")

            await c_ops.evaluate(
                "(() => { const b = [...document.querySelectorAll('#workspace button')].find(x => x.textContent.trim() === 'CLAIM OPS' && !x.disabled); if (!b) throw new Error('CLAIM OPS missing'); b.click(); })()"
            )
            await c_eng.evaluate(
                "(() => { const b = [...document.querySelectorAll('#workspace button')].find(x => /CLAIM ENG/i.test(x.textContent) && !x.disabled); if (!b) throw new Error('CLAIM ENG missing'); b.click(); })()"
            )
            await _wait_js(c_ops, "(() => document.body.innerText.includes('OPS: YOUR STATION'))()", label="Ops claimed")
            await _wait_js(c_eng, "(() => document.body.innerText.includes('ENG: YOUR STATION'))()", label="Eng claimed")

            # Click LAUNCH PROBE on Chrome /ops
            await c_ops.evaluate(
                "(() => { const b = [...document.querySelectorAll('#workspace button')].find(x => /LAUNCH PROBE/i.test(x.textContent) && !x.disabled); if (!b) throw new Error('LAUNCH PROBE missing'); b.click(); })()"
            )
            await _wait_js(c_ops, "(() => document.body.innerText.includes('PROBES') && /LAUNCH PROBE \\(3\\)/i.test(document.body.innerText))()", label="Probe launched 4->3")

            # Click REQ HELM RAIL ALIGN on Chrome /ops (since Native Helm holds helm!)
            await c_ops.evaluate(
                "(() => { const b = [...document.querySelectorAll('#workspace button')].find(x => /REQ HELM RAIL ALIGN|ALIGN & FIRE RAIL/i.test(x.textContent) && !x.disabled); if (!b) throw new Error('RAIL ALIGN button missing'); b.click(); })()"
            )
            await _wait_js(c_ops, "(() => /CANCEL RAIL ALIGN/i.test(document.body.innerText))()", label="Rail align cue active on Web /ops")

            # Wait for Native Helm to confirm both probe AND HELM_CUE received with assist_mode == MANUAL!
            d2 = time.monotonic() + 12.0
            while time.monotonic() < d2 and not done_p.is_file():
                await asyncio.sleep(0.05)
            if not done_p.is_file():
                raise RuntimeError("Native Helm did not observe probe + HELM_CUE in time")
            nat_info = json.loads(done_p.read_text(encoding="utf-8"))

            assert nat_info["online"], "Native Helm disconnected"
            assert "helm" in nat_info["held_seats"], f"Native Helm lost seat: {nat_info}"
            assert nat_info["saw_probe"], f"Native Helm never saw probe launched from Chrome /ops: {nat_info}"
            assert nat_info["saw_cue"], f"Native Helm never saw rail_align_request from Chrome /ops: {nat_info}"
            assert nat_info["cue_mode"] == "HELM_CUE", f"Expected HELM_CUE, got: {nat_info}"
            assert nat_info["assist_during_cue"] == "MANUAL", f"Multi-crew rail cue MUST NOT override Helm assist: {nat_info}"
            assert not c_ops.errors, f"Chrome /ops errors: {c_ops.errors}"
            assert not c_eng.errors, f"Chrome /eng errors: {c_eng.errors}"
            return {
                "native_helm": nat_info,
                "chrome_ops_errors": len(c_ops.errors),
                "chrome_eng_errors": len(c_eng.errors),
            }
    finally:
        _stop_proc(nat_proc)
        await gateway.close()
        _stop_proc(srv_proc)
        tmp.cleanup()


async def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print("[S90] Running live RTX 3060 GPU visual & uncapped 1080p perf proof...")
    gpu = await _run_gpu_proof()
    print("[S90] Running live 3-session multi-crew Recon Probe + Rail Align Cue proof...")
    crew = await _run_multicrew_probe_and_rail_cue()
    summary = {"gpu": gpu, "multicrew": crew}
    (OUT_DIR / "proof_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
