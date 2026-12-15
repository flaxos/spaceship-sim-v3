"""Sprint 85 End-to-End Live Hardware, Performance, Multi-Crew, & Save/Reload Proof Runner.

Runs on flax-lab (DISPLAY=:0.0, NVIDIA GeForce RTX 3060):
  1. Live RTX 3060 Vulkan Forward+ captures + uncapped frame-time benchmark (Cockpit vs Full-Screen CIC)
     across `shakedown_00` (calm), `tactical_lesson_01` (flare + LIDAR + frozen last-known), and
     `knife_fight_01` (busy) at 1280x760 & 1920x1080, 1.00x & 1.45x text scale.
  2. Live 3-session multi-crew proof against ONE `FlightServer --crew --wire-v3 --scenario knife_fight_01`
     + `ShipApiGateway` + two isolated Chrome sessions (`/ops` + `/engineering`) + native Godot cockpit (`helm`):
     verifies entering/using/exiting CIC on native Helm never disturbs Ops/Engineering seats or leaks
     unauthorized commands, and verifies FoW ship-scoping isolation.
  3. Live `--load-save` checkpoint round-trip verifying frozen last-known positions and distant flares survive
     real server restart.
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
from flight_lab.simulation import Simulation  # noqa: E402
from tools.tactical_browser_smoke import LOOPBACK, chrome  # noqa: E402
from tools.tactical_weapons_proof import _find_chrome, _set_view, _wait_js  # noqa: E402

OUT_DIR = ROOT / "build" / "sprint85-cic-proof"


async def _spawn_server(scenario: str, *, crew: bool = False, load_save: Path | None = None) -> tuple[subprocess.Popen, int, tempfile.TemporaryDirectory]:
    tmp = tempfile.TemporaryDirectory(prefix=f"ssv3-s85-{scenario}-")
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
    if load_save is not None:
        cmd.extend(["--load-save", str(load_save)])
    proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        if ready_file.is_file():
            info = json.loads(ready_file.read_text(encoding="utf-8"))
            return proc, int(info["port"]), tmp
        if proc.poll() is not None:
            out, err = proc.communicate(timeout=2)
            raise RuntimeError(f"FlightServer ({scenario}) exited early ({proc.returncode}): {out}\n{err}")
        await asyncio.sleep(0.05)
    proc.terminate()
    raise TimeoutError(f"Timed out waiting for FlightServer ({scenario})")


def _stop_proc(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=4.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=2.0)


async def _run_gpu_visual_and_perf() -> dict:
    p_calm, calm_port, t_calm = await _spawn_server("shakedown_00", crew=False)
    p_tac, tac_port, t_tac = await _spawn_server("tactical_lesson_01", crew=False)
    p_busy, busy_port, t_busy = await _spawn_server("knife_fight_01", crew=False)
    try:
        env = os.environ.copy()
        env.setdefault("DISPLAY", ":0.0")
        env["S85_OUT_DIR"] = str(OUT_DIR)
        env["S85_CALM_PORT"] = str(calm_port)
        env["S85_TAC_PORT"] = str(tac_port)
        env["S85_BUSY_PORT"] = str(busy_port)
        cmd = [
            "godot", "--path", "cockpit", "-s", "res://tests/capture_s85_cic_gpu.gd",
        ]
        res = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=180)
        if res.returncode != 0:
            raise RuntimeError(f"capture_s85_cic_gpu failed ({res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
        report_path = OUT_DIR / "gpu_report.json"
        return json.loads(report_path.read_text(encoding="utf-8"))
    finally:
        for p in (p_calm, p_tac, p_busy):
            _stop_proc(p)
        for t in (t_calm, t_tac, t_busy):
            t.cleanup()


_NATIVE_CREW_GD = """extends SceneTree
const HelmScene = preload("res://helm.gd")
func _init() -> void:
\tcall_deferred("_run")
func _run() -> void:
\tvar port := int(OS.get_environment("S85_CREW_PORT"))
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
\t\tif not scene._buffer.latest.is_empty() and scene._link.online:
\t\t\tbreak
\t\tawait process_frame
\tscene._send("claim", {"seat": "helm"})
\tfor _i in range(25):
\t\tawait process_frame
\tvar before_owners: Dictionary = scene._buffer.latest.get("seat_owners", {}).duplicate(true)
\t# Enter CIC, orbit, pan, zoom, focus corsair_raider, recenter, exit CIC
\tscene._toggle_holotable()
\tfor _i in range(12):
\t\tawait process_frame
\tscene._cic_holotable.holotable.orbit_by(0.5, -0.15)
\tscene._cic_holotable.holotable.pan_by(80.0, -40.0)
\tscene._cic_holotable.holotable.zoom_smooth(2.5)
\tscene._cic_holotable.holotable.focus_contact("corsair_raider", false)
\tfor _i in range(20):
\t\tawait process_frame
\tscene._cic_holotable.holotable.recenter_own_ship(false)
\tscene._toggle_holotable()
\tfor _i in range(20):
\t\tawait process_frame
\tvar after_owners: Dictionary = scene._buffer.latest.get("seat_owners", {}).duplicate(true)
\tvar out := {
\t\t"online": scene._link.online,
\t\t"session": str(scene._buffer.latest.get("session", "")),
\t\t"held_seats": scene._buffer.latest.get("held_seats", []),
\t\t"before_owners": before_owners,
\t\t"after_owners": after_owners,
\t\t"cic_closed": not scene._cic_holotable.visible,
\t}
\tprint("CREW_NATIVE:" + JSON.stringify(out))
\tscene._link.disconnect_link()
\tscene.queue_free()
\tquit(0)
"""


async def _verify_multicrew_and_fow() -> dict:
    chrome_bin = _find_chrome()
    srv_proc, sim_port, tmp = await _spawn_server("knife_fight_01", crew=True)
    gateway = ShipApiGateway(
        LOOPBACK,
        sim_port,
        web_bind=LOOPBACK,
        web_port=0,
        admin_token="s85-crew-admin",
    )
    native_script = Path(tmp.name) / "native_crew_cic.gd"
    native_script.write_text(_NATIVE_CREW_GD, encoding="utf-8")
    try:
        _host, web_port = await gateway.start()
        base = f"http://{LOOPBACK}:{web_port}"
        ops_pin = gateway.registry.create_pin(
            label="cic-ops", ships=("vanguard",), scopes=("seat:ops", "shipos:exec"), rate_limit_hz=20.0
        )
        eng_pin = gateway.registry.create_pin(
            label="eng-deck", ships=("vanguard",), scopes=("seat:engineering", "shipos:exec"), rate_limit_hz=20.0
        )
        obs_beta_tok = gateway.registry.issue_token(
            label="obs-beta", ships=("corsair_raider",), scopes=("observer",), rate_limit_hz=10.0
        )
        ops_url = f"{base}/ops?pin={ops_pin.pin}&ship=vanguard"
        eng_url = f"{base}/engineering?pin={eng_pin.pin}&ship=vanguard"

        async with chrome(chrome_bin, OUT_DIR, "s85-ops") as c_ops, chrome(chrome_bin, OUT_DIR, "s85-eng") as c_eng:
            await _set_view(c_ops, 1280, 760, "1")
            await _set_view(c_eng, 1280, 760, "1")
            await c_ops.navigate(ops_url)
            await c_eng.navigate(eng_url)
            await _wait_js(c_ops, "(() => document.querySelector('#topbar')?.textContent?.includes('LIVE · cic-ops'))()", label="Web /ops LIVE")
            await _wait_js(c_eng, "(() => document.querySelector('#topbar')?.textContent?.includes('LIVE · eng-deck'))()", label="Web /eng LIVE")

            # Claim Ops on Chrome B and Engineering on Chrome C via their station UI buttons
            await c_ops.evaluate(
                "(() => { const b = [...document.querySelectorAll('#workspace button')].find(x => x.textContent.trim() === 'CLAIM OPS' && !x.disabled); if (!b) throw new Error('CLAIM OPS missing'); b.click(); })()"
            )
            await c_eng.evaluate(
                "(() => { const b = [...document.querySelectorAll('#workspace button')].find(x => /CLAIM ENG/i.test(x.textContent) && !x.disabled); if (!b) throw new Error('CLAIM ENG missing'); b.click(); })()"
            )
            await _wait_js(c_ops, "(() => document.body.innerText.includes('OPS: YOUR STATION'))()", label="Ops seat claimed")
            await _wait_js(c_eng, "(() => document.body.innerText.includes('ENG: YOUR STATION'))()", label="Engineering seat claimed")

            # Now run live Native Godot Cockpit claiming Helm, opening CIC, orbiting/panning/zooming/focusing, closing CIC
            nat_env = os.environ.copy()
            nat_env["S85_CREW_PORT"] = str(sim_port)
            proc_nat = await asyncio.to_thread(
                subprocess.run,
                ["godot", "--headless", "--path", "cockpit", "-s", str(native_script)],
                cwd=str(ROOT),
                env=nat_env,
                capture_output=True,
                text=True,
                timeout=45,
            )
            if proc_nat.returncode != 0:
                raise RuntimeError(f"Native crew CIC check failed:\n{proc_nat.stdout}\n{proc_nat.stderr}")
            nat_line = [ln for ln in proc_nat.stdout.splitlines() if ln.startswith("CREW_NATIVE:")]
            if not nat_line:
                raise RuntimeError(f"Missing CREW_NATIVE marker in stdout:\n{proc_nat.stdout}")
            nat_info = json.loads(nat_line[-1].split("CREW_NATIVE:", 1)[1])

            # Check both isolated Chrome stations remained error-free and kept their seats intact
            ops_still = await c_ops.evaluate("document.body.innerText.includes('OPS: YOUR STATION')")
            eng_still = await c_eng.evaluate("document.body.innerText.includes('ENG: YOUR STATION')")

            # Verify HTTP API ship-scoping FoW off-thread so ShipApiGateway's event loop stays live!
            import urllib.request
            import urllib.error

            def _check_fow_http() -> tuple[dict, bool]:
                hdrs = {"Authorization": f"Bearer {obs_beta_tok.token}"}
                req_beta = urllib.request.Request(f"{base}/api/v1/ships/corsair_raider/snapshot", headers=hdrs)
                with urllib.request.urlopen(req_beta, timeout=5) as resp:
                    b_snap = json.loads(resp.read().decode("utf-8"))
                a_denied = False
                try:
                    req_alpha = urllib.request.Request(f"{base}/api/v1/ships/vanguard/snapshot", headers=hdrs)
                    urllib.request.urlopen(req_alpha, timeout=5)
                except urllib.error.HTTPError as exc:
                    a_denied = (exc.code == 403)
                return b_snap, a_denied

            beta_snap, alpha_denied = await asyncio.to_thread(_check_fow_http)

            before_o = nat_info.get("before_owners", {})
            after_o = nat_info.get("after_owners", {})
            assert nat_info.get("online"), "Native Helm lost connection"
            assert nat_info.get("cic_closed"), "Native Helm CIC did not close cleanly"
            assert "helm" in nat_info.get("held_seats", []), f"Native Helm lost seat: {nat_info}"
            assert ops_still and eng_still, f"Browser crew lost station ownership: ops={ops_still} eng={eng_still}"
            assert before_o.get("ops") is not None and after_o.get("ops") == before_o.get("ops"), f"Ops seat changed during CIC: {before_o} -> {after_o}"
            assert before_o.get("engineering") is not None and after_o.get("engineering") == before_o.get("engineering"), f"Engineering seat changed during CIC: {before_o} -> {after_o}"
            assert not c_ops.errors, f"Web /ops errors: {c_ops.errors}"
            assert not c_eng.errors, f"Web /eng errors: {c_eng.errors}"
            assert alpha_denied, "Ship-scoped token for corsair_raider was NOT denied on vanguard!"
            assert beta_snap.get("ship_id") == "corsair_raider", "Unexpected ship_id on beta token"

            return {
                "ok": True,
                "native_helm": nat_info,
                "ops_seat_preserved": after_o.get("ops") == before_o.get("ops") and bool(ops_still),
                "eng_seat_preserved": after_o.get("engineering") == before_o.get("engineering") and bool(eng_still),
                "fow_cross_ship_denied_403": alpha_denied,
                "ops_chrome_errors": len(c_ops.errors),
                "eng_chrome_errors": len(c_eng.errors),
            }
    finally:
        await gateway.close()
        _stop_proc(srv_proc)
        tmp.cleanup()


async def _verify_live_save_reload() -> dict:
    # Create a real checkpoint with BOTH a frozen last-known track AND a live thermal flare,
    # then boot a live FlightServer with --load-save and verify via TCP wire-v3 hello+snapshot!
    sim = Simulation("tactical_lesson_01", seed=84, epoch="s85_save_src", solo_mode=True)
    for _ in range(30):
        sim.step()
    probe = sim._find_contact("shadow_probe_01")
    probe["emission"] = 0.04
    probe["base_emission"] = 0.04
    sim.step()
    snap_before = sim.snapshot()
    lk_pos = list(snap_before["tracks"]["shadow_probe_01"]["last_known_pos_m"])
    flare_b = list(snap_before["thermal_flares"][0]["bearing_unit"])

    with tempfile.TemporaryDirectory(prefix="ssv3-s85-save-") as td:
        save_path = Path(td) / "s85_cic_save.json"
        save_path.write_text(json.dumps(sim.export_checkpoint(continuous=True)), encoding="utf-8")
        proc, port, srv_tmp = await _spawn_server("tactical_lesson_01", crew=False, load_save=save_path)
        try:
            reader, writer = await asyncio.open_connection(LOOPBACK, port)
            snap_after = None
            for _ in range(10):
                line = await asyncio.wait_for(reader.readline(), timeout=5.0)
                msg = json.loads(line.decode("utf-8"))
                if msg.get("type") in ("snapshot", "keyframe"):
                    snap_after = msg.get("snapshot", msg)
                    break
            writer.close()
            await writer.wait_closed()
            assert snap_after is not None, "No snapshot received from --load-save server"
            assert snap_after["tracks"]["shadow_probe_01"]["lost"] is True
            assert snap_after["tracks"]["shadow_probe_01"]["last_known_pos_m"] == lk_pos
            assert len(snap_after.get("thermal_flares", [])) == 1
            assert snap_after["thermal_flares"][0]["bearing_unit"] == flare_b
            return {
                "ok": True,
                "restored_last_known_pos_m": lk_pos,
                "restored_flare_bearing": flare_b,
            }
        finally:
            _stop_proc(proc)
            srv_tmp.cleanup()


async def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    gpu = await _run_gpu_visual_and_perf()
    crew = await _verify_multicrew_and_fow()
    save_reload = await _verify_live_save_reload()
    summary = {"gpu": gpu, "multicrew": crew, "save_reload": save_reload}
    (OUT_DIR / "proof_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
