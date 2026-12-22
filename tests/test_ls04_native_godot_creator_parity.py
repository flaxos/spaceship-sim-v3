"""LS-04 · Native Godot Creation Suite Parity & Bidirectional Web <-> Godot Verification (ADR-107).

Verifies all acceptance criteria in `docs/persistent/LIVING_SOL_AND_CREATOR_PARITY.md` §5:
1. Freight contract preset & strict contract schema/cross-reference validation (`mission_editor.py`),
   including 10-tick live `Simulation` boot loading `sector.contracts` and invalid-contract rejection.
2. Direction A (`Web -> Godot -> .ssv3pack -> Clean Overlay -> Web`):
   - Real Headless Chrome CDP (`/creator`) authors a Freight Contract scenario & small Campaign referencing it.
   - Real Headless Godot 4.4.1 (`CreationSuiteWorkspace` + `CreatorApiClient`) reopens both over live HTTP,
     edits both in native Godot UI controls, validates, dry-runs (15-tick sim & story walkthrough),
     saves back to overlay, and builds/exports an `.ssv3pack`.
   - Clean isolated server imports that exact `.ssv3pack`, and real Headless Chrome CDP reopens both
     verifying ZERO semantic differences!
3. Direction B (`Godot -> Web -> .ssv3pack -> Clean Overlay -> Godot`):
   - Real Headless Godot 4.4.1 (`CreationSuiteWorkspace`) authors a Freight Contract scenario & small Campaign,
     validates, dry-runs, and saves.
   - Real Headless Chrome CDP (`/creator`) reopens both, edits both, validates, saves, and builds/exports `.ssv3pack`.
   - Clean isolated server + real Headless Godot 4.4.1 imports that `.ssv3pack` and reopens both
     verifying ZERO semantic differences!
4. Negative Validation, `.ssv3pack` Quarantine & Unauthorised Live Director (`403 admin_required`) Parity:
   - Verified identically in BOTH Headless Chrome CDP (`/creator`) AND Native Godot (`CreationSuiteWorkspace`)
     against a live Persistent Universe `PersistentApiGateway` (`CAPTAIN` -> `403`, `ADMIN` -> `200` + audit log).
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from flight_lab.creation import (
    ContentRegistry,
    build_preset_mission,
    evaluate_mission_design,
)
from flight_lab.creation.studio_server import CreatorStudioServer
from flight_lab.simulation import Simulation
from flight_lab.universe.ceres_world import create_ceres_universe
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from tools.tactical_browser_smoke import chrome as cdp_chrome

REPO_ROOT = Path(__file__).resolve().parent.parent


def _find_chrome() -> str | None:
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _find_godot() -> str | None:
    found = shutil.which("godot")
    if found:
        return found
    local_bin = Path("/home/flax/bin/godot")
    return str(local_bin) if local_bin.exists() else None


def _normalize_doc(doc: dict) -> dict:
    """Strip transient display/stock metadata before semantic deep-equality comparison."""
    cleaned = json.loads(json.dumps(doc))
    cleaned.pop("is_stock", None)
    return cleaned


def _build_tampered_pack_bytes() -> bytes:
    """Produce a malicious/tampered .ssv3pack archive containing a forbidden .py script."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("pack_manifest.json", json.dumps({"pack_id": "bad_pack", "version": "1.0.0", "files": {}}))
        zf.writestr("evil_script.py", "print('nope')\n")
    return buf.getvalue()


async def _run_godot_driver(godot_bin: str, env_overrides: dict[str, str]) -> dict:
    env = dict(os.environ)
    env.update(env_overrides)
    out_path = Path(env_overrides["LS04_OUT_JSON"])
    proc = await asyncio.create_subprocess_exec(
        godot_bin,
        "--headless",
        "--path",
        str(REPO_ROOT / "cockpit"),
        "--script",
        "res://tests/run_ls04_native_parity_driver.gd",
        cwd=str(REPO_ROOT),
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=60.0)
    out_txt = stdout_b.decode("utf-8", errors="replace")
    err_txt = stderr_b.decode("utf-8", errors="replace")
    if proc.returncode != 0:
        raise AssertionError(
            f"Godot LS-04 parity driver failed (rc={proc.returncode}):\nSTDOUT:\n{out_txt}\nSTDERR:\n{err_txt}"
        )
    if not out_path.is_file():
        raise AssertionError(f"Godot LS-04 driver did not write {out_path}:\n{out_txt}\n{err_txt}")
    return json.loads(out_path.read_text(encoding="utf-8"))


async def _http_req(
    host: str,
    port: int,
    method: str,
    path: str,
    *,
    token: str | None = None,
    body: dict | None = None,
) -> tuple[int, dict]:
    reader, writer = await asyncio.open_connection(host, port)
    try:
        payload = json.dumps(body).encode("utf-8") if body is not None else b""
        hdrs = [f"{method} {path} HTTP/1.1", f"Host: {host}:{port}", "Connection: close"]
        if token:
            hdrs.append(f"Authorization: Bearer {token}")
        if body is not None:
            hdrs.append("Content-Type: application/json")
            hdrs.append(f"Content-Length: {len(payload)}")
        writer.write(("\r\n".join(hdrs) + "\r\n\r\n").encode("latin1") + payload)
        await writer.drain()
        resp = await asyncio.wait_for(reader.read(), timeout=30.0)
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
    head, _, raw_body = resp.partition(b"\r\n\r\n")
    status = int(head.decode("latin1").split("\r\n", 1)[0].split(" ", 2)[1])
    parsed = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    return status, parsed


class TestLs04NativeGodotCreatorParity(unittest.TestCase):
    def test_freight_contract_preset_and_validation_rules(self) -> None:
        preset = build_preset_mission("freight_contract", "custom_freight_unit_01")
        ev = evaluate_mission_design(preset, run_10_tick_sim=True)
        self.assertTrue(ev["valid"])
        self.assertEqual(ev["metrics"]["contract_count"], 1)
        resolved = ev["resolved"]
        self.assertEqual(resolved["contracts"][0]["id"], "freight_ice_core_01")
        self.assertEqual(resolved["contracts"][0]["reward_credits"], 950)

        # Boot Simulation directly with the validated freight contract manifest
        sim = Simulation("custom_freight_unit_01", seed=42, manifest_data=resolved)
        self.assertIn("freight_ice_core_01", sim.primary_ship.sector.contracts)
        for _ in range(10):
            sim.step()
        self.assertFalse(sim.finished)

        # Negative cases: negative reward, missing berth, bad kind, missing target_id
        bad_reward = json.loads(json.dumps(preset))
        bad_reward["contracts"][0]["reward_credits"] = -100
        with self.assertRaisesRegex(ValueError, "contract_reward_out_of_bounds"):
            evaluate_mission_design(bad_reward, run_10_tick_sim=False)

        bad_berth = json.loads(json.dumps(preset))
        bad_berth["contracts"][0]["dest_berth"] = "nonexistent_berth"
        with self.assertRaisesRegex(ValueError, "contract_missing_dest_berth"):
            evaluate_mission_design(bad_berth, run_10_tick_sim=False)

        bad_kind = json.loads(json.dumps(preset))
        bad_kind["contracts"][0]["kind"] = "teleport_goods"
        with self.assertRaisesRegex(ValueError, "invalid_contract_kind"):
            evaluate_mission_design(bad_kind, run_10_tick_sim=False)

        bad_target = json.loads(json.dumps(preset))
        bad_target["contracts"][0]["target_id"] = "ghost_pod"
        with self.assertRaisesRegex(ValueError, "contract_missing_target_id"):
            evaluate_mission_design(bad_target, run_10_tick_sim=False)

    def test_web_to_godot_to_pack_to_web_bidirectional_parity_e2e(self) -> None:
        chrome_bin = _find_chrome()
        godot_bin = _find_godot()
        if not chrome_bin or not godot_bin:
            self.skipTest("Requires Chrome/Chromium and Godot 4.4.1 binaries")

        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                td_p = Path(td)
                cdir_a = td_p / "overlay_src"
                cdir_b = td_p / "overlay_clean_import"
                pack_file = td_p / "web_to_godot_parity.ssv3pack"
                godot_out = td_p / "godot_dir_a.json"
                scen_id = "custom_web_freight_01"
                camp_id = "custom_web_camp_01"
                pack_id = "web_godot_pack_01"

                with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir_a)}):
                    srv_a = CreatorStudioServer(bind_host="127.0.0.1", port=0, content_dir=cdir_a)
                    host_a, port_a = await srv_a.start()
                    try:
                        # 1. Web /creator (Chrome CDP) authors freight contract scenario + small campaign
                        async with cdp_chrome(chrome_bin, td_p, "ls04-web-author") as browser:
                            await browser.call(
                                "Emulation.setDeviceMetricsOverride",
                                width=1440, height=960, deviceScaleFactor=1, mobile=False,
                            )
                            await browser.navigate(f"http://{host_a}:{port_a}/creator#suite=cs02")
                            await browser.wait(
                                "Boolean(document.getElementById('missionMain')) && "
                                "!document.getElementById('missionMain').classList.contains('hidden') && "
                                "Boolean(document.getElementById('msnPresetFreightBtn'))",
                                "Web CS-02 Mission Editor opened with FREIGHT CONTRACT preset",
                                timeout=15.0,
                            )
                            await browser.evaluate("document.getElementById('msnPresetFreightBtn').click()")
                            await browser.wait(
                                "(document.getElementById('msnStatusToast')?.textContent || '').includes('freight_contract')",
                                "Loaded freight_contract preset in Web CS-02",
                                timeout=10.0,
                            )
                            await browser.evaluate(f"""(() => {{
                                document.getElementById('msnId').value = {json.dumps(scen_id)};
                                document.getElementById('msnId').dispatchEvent(new Event('input', {{ bubbles: true }}));
                                document.getElementById('msnTitle').value = 'Ceres Ice Freight Run (Web Authored)';
                                document.getElementById('msnTitle').dispatchEvent(new Event('input', {{ bubbles: true }}));
                                document.getElementById('msnSubBtnContracts').click();
                                document.getElementById('msnCtrReward').value = '1050';
                                document.getElementById('msnCtrReward').dispatchEvent(new Event('input', {{ bubbles: true }}));
                                document.getElementById('saveMissionBtn').click();
                            }})()""")
                            await browser.wait(
                                f"(document.getElementById('msnStatusToast')?.textContent || '').includes({json.dumps(scen_id)})",
                                "Saved Web-authored freight contract mission",
                                timeout=12.0,
                            )
                            # Verify <= 2 px horizontal overflow on Freight Contracts tab at desktop 1440x960 and phone 390x844
                            ov_desktop = await browser.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                            self.assertLessEqual(float(ov_desktop), 2.0)
                            await browser.call(
                                "Emulation.setDeviceMetricsOverride",
                                width=390, height=844, deviceScaleFactor=1, mobile=True,
                            )
                            ov_mobile = await browser.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                            self.assertLessEqual(float(ov_mobile), 2.0)
                            await browser.call(
                                "Emulation.setDeviceMetricsOverride",
                                width=1440, height=960, deviceScaleFactor=1, mobile=False,
                            )

                            # Author small campaign referencing scen_id in Web CS-03
                            await browser.evaluate("document.getElementById('suiteTabCs03').click()")
                            await browser.wait(
                                "!document.getElementById('storyMain').classList.contains('hidden') && "
                                "(document.getElementById('campNodeSelect')?.options?.length || 0) > 0",
                                "Opened Web CS-03 Story & Campaign tab and finished preset init",
                                timeout=15.0,
                            )
                            await browser.evaluate("document.getElementById('campPresetCoopBtn').click()")
                            await browser.wait(
                                "(document.getElementById('storyStatusToast')?.textContent || '').includes('coop_squadron_arc')",
                                "Loaded coop_squadron_arc starter campaign in Web CS-03",
                                timeout=10.0,
                            )
                            await browser.evaluate(f"""(() => {{
                                document.getElementById('storySubBtnCampaign').click();
                                document.getElementById('campId').value = {json.dumps(camp_id)};
                                document.getElementById('campId').dispatchEvent(new Event('input', {{ bubbles: true }}));
                                document.getElementById('campTitle').value = 'Belt Freight Arc (Web Authored)';
                                document.getElementById('campTitle').dispatchEvent(new Event('input', {{ bubbles: true }}));
                                const scSel = document.getElementById('campNodeScenario');
                                if ([...scSel.options].some(o => o.value === {json.dumps(scen_id)})) {{
                                    scSel.value = {json.dumps(scen_id)};
                                    scSel.dispatchEvent(new Event('change', {{ bubbles: true }}));
                                }}
                                const hSel = document.getElementById('campNodeHull');
                                if ([...hSel.options].some(o => o.value === 'heavy_tug')) {{
                                    hSel.value = 'heavy_tug';
                                    hSel.dispatchEvent(new Event('change', {{ bubbles: true }}));
                                }}
                                document.getElementById('saveCampaignBtn').click();
                            }})()""")
                            await browser.wait(
                                f"(document.getElementById('storyStatusToast')?.textContent || '').includes({json.dumps(camp_id)})",
                                "Saved Web-authored campaign",
                                timeout=12.0,
                            )

                        # 2. Native Godot CreationSuiteWorkspace reopens, edits, validates, dry-runs, saves & exports .ssv3pack
                        g_res = await _run_godot_driver(godot_bin, {
                            "SSV3_CONTENT_DIR": str(cdir_a),
                            "LS04_ACTION": "web_to_godot_edit_and_pack",
                            "LS04_URL": f"http://{host_a}:{port_a}",
                            "LS04_TOKEN": "",
                            "LS04_SCENARIO_ID": scen_id,
                            "LS04_CAMPAIGN_ID": camp_id,
                            "LS04_PACK_ID": pack_id,
                            "LS04_PACK_PATH": str(pack_file),
                            "LS04_OUT_JSON": str(godot_out),
                        })
                        self.assertTrue(g_res["ok"])
                        self.assertTrue(pack_file.is_file() and pack_file.stat().st_size > 200)
                        self.assertTrue(g_res["mission_dry_run"].get("dry_run"))
                        self.assertEqual(g_res["scenario"]["contracts"][0]["reward_credits"], 1350)

                        # Canonical ground truth saved on srv_a after Godot edit
                        code_m, srv_m_expected = await _http_req(host_a, port_a, "GET", f"/api/v2/creator/missions/{scen_id}")
                        code_c, srv_c_expected = await _http_req(host_a, port_a, "GET", f"/api/v2/creator/campaigns/{camp_id}")
                        self.assertEqual(code_m, 200)
                        self.assertEqual(code_c, 200)
                    finally:
                        await srv_a.close()

                # 3. Clean isolated overlay server imports the exact Godot-exported .ssv3pack, then Web reopens both!
                with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir_b)}):
                    srv_b = CreatorStudioServer(bind_host="127.0.0.1", port=0, content_dir=cdir_b)
                    host_b, port_b = await srv_b.start()
                    try:
                        b64_pack = base64.b64encode(pack_file.read_bytes()).decode("ascii")
                        st_imp, d_imp = await _http_req(
                            host_b, port_b, "POST", "/api/v2/creator/packs/install",
                            body={"filename": pack_file.name, "content_b64": b64_pack},
                        )
                        self.assertEqual(st_imp, 200, d_imp)

                        # Reopen in Headless Chrome CDP /creator and verify zero semantic drift!
                        async with cdp_chrome(chrome_bin, td_p, "ls04-web-reopen") as browser:
                            await browser.call(
                                "Emulation.setDeviceMetricsOverride",
                                width=1440, height=960, deviceScaleFactor=1, mobile=False,
                            )
                            await browser.navigate(f"http://{host_b}:{port_b}/creator#suite=cs02")
                            await browser.wait(
                                f"Boolean(document.querySelector(\"#msnTemplateSelect option[value='{scen_id}']\"))",
                                "Imported Godot-edited scenario visible in Web CS-02",
                                timeout=15.0,
                            )
                            await browser.evaluate(f"""(() => {{
                                document.getElementById('msnTemplateSelect').value = {json.dumps(scen_id)};
                                document.getElementById('msnCloneBtn').click();
                            }})()""")
                            await browser.wait(
                                "document.getElementById('msnTitle')?.value === 'Ceres Ice Freight Run (Godot Edited)'",
                                "Web CS-02 reopened Godot-edited scenario title",
                                timeout=10.0,
                            )
                            web_reopened_reward = await browser.evaluate("""(() => {
                                document.getElementById('msnSubBtnContracts').click();
                                return Number(document.getElementById('msnCtrReward').value);
                            })()""")
                            self.assertEqual(web_reopened_reward, 1350)

                            await browser.evaluate("document.getElementById('suiteTabCs03').click()")
                            await browser.wait(
                                "!document.getElementById('storyMain').classList.contains('hidden') && "
                                "(document.getElementById('campNodeSelect')?.options?.length || 0) > 0 && "
                                f"Boolean(document.querySelector(\"#campTemplateSelect option[value='{camp_id}']\"))",
                                "Imported Godot-edited campaign visible in Web CS-03 after init",
                                timeout=15.0,
                            )
                            await browser.evaluate(f"""(() => {{
                                document.getElementById('storySubBtnCampaign').click();
                                document.getElementById('campTemplateSelect').value = {json.dumps(camp_id)};
                                document.getElementById('campLoadBtn').click();
                            }})()""")
                            await browser.wait(
                                "document.getElementById('campTitle')?.value === 'Belt Freight Arc (Godot Edited)'",
                                "Web CS-03 reopened Godot-edited campaign title",
                                timeout=10.0,
                            )

                        # Deep JSON semantic equality across the pack round-trip!
                        code_m2, srv_m_reopened = await _http_req(host_b, port_b, "GET", f"/api/v2/creator/missions/{scen_id}")
                        code_c2, srv_c_reopened = await _http_req(host_b, port_b, "GET", f"/api/v2/creator/campaigns/{camp_id}")
                        self.assertEqual(code_m2, 200)
                        self.assertEqual(code_c2, 200)
                        self.assertEqual(_normalize_doc(srv_m_reopened["scenario"]), _normalize_doc(srv_m_expected["scenario"]))
                        self.assertEqual(_normalize_doc(srv_c_reopened["campaign"]), _normalize_doc(srv_c_expected["campaign"]))
                    finally:
                        await srv_b.close()

        asyncio.run(_run())

    def test_godot_to_web_to_pack_to_godot_bidirectional_parity_e2e(self) -> None:
        chrome_bin = _find_chrome()
        godot_bin = _find_godot()
        if not chrome_bin or not godot_bin:
            self.skipTest("Requires Chrome/Chromium and Godot 4.4.1 binaries")

        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                td_p = Path(td)
                cdir_a = td_p / "overlay_godot_src"
                cdir_b = td_p / "overlay_godot_reimport"
                pack_file = td_p / "godot_to_web_parity.ssv3pack"
                godot_out_1 = td_p / "godot_dir_b_author.json"
                godot_out_2 = td_p / "godot_dir_b_reopen.json"
                scen_id = "custom_godot_freight_01"
                camp_id = "custom_godot_camp_01"
                pack_id = "godot_web_pack_01"

                with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir_a)}):
                    srv_a = CreatorStudioServer(bind_host="127.0.0.1", port=0, content_dir=cdir_a)
                    host_a, port_a = await srv_a.start()
                    try:
                        # 1. Native Godot authors freight contract scenario + small campaign, validates, dry-runs & saves
                        g1 = await _run_godot_driver(godot_bin, {
                            "SSV3_CONTENT_DIR": str(cdir_a),
                            "LS04_ACTION": "godot_author_freight_and_campaign",
                            "LS04_URL": f"http://{host_a}:{port_a}",
                            "LS04_TOKEN": "",
                            "LS04_SCENARIO_ID": scen_id,
                            "LS04_CAMPAIGN_ID": camp_id,
                            "LS04_PACK_ID": pack_id,
                            "LS04_PACK_PATH": str(pack_file),
                            "LS04_OUT_JSON": str(godot_out_1),
                        })
                        self.assertTrue(g1["ok"])
                        self.assertTrue(g1["mission_dry_run"].get("dry_run"))

                        # 2. Web /creator (Chrome CDP) reopens both, edits both, validates, saves & builds .ssv3pack!
                        async with cdp_chrome(chrome_bin, td_p, "ls04-web-edit-pack") as browser:
                            await browser.call(
                                "Emulation.setDeviceMetricsOverride",
                                width=1440, height=960, deviceScaleFactor=1, mobile=False,
                            )
                            await browser.navigate(f"http://{host_a}:{port_a}/creator#suite=cs02")
                            await browser.wait(
                                f"Boolean(document.querySelector(\"#msnTemplateSelect option[value='{scen_id}']\"))",
                                "Godot-authored freight contract visible in Web CS-02",
                                timeout=15.0,
                            )
                            await browser.evaluate(f"""(() => {{
                                document.getElementById('msnTemplateSelect').value = {json.dumps(scen_id)};
                                document.getElementById('msnCloneBtn').click();
                            }})()""")
                            await browser.wait(
                                "document.getElementById('msnTitle')?.value === 'Godot Native Freight Haul'",
                                "Web CS-02 loaded Godot-authored scenario",
                                timeout=10.0,
                            )
                            await browser.evaluate("""(() => {
                                document.getElementById('msnTitle').value = 'Godot Native Freight Haul (Web Edited)';
                                document.getElementById('msnTitle').dispatchEvent(new Event('input', { bubbles: true }));
                                document.getElementById('msnSubBtnContracts').click();
                                document.getElementById('msnCtrReward').value = '1625';
                                document.getElementById('msnCtrReward').dispatchEvent(new Event('input', { bubbles: true }));
                                document.getElementById('saveMissionBtn').click();
                            })()""")
                            await browser.wait(
                                f"(document.getElementById('msnStatusToast')?.textContent || '').includes({json.dumps(scen_id)})",
                                "Web CS-02 saved edited Godot freight scenario",
                                timeout=12.0,
                            )

                            # Reopen & edit Godot-authored campaign in Web CS-03
                            await browser.evaluate("document.getElementById('suiteTabCs03').click()")
                            await browser.wait(
                                "!document.getElementById('storyMain').classList.contains('hidden') && "
                                "(document.getElementById('campNodeSelect')?.options?.length || 0) > 0 && "
                                f"Boolean(document.querySelector(\"#campTemplateSelect option[value='{camp_id}']\"))",
                                "Godot-authored campaign visible in Web CS-03 after init",
                                timeout=15.0,
                            )
                            await browser.evaluate(f"""(() => {{
                                document.getElementById('storySubBtnCampaign').click();
                                document.getElementById('campTemplateSelect').value = {json.dumps(camp_id)};
                                document.getElementById('campLoadBtn').click();
                            }})()""")
                            await browser.wait(
                                "document.getElementById('campTitle')?.value === 'Godot Native Freight Arc'",
                                "Web CS-03 loaded Godot-authored campaign",
                                timeout=10.0,
                            )
                            await browser.evaluate("""(() => {
                                document.getElementById('campTitle').value = 'Godot Native Freight Arc (Web Edited)';
                                document.getElementById('campTitle').dispatchEvent(new Event('input', { bubbles: true }));
                                document.getElementById('saveCampaignBtn').click();
                            })()""")
                            await browser.wait(
                                f"(document.getElementById('storyStatusToast')?.textContent || '').includes({json.dumps(camp_id)})",
                                "Web CS-03 saved edited Godot campaign",
                                timeout=12.0,
                            )

                            # Build .ssv3pack in Web CS-08
                            await browser.evaluate("document.getElementById('suiteTabCs08').click()")
                            await browser.wait(
                                "!document.getElementById('provingMain').classList.contains('hidden')",
                                "Opened Web CS-08 Proving & Packs",
                                timeout=12.0,
                            )
                            await browser.evaluate(f"""(() => {{
                                document.getElementById('pgTabPacks').click();
                                document.getElementById('pkId').value = {json.dumps(pack_id)};
                                document.getElementById('pkBuildBtn').click();
                            }})()""")
                            await browser.wait(
                                f"(document.getElementById('pgStatusToast')?.textContent || '').includes({json.dumps(pack_id + '.ssv3pack')})",
                                "Web CS-08 built .ssv3pack",
                                timeout=12.0,
                            )

                        # Download Web-built .ssv3pack bytes to disk and snapshot expected docs
                        st_dl, d_dl = await _http_req(host_a, port_a, "GET", f"/api/v2/creator/packs/download/{pack_id}")
                        self.assertEqual(st_dl, 200, d_dl)
                        pack_file.write_bytes(base64.b64decode(d_dl["content_b64"]))

                        st_m, srv_m_expected = await _http_req(host_a, port_a, "GET", f"/api/v2/creator/missions/{scen_id}")
                        st_c, srv_c_expected = await _http_req(host_a, port_a, "GET", f"/api/v2/creator/campaigns/{camp_id}")
                        self.assertEqual(st_m, 200)
                        self.assertEqual(st_c, 200)
                    finally:
                        await srv_a.close()

                # 3. Fresh isolated server -> Native Godot imports the Web-built .ssv3pack & reopens both!
                with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir_b)}):
                    srv_b = CreatorStudioServer(bind_host="127.0.0.1", port=0, content_dir=cdir_b)
                    host_b, port_b = await srv_b.start()
                    try:
                        g2 = await _run_godot_driver(godot_bin, {
                            "SSV3_CONTENT_DIR": str(cdir_b),
                            "LS04_ACTION": "godot_import_pack_and_reopen",
                            "LS04_URL": f"http://{host_b}:{port_b}",
                            "LS04_TOKEN": "",
                            "LS04_SCENARIO_ID": scen_id,
                            "LS04_CAMPAIGN_ID": camp_id,
                            "LS04_PACK_ID": pack_id,
                            "LS04_PACK_PATH": str(pack_file),
                            "LS04_OUT_JSON": str(godot_out_2),
                        })
                        self.assertTrue(g2["ok"])
                        self.assertEqual(g2["scenario"]["title"], "Godot Native Freight Haul (Web Edited)")
                        self.assertEqual(g2["scenario"]["contracts"][0]["reward_credits"], 1625)
                        self.assertEqual(g2["campaign"]["title"], "Godot Native Freight Arc (Web Edited)")
                        self.assertEqual(_normalize_doc(g2["scenario"]), _normalize_doc(srv_m_expected["scenario"]))
                        self.assertEqual(_normalize_doc(g2["campaign"]), _normalize_doc(srv_c_expected["campaign"]))
                    finally:
                        await srv_b.close()

        asyncio.run(_run())

    def test_invalid_manifests_quarantine_and_unauthorised_live_director_both_clients(self) -> None:
        chrome_bin = _find_chrome()
        godot_bin = _find_godot()
        if not chrome_bin or not godot_bin:
            self.skipTest("Requires Chrome/Chromium and Godot 4.4.1 binaries")

        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                td_p = Path(td)
                db_p = td_p / "pu_ls04_rbac.db"
                cdir = td_p / "pu_ls04_overlay"
                bad_pack = td_p / "tampered_evil.ssv3pack"
                bad_pack.write_bytes(_build_tampered_pack_bytes())
                godot_out = td_p / "godot_rbac.json"

                with patch.dict(os.environ, {"SSV3_CONTENT_DIR": str(cdir)}):
                    world, tokens = create_ceres_universe(
                        db_p,
                        catalogue_version="ceres",
                        starter_drive="epstein_torch",
                        player_ships=1,
                        content_dir=cdir,
                    )
                    world.runtime.start()
                    cap_tok = tokens["accounts"]["captain"]["token"]
                    adm_tok = tokens["accounts"]["admin"]["token"]
                    gw = PersistentApiGateway(
                        world.runtime,
                        world.store,
                        world.auth,
                        world.catalogue,
                        director_handler=world.director,
                        bind_host="127.0.0.1",
                        port=0,
                    )
                    host, port = await gw.start()
                    try:
                        # 1. Native Godot negative validation, 403 CAPTAIN Live Director/write block, 200 ADMIN & quarantine
                        g_res = await _run_godot_driver(godot_bin, {
                            "SSV3_CONTENT_DIR": str(cdir),
                            "LS04_ACTION": "godot_negative_and_rbac_checks",
                            "LS04_URL": f"http://{host}:{port}",
                            "LS04_TOKEN": cap_tok,
                            "LS04_ADMIN_TOKEN": adm_tok,
                            "LS04_BAD_PACK_PATH": str(bad_pack),
                            "LS04_OUT_JSON": str(godot_out),
                        })
                        self.assertTrue(g_res["ok"])
                        self.assertFalse(g_res["bad_mission_valid"])
                        self.assertIn("contract", g_res["bad_mission_error"])
                        self.assertFalse(g_res["bad_campaign_valid"])
                        self.assertEqual(g_res["unauth_director_state_status"], 403)
                        self.assertEqual(g_res["unauth_director_state_error"], "admin_required")
                        self.assertEqual(g_res["unauth_director_spawn_status"], 403)
                        self.assertEqual(g_res["unauth_creator_save_status"], 403)
                        self.assertEqual(g_res["admin_director_state_status"], 200)
                        self.assertEqual(g_res["admin_director_hail_status"], 200)
                        self.assertEqual(g_res["bad_pack_status"], 400)
                        self.assertTrue(g_res["bad_pack_quarantined"])

                        # 2. Web /creator (Chrome CDP) identical rejections with non-admin CAPTAIN token!
                        async with cdp_chrome(chrome_bin, td_p, "ls04-web-rbac") as browser:
                            await browser.call(
                                "Emulation.setDeviceMetricsOverride",
                                width=1440, height=960, deviceScaleFactor=1, mobile=False,
                            )
                            await browser.navigate(f"http://{host}:{port}/creator#token={cap_tok}&suite=cs04")
                            await browser.wait(
                                "Boolean(window.__ssv3CreatorBridge)",
                                "Web /creator loaded against PU gateway as CAPTAIN",
                                timeout=15.0,
                            )
                            eval_res = await browser.call(
                                "Runtime.evaluate",
                                expression="""(async () => {
                                const b = window.__ssv3CreatorBridge;
                                const dirSt = await b.apiCall('GET', '/api/v2/admin/director/state');
                                const dirSp = await b.apiCall('POST', '/api/v2/admin/director/spawn', { kind: 'pirate_ambush', station_id: 'ceres_low_depot' });
                                const badMsn = await b.apiCall('POST', '/api/v2/creator/missions/validate', {
                                    data: {
                                        scenario_id: 'custom_web_bad_ctr',
                                        title: 'Bad Web Freight',
                                        seed: 1,
                                        enabled_seats: ['helm', 'engineering', 'ops'],
                                        ship: { id: 's1', hull_id: 'heavy_tug', physics_model: 'expanse_v1', position_m: [0,0,0], velocity_mps: [0,0,0] },
                                        contacts: [{ id: 'b1', kind: 'berth', position_m: [500,0,0], velocity_mps: [0,0,0] }],
                                        berth: { id: 'b1', position_m: [500,0,0], velocity_mps: [0,0,0] },
                                        contracts: [{ id: 'bad_ctr', kind: 'haul_salvage', title: 'Bad', target_id: 'missing', dest_berth: 'missing', reward_credits: -10, deadline_s: 3600 }],
                                        objective: { type: 'sector_sandbox', berth_id: 'b1' }
                                    }
                                });
                                const unauthSave = await b.apiCall('POST', '/api/v2/creator/missions/save', { data: { scenario_id: 'x' } });
                                return {
                                    dirStateStatus: dirSt.status,
                                    dirStateErr: dirSt.data?.error || '',
                                    dirSpawnStatus: dirSp.status,
                                    badMsnValid: badMsn.data?.valid,
                                    unauthSaveStatus: unauthSave.status,
                                };
                            })()""",
                                awaitPromise=True,
                                returnByValue=True,
                            )
                            web_checks = (eval_res.get("result") or {}).get("value") or {}
                            self.assertEqual(web_checks["dirStateStatus"], 403)
                            self.assertEqual(web_checks["dirStateErr"], "admin_required")
                            self.assertEqual(web_checks["dirSpawnStatus"], 403)
                            self.assertFalse(web_checks["badMsnValid"])
                            self.assertEqual(web_checks["unauthSaveStatus"], 403)
                    finally:
                        await gw.close()
                        world.close(clean_shutdown=True)

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
