"""LS-01 Readable Bridge & Trade Panels (ADR-104) verification suite:
- Unified 6-part authoritative freight contract cards (Actual vs Est. pay/costs & ship hold limits).
- Authoritative pilot_summary (situation, attention, next_action, next_burn, required_berth, cargo_deadline) over REST & Wire v4.
- Web Cockpit & /universe readability across Desktop (1440x960, 1920x1080) and Phone (390x844, 320x640) at 100% & 145% scale + HIGH_CONTRAST,
  full-panel modes (SPLIT | PLANNER | MARKET), <details> progressive disclosure, keyboard :focus-visible, and zero overflow/cut-off controls.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from flight_lab.api_gateway import ShipApiGateway
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.universe import (
    NS_PER_SECOND,
    PersistentApiGateway,
    create_ceres_universe,
    create_sol_universe,
)
from flight_lab.universe.wire_v4 import MAX_WIRE_V4_FRAME_BYTES, fit_v4_frame_budget
from flight_lab.wire import VERSION_V3

ROOT = Path(__file__).resolve().parents[1]


def _http_json(
    url: str,
    *,
    token: str | None = None,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = Request(url, data=data, method=method, headers=headers)
    try:
        with urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


class LS01ReadableBridgeAndTradeTests(unittest.TestCase):
    def test_html_entries_declare_os_text_scale_meta_without_root_px_lock(self) -> None:
        html_dir = ROOT / "web_cockpit"
        expected_pages = [
            "index.html",
            "helm.html",
            "engineering.html",
            "ops.html",
            "command.html",
            "tactical.html",
            "term.html",
            "studio.html",
            "creator.html",
            "universe.html",
        ]
        for page in expected_pages:
            txt = (html_dir / page).read_text(encoding="utf-8")
            self.assertIn('<meta name="text-scale" content="scale">', txt, f"Missing meta text-scale in {page}")

        css_txt = (html_dir / "css" / "expanse.css").read_text(encoding="utf-8")
        self.assertIn("@media (prefers-contrast: more)", css_txt)
        self.assertIn("@media (forced-colors: active)", css_txt)
        self.assertIn("details.expanse-details", css_txt)

    def test_contract_card_six_sections_actual_vs_estimate_and_hold_limits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            # 1. Ceres contracts: water outbound + parts/rations & hold limit warning when hold fills up
            world, _tokens = create_ceres_universe(tmp_p / "ls01_ceres.sqlite")
            try:
                ctrs = world.trade.list_contracts(ship_id="hesper_01")
                self.assertGreaterEqual(len(ctrs), 2)
                water = next(c for c in ctrs if c["contract_id"] == "ctr_ceres_water_01")
                self.assertIn("card", water)
                card = water["card"]
                for key in ("cargo", "job_reason", "route", "delivery_window", "financials", "limits"):
                    self.assertIn(key, card, f"Missing contract card section {key}")

                self.assertIn("Water Ice", card["cargo"]["commodity_name"])
                self.assertEqual(card["cargo"]["unit"], "kg")
                self.assertTrue(len(card["job_reason"]) > 15)
                self.assertEqual(card["route"]["source_station_name"], "Ceres Low Depot")
                self.assertEqual(card["route"]["dest_station_name"], "Ceres High Depot")
                self.assertNotIn("_", card["route"]["source_berth_name"])
                self.assertNotIn("_", card["route"]["dest_berth_name"])
                self.assertTrue(card["financials"]["gross_is_actual"])
                self.assertTrue(card["financials"]["costs_are_estimates"])
                self.assertAlmostEqual(card["financials"]["gross_reward_cr"], float(water["reward_cr"]), places=2)
                self.assertGreater(card["financials"]["estimated_fuel_kg"], 0.0)
                self.assertLess(card["financials"]["estimated_net_pay_cr"], card["financials"]["gross_reward_cr"])
                self.assertTrue(card["limits"]["fits_ship_hold"])
                self.assertEqual(card["limits"]["limit_warnings"], [])

                # Fill 1,750 kg of the 2,000 kg hold so a 450 kg contract exceeds remaining free hold (250 kg)
                buy = world.trade.execute_trade(
                    ship_id="hesper_01",
                    principal_id="acc_captain",
                    action="buy",
                    commodity_id="water_ice_kg",
                    amount_kg=1750.0,
                    immediate=True,
                    command_id="ls01_fill_hold",
                )
                self.assertTrue(buy["ok"], buy)
                over_card = world.trade.list_contracts(ship_id="hesper_01")
                water_over = next(c for c in over_card if c["contract_id"] == "ctr_ceres_water_01")["card"]
                self.assertFalse(water_over["limits"]["fits_ship_hold"])
                self.assertAlmostEqual(water_over["limits"]["ship_free_hold_kg"], 250.0, places=1)
                self.assertTrue(any("hold short" in w.lower() or "free" in w.lower() for w in water_over["limits"]["limit_warnings"]))
            finally:
                world.close(clean_shutdown=True)

            # 2. Full Sol System catalogue: verify Saturn Enceladus -> Titan ice contract card & job reason
            sol_world, _sol_tokens = create_sol_universe(tmp_p / "ls01_sol.sqlite")
            try:
                sol_ctrs = sol_world.trade.list_contracts(ship_id="hesper_01")
                saturn_ice = next(
                    (
                        c for c in sol_ctrs
                        if "saturn" in str(c.get("source_station_id", "")) or "enceladus" in str(c.get("source_station_id", ""))
                    ),
                    None,
                )
                self.assertIsNotNone(saturn_ice, "Expected Saturn regional freight contract in Sol universe")
                scard = saturn_ice["card"]
                self.assertTrue(scard["financials"]["gross_is_actual"])
                self.assertTrue(scard["financials"]["costs_are_estimates"])
                self.assertTrue(len(scard["job_reason"]) > 12)
                self.assertNotIn("_", scard["route"]["source_station_name"])
                self.assertNotIn("_", scard["route"]["dest_station_name"])
            finally:
                sol_world.close(clean_shutdown=True)

    def test_gateway_pilot_summary_and_wire_v4_budget(self) -> None:
        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                world, tokens = create_ceres_universe(Path(tmp) / "ls01_gw.sqlite")
                world.runtime.start()
                cap_tok = tokens["accounts"]["captain"]["token"]
                gw = PersistentApiGateway(
                    world.runtime,
                    world.store,
                    world.auth,
                    world.catalogue,
                    port=0,
                    recovery_mgr=world.recovery,
                    planner_handler=world.autonomy.request_transfer_plans,
                    autonomy_handler=world.autonomy,
                    service_handler=world.services,
                    comms_handler=world.comms,
                )
                host, port = await gw.start()
                base = f"http://{host}:{port}"
                try:
                    st_code, st = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/state", token=cap_tok
                    )
                    self.assertEqual(st_code, 200)
                    ps = st.get("pilot_summary", {})
                    for k in ("situation", "attention_level", "attention", "next_action", "next_burn", "required_berth", "cargo_deadline"):
                        self.assertIn(k, ps)
                    self.assertEqual(ps["attention_level"], "OK")
                    self.assertIn("Ceres Low Depot", ps["situation"])

                    # Accept a contract -> pilot_summary required_berth & cargo_deadline update automatically!
                    acc_code, acc = await asyncio.to_thread(
                        _http_json,
                        f"{base}/api/v2/contracts/ctr_ceres_water_01/accept",
                        token=cap_tok,
                        method="POST",
                        payload={"ship_id": "hesper_01", "command_id": "ls01_acc_1"},
                    )
                    self.assertEqual(acc_code, 200, acc)

                    ctrs_code, ctrs_res = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/contracts?ship_id=hesper_01", token=cap_tok
                    )
                    self.assertEqual(ctrs_code, 200)
                    c0 = next(c for c in ctrs_res["contracts"] if c["contract_id"] == "ctr_ceres_water_01")
                    self.assertIn("card", c0)

                    st2_code, st2 = await asyncio.to_thread(
                        _http_json, f"{base}/api/v2/ships/hesper_01/state", token=cap_tok
                    )
                    self.assertEqual(st2_code, 200)
                    ps2 = st2["pilot_summary"]
                    self.assertTrue(ps2["cargo_deadline"]["has_active_contract"])
                    self.assertIn("PICKUP", ps2["required_berth"]["role"])
                    self.assertIn("LOAD", ps2["next_action"].upper())

                    # Fit Wire v=4 frame budget and confirm pilot_summary stays intact within 16 KiB
                    fitted = fit_v4_frame_budget({"v": 4, "type": "keyframe", "state": st2})
                    raw_bytes = len(json.dumps(fitted, separators=(",", ":")).encode("utf-8"))
                    self.assertLessEqual(raw_bytes, MAX_WIRE_V4_FRAME_BYTES)
                    self.assertFalse(fitted["state"].get("bridge_view_truncated", False))
                    self.assertIn("pilot_summary", fitted["state"])
                finally:
                    await gw.close()
                    world.close(clean_shutdown=True)

        asyncio.run(_scenario())

    def test_web_universe_and_bridge_readability_desktop_and_phone_cdp(self) -> None:
        chrome_bin = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.assertIsNotNone(chrome_bin, "Headless Chrome/Chromium binary is required for LS-01 Web E2E checks")
        from tools.tactical_browser_smoke import chrome as cdp_chrome

        async def _scenario() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_p = Path(tmp)
                # Part A: Persistent Universe (/universe) across Desktop (1440x960, 1920x1080) & Phone (390x844, 320x640)
                world, tokens = create_ceres_universe(tmp_p / "ls01_web.sqlite")
                world.runtime.start()
                # Add a stress long-title freight contract to verify wrapping without horizontal overflow
                long_ctr = world.trade.contracts["ctr_ceres_parts_02"]
                long_ctr.title = (
                    "Priority Deep-Space Machine Parts Resupply for Ceres High Orbital Ring Collar Maintenance Shift Alpha-Seven"
                )
                cap_tok = tokens["accounts"]["captain"]["token"]
                adm_tok = tokens["accounts"]["admin"]["token"]
                gw = PersistentApiGateway(
                    world.runtime,
                    world.store,
                    world.auth,
                    world.catalogue,
                    port=0,
                    recovery_mgr=world.recovery,
                    planner_handler=world.autonomy.request_transfer_plans,
                    autonomy_handler=world.autonomy,
                    service_handler=world.services,
                    comms_handler=world.comms,
                )
                host, port = await gw.start()
                pu_base = f"http://{host}:{port}"

                # Part B: FlightServer + ShipApiGateway for /helm, /engineering, /ops, /command
                sim = Simulation("encounter_01", seed=42, solo_mode=False)
                fserver = FlightServer(sim, 0, bind_host="127.0.0.1", wire_version=VERSION_V3)
                fserver.__enter__()
                fworker = threading.Thread(target=fserver.run, daemon=True)
                fworker.start()
                sgw = ShipApiGateway("127.0.0.1", fserver.address[1], web_bind="127.0.0.1", web_port=0)
                _, sgw_port = await sgw.start()
                ship_id = sim.primary_ship_id
                pin_rec = sgw.registry.create_pin(
                    label="ls01-bridge",
                    ships=[ship_id],
                    scopes=["seat:helm", "seat:engineering", "seat:ops", "seat:command"],
                    ttl_s=300,
                )
                bridge_base = f"http://127.0.0.1:{sgw_port}"

                try:
                    async with cdp_chrome(chrome_bin, tmp_p, "ls01-web") as br:
                        await br.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                        await br.navigate(
                            f"{pu_base}/universe#token={cap_tok}&admin_token={adm_tok}&ship=hesper_01&palette=HIGH_CONTRAST&scale=1"
                        )
                        await br.wait(
                            "(() => document.getElementById('puSitText')?.textContent?.includes('Ceres Low Depot'))()",
                            "PU pilot summary bar loaded live situation",
                            timeout=10,
                        )
                        await br.wait(
                            "(() => document.querySelectorAll('#puContractCard .contract-card-row').length === 6)()",
                            "PU 6-part unified contract card rendered",
                            timeout=10,
                        )

                        # Verify meta text-scale, palette=HIGH_CONTRAST, ACTUAL vs EST tags, and 1.0x -> 1.45x font growth
                        base_metrics = await br.evaluate(
                            """(() => {
                              const bodyPx = parseFloat(getComputedStyle(document.body).fontSize);
                              const htmlInline = document.documentElement.style.fontSize;
                              const cardText = document.getElementById('puContractCard')?.innerText || '';
                              const barText = document.getElementById('puPilotSummaryBar')?.innerText || '';
                              return {
                                meta: document.querySelector('meta[name="text-scale"]')?.content,
                                palette: document.documentElement.dataset.palette,
                                bodyPx,
                                htmlInline,
                                hasActual: cardText.includes('ACTUAL') && barText.includes('ACTUAL'),
                                hasEst: cardText.includes('EST.'),
                                cueBerth: document.getElementById('puCueBerth')?.innerText || '',
                                cueDeadline: document.getElementById('puCueDeadline')?.innerText || '',
                              };
                            })()"""
                        )
                        self.assertEqual(base_metrics["meta"], "scale")
                        self.assertEqual(base_metrics["palette"], "HIGH_CONTRAST")
                        self.assertEqual(base_metrics["htmlInline"], "")
                        self.assertTrue(base_metrics["hasActual"])
                        self.assertTrue(base_metrics["hasEst"])
                        self.assertGreater(len(base_metrics["cueBerth"]), 5)
                        self.assertGreater(len(base_metrics["cueDeadline"]), 5)

                        # Select long-title contract & click SET ROUTE
                        await br.evaluate(
                            """(() => {
                              const sel = document.getElementById('puContractSelect');
                              sel.value = 'ctr_ceres_parts_02';
                              sel.dispatchEvent(new Event('change', {bubbles: true}));
                            })()"""
                        )
                        await br.wait(
                            "(() => document.getElementById('puContractCard')?.innerText?.includes('Alpha-Seven'))()",
                            "Long contract title rendered in contract card",
                        )
                        await br.button("SET ROUTE")

                        # Exercise Full-Panel Modes: FULL MARKET & FREIGHT -> FULL ROUTE PLANNER -> SPLIT BRIDGE
                        await br.button("FULL MARKET & FREIGHT")
                        mkt_vis = await br.evaluate(
                            """(() => ({
                              mode: document.getElementById('puWorkspaceGrid')?.dataset.puView,
                              mapHidden: getComputedStyle(document.querySelector('[data-pu-slot="map"]')).display === 'none',
                              plannerHidden: getComputedStyle(document.querySelector('[data-pu-slot="planner"]')).display === 'none',
                              marketShown: getComputedStyle(document.querySelector('[data-pu-slot="market"]')).display !== 'none',
                            }))()"""
                        )
                        self.assertEqual(mkt_vis["mode"], "market")
                        self.assertTrue(mkt_vis["mapHidden"] and mkt_vis["plannerHidden"] and mkt_vis["marketShown"])

                        await br.button("FULL ROUTE PLANNER")
                        pln_vis = await br.evaluate(
                            """(() => ({
                              mode: document.getElementById('puWorkspaceGrid')?.dataset.puView,
                              mapShown: getComputedStyle(document.querySelector('[data-pu-slot="map"]')).display !== 'none',
                              plannerShown: getComputedStyle(document.querySelector('[data-pu-slot="planner"]')).display !== 'none',
                              marketHidden: getComputedStyle(document.querySelector('[data-pu-slot="market"]')).display === 'none',
                            }))()"""
                        )
                        self.assertEqual(pln_vis["mode"], "planner")
                        self.assertTrue(pln_vis["mapShown"] and pln_vis["plannerShown"] and pln_vis["marketHidden"])

                        await br.button("SPLIT BRIDGE")

                        # Exercise <details> progressive disclosure & sequential Tab :focus-visible outline
                        det_toggled = await br.evaluate(
                            """(() => {
                              const det = document.querySelector('details.expanse-details');
                              const wasOpen = det.open;
                              det.querySelector('summary').click();
                              return !wasOpen && det.open;
                            })()"""
                        )
                        self.assertTrue(det_toggled)

                        await br.evaluate("document.getElementById('puModeSplitBtn').focus()")
                        await br.call("Input.dispatchKeyEvent", type="keyDown", key="Tab", code="Tab", windowsVirtualKeyCode=9)
                        await br.call("Input.dispatchKeyEvent", type="keyUp", key="Tab", code="Tab", windowsVirtualKeyCode=9)
                        focus_info = await br.evaluate(
                            """(() => {
                              const el = document.activeElement;
                              const cs = el ? getComputedStyle(el) : null;
                              return {
                                tag: el?.tagName || '',
                                matchesFocusVisible: Boolean(el?.matches(':focus-visible')),
                                outlineWidth: parseFloat(cs?.outlineWidth || '0'),
                              };
                            })()"""
                        )
                        self.assertTrue(focus_info["matchesFocusVisible"], focus_info)
                        self.assertGreaterEqual(focus_info["outlineWidth"], 2.0)

                        # Switch to 145% text scale via dropdown and verify across Desktop & Phone viewports
                        await br.evaluate(
                            """(() => {
                              const sel = document.getElementById('puTextScaleSelect');
                              sel.value = '1.45';
                              sel.dispatchEvent(new Event('change', {bubbles: true}));
                            })()"""
                        )
                        scaled_px = await br.evaluate("parseFloat(getComputedStyle(document.body).fontSize)")
                        self.assertGreater(scaled_px, base_metrics["bodyPx"] * 1.35)

                        for vw, vh, is_mobile in [(1440, 960, False), (1920, 1080, False), (390, 844, True), (320, 640, True)]:
                            await br.call(
                                "Emulation.setDeviceMetricsOverride",
                                width=vw,
                                height=vh,
                                deviceScaleFactor=2 if is_mobile else 1,
                                mobile=is_mobile,
                            )
                            await asyncio.sleep(0.08)
                            fit = await br.evaluate(
                                """(() => {
                                  const docOverflow = document.documentElement.scrollWidth - window.innerWidth;
                                  const card = document.getElementById('puContractCard');
                                  const cardOverflow = card ? (card.scrollWidth - card.clientWidth) : 0;
                                  const badBtns = [...document.querySelectorAll('button, select')].filter((el) => {
                                    if (!el.getClientRects().length) return false;
                                    const r = el.getBoundingClientRect();
                                    return r.right > window.innerWidth + 3 || r.height < 34;
                                  }).map((el) => el.id || el.textContent.trim().slice(0, 20));
                                  return { docOverflow, cardOverflow, badBtns };
                                })()"""
                            )
                            self.assertLessEqual(fit["docOverflow"], 2, f"/universe overflow at {vw}x{vh}@145%: {fit}")
                            self.assertLessEqual(fit["cardOverflow"], 2, f"Contract card overflow at {vw}x{vh}@145%: {fit}")
                            self.assertEqual(fit["badBtns"], [], f"Cut-off or undersized controls at {vw}x{vh}@145%: {fit}")

                        # Part B: Verify Bridge Station pages (/helm, /engineering, /ops, /command) at 145% HIGH_CONTRAST across Desktop & Phone
                        for route_idx, route in enumerate(["/helm", "/engineering", "/ops", "/command"]):
                            await br.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                            url = f"{bridge_base}{route}?pin={pin_rec.pin}&ship={ship_id}" if route_idx == 0 else f"{bridge_base}{route}"
                            await br.navigate(url)
                            await br.wait(
                                "(() => document.querySelector('#topbar')?.textContent?.includes('LIVE'))()",
                                f"{route} connected LIVE",
                                timeout=10,
                            )
                            if route_idx == 0:
                                await br.evaluate(
                                    """(() => {
                                      localStorage.setItem('ssv3_palette', 'HIGH_CONTRAST');
                                      localStorage.setItem('ssv3_text_scale', '1.45');
                                    })()"""
                                )
                                await br.navigate(f"{bridge_base}{route}")
                                await br.wait(
                                    "(() => document.querySelector('#topbar')?.textContent?.includes('LIVE'))()",
                                    f"{route} reloaded with persistent scale & palette",
                                    timeout=10,
                                )

                            station_info = await br.evaluate(
                                """(() => ({
                                  palette: document.documentElement.dataset.palette,
                                  uiScale: getComputedStyle(document.documentElement).getPropertyValue('--ui-scale').trim(),
                                  detailsCount: document.querySelectorAll('details.expanse-details').length,
                                  hasActualOrEst: /\\[ACTUAL\\]|\\[EST\\.\\]/.test(document.body.innerText),
                                  docOverflowDesk: document.documentElement.scrollWidth - window.innerWidth,
                                  badBtnsDesk: [...document.querySelectorAll('button, select')].filter((el) => {
                                    if (!el.getClientRects().length) return false;
                                    const r = el.getBoundingClientRect();
                                    return r.right > window.innerWidth + 3 || r.height < 34;
                                  }).map((el) => el.id || el.textContent.trim().slice(0, 20)),
                                }))()"""
                            )
                            self.assertEqual(station_info["palette"], "HIGH_CONTRAST", f"{route} lost persistent palette")
                            self.assertEqual(station_info["uiScale"], "1.45", f"{route} lost persistent 1.45 text scale")
                            self.assertGreaterEqual(station_info["detailsCount"], 1, f"{route} missing progressive <details>")
                            self.assertTrue(station_info["hasActualOrEst"], f"{route} missing [ACTUAL]/[EST.] distinction")
                            self.assertLessEqual(station_info["docOverflowDesk"], 2, f"{route} desktop overflow: {station_info}")
                            self.assertEqual(station_info["badBtnsDesk"], [], f"{route} desktop cut-off/undersized controls: {station_info}")

                            # Check phone viewport (390x844) at 145% scale
                            await br.call("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=2, mobile=True)
                            await asyncio.sleep(0.08)
                            phone_info = await br.evaluate(
                                """(() => ({
                                  overflow: document.documentElement.scrollWidth - window.innerWidth,
                                  badBtns: [...document.querySelectorAll('button, select')].filter((el) => {
                                    if (!el.getClientRects().length) return false;
                                    const r = el.getBoundingClientRect();
                                    return r.right > window.innerWidth + 3 || r.height < 34;
                                  }).map((el) => el.id || el.textContent.trim().slice(0, 20)),
                                }))()"""
                            )
                            self.assertLessEqual(phone_info["overflow"], 2, f"{route} phone 390x844@145% overflow: {phone_info}")
                            self.assertEqual(phone_info["badBtns"], [], f"{route} phone 390x844@145% cut-off/undersized controls: {phone_info}")

                        self.assertEqual(br.errors, [], f"Browser console/page errors: {br.errors}")
                finally:
                    await sgw.close()
                    fserver.stop()
                    fworker.join(timeout=3)
                    fserver.__exit__(None, None, None)
                    await gw.close()
                    world.close(clean_shutdown=True)

        asyncio.run(_scenario())


if __name__ == "__main__":
    unittest.main()
