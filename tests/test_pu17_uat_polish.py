"""PU-17 UAT Polish Tests: 16x shared clock rate, dynamic real/sim ETA & zero-underscore Web /universe UI."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from urllib import request as urlreq

from flight_lab.universe.ceres_world import create_ceres_universe
from flight_lab.universe.clock import DEFAULT_ALLOWED_RATES, NS_PER_SECOND
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.runtime import UniverseRuntime

CHROME_BIN = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser") or ""


def _http_json(url: str, *, method: str = "GET", token: str = "", payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urlreq.Request(url, data=data, headers=headers, method=method)
    with urlreq.urlopen(req, timeout=8.0) as resp:
        return int(resp.status), json.loads(resp.read().decode("utf-8"))


class PU17UatPolishTests(unittest.TestCase):
    def test_clock_16x_rate_and_manual_auto_downgrade(self) -> None:
        self.assertIn((16, 1), DEFAULT_ALLOWED_RATES)
        mono = [1_000_000_000]
        rt = UniverseRuntime.create("u-16x", seed=17, monotonic_ns_fn=lambda: mono[0])
        rt.grant_admin("admin1")
        rt.spawn_ship("hesper_01", "lab_courier", owner_account_id="pilot1")
        rt.start()

        ack16 = rt.set_shared_rate(16, 1, principal_id="admin1", reason="uat_fast_transit")
        self.assertEqual(ack16["status"], "accepted")
        self.assertEqual(rt.clock.rate_num, 16)
        self.assertEqual(rt.clock.effective_rate, 16.0)

        # 0.25 s wall at 16x -> 4.0 s logical sim time (240 ticks)
        mono[0] += 250_000_000
        self.assertEqual(rt.clock.target_sim_time_ns(), 4 * NS_PER_SECOND)

        # Manual helm claim auto-downgrades 16x -> 1x safely
        claim = rt.dispatch({"type": "claim", "principal_id": "pilot1", "ship_id": "hesper_01", "seat": "helm"})
        self.assertEqual(claim["status"], "accepted")
        self.assertEqual(rt.clock.effective_rate, 1.0)

    def test_web_universe_16x_dynamic_eta_and_clean_labels(self) -> None:
        from tools.tactical_browser_smoke import chrome as cdp_chrome

        async def _scenario() -> None:
            with tempfile.TemporaryDirectory(prefix="pu17_web_") as td:
                db_path = Path(td) / "pu17.db"
                world, creds = create_ceres_universe(db_path, seed=1717)
                world.runtime.start()
                adm_tok = creds["accounts"]["admin"]["token"]
                cap_tok = creds["accounts"]["captain"]["token"]
                cap_id = creds["accounts"]["captain"]["account_id"]

                cands = world.autonomy.request_transfer_plans(
                    ship_id="hesper_01",
                    principal_id=cap_id,
                    request={
                        "dest_station_id": "ceres_high_depot",
                        "dest_berth_id": "berth_alpha",
                    },
                )
                self.assertTrue(cands.get("candidates"))
                chosen = cands["candidates"][0]
                app = world.autonomy.approve_plan(
                    chosen["plan_id"],
                    cap_id,
                    {
                        "candidate_hash": chosen["candidate_hash"],
                        "allow_offline": True,
                    },
                )
                self.assertTrue(app.get("ok"), app)

                gw = PersistentApiGateway(
                    world.runtime,
                    world.store,
                    world.auth,
                    world.catalogue,
                    bind_host="127.0.0.1",
                    port=0,
                    planner_handler=world.autonomy.request_transfer_plans,
                    autonomy_handler=world.autonomy,
                    service_handler=world.services,
                    comms_handler=world.comms,
                    logistics_handler=world.logistics,
                )
                _, port = await gw.start()
                base_url = f"http://127.0.0.1:{port}"
                try:
                    # Verify REST /api/v2/admin/clock accepts 16x directly
                    st16, d16 = await asyncio.to_thread(
                        _http_json,
                        f"{base_url}/api/v2/admin/clock",
                        method="POST",
                        token=adm_tok,
                        payload={"action": "resume", "rate_num": 16, "rate_den": 1},
                    )
                    self.assertEqual(st16, 200)
                    self.assertEqual(d16["clock"]["rate"]["num"], 16)

                    # Set to 8x before browser opens
                    st8, _ = await asyncio.to_thread(
                        _http_json,
                        f"{base_url}/api/v2/admin/clock",
                        method="POST",
                        token=adm_tok,
                        payload={"action": "resume", "rate_num": 8, "rate_den": 1},
                    )
                    self.assertEqual(st8, 200)

                    self.assertTrue(CHROME_BIN, "Chrome/Chromium binary required for PU-17 web UAT test")
                    async with cdp_chrome(CHROME_BIN, Path(td), "pu17-web") as browser:
                        await browser.call(
                            "Emulation.setDeviceMetricsOverride",
                            width=1440,
                            height=960,
                            deviceScaleFactor=1,
                            mobile=False,
                        )
                        await browser.navigate(f"{base_url}/universe#token={cap_tok}&admin_token={adm_tok}&ship=hesper_01")
                        await browser.wait(
                            "(document.getElementById('puAbsenceStats')?.textContent || '').includes('@ 8x') && "
                            "(document.getElementById('puAbsenceStats')?.textContent || '').includes('real (')",
                            "8x dynamic real/sim ETA in Web /universe",
                            timeout=12.0,
                        )

                        # Switch to 1x -> ETA immediately shifts dynamically to plain sim/wall time without @ 8x
                        await browser.evaluate("document.querySelector('[data-rate=\"1\"]').click()")
                        await browser.wait(
                            "(document.getElementById('puAbsenceStats')?.textContent || '').includes('ETA ') && "
                            "!(document.getElementById('puAbsenceStats')?.textContent || '').includes('@ 8x') && "
                            "!(document.getElementById('puAbsenceStats')?.textContent || '').includes('real (')",
                            "1x dynamic ETA shift in Web /universe",
                            timeout=8.0,
                        )

                        # Switch to 16x -> ETA immediately halves and displays @ 16x
                        await browser.evaluate("document.querySelector('[data-rate=\"16\"]').click()")
                        await browser.wait(
                            "(document.getElementById('puAbsenceStats')?.textContent || '').includes('@ 16x') && "
                            "(document.getElementById('puAbsenceStats')?.textContent || '').includes('real (')",
                            "16x dynamic real/sim ETA in Web /universe",
                            timeout=8.0,
                        )

                        # Verify clean human-readable labels (zero raw underscores in berth, dock, ship, headline, frame)
                        ui_check = await browser.evaluate(
                            """(() => ({
                                berth: document.getElementById('puBerthSelect')?.selectedOptions?.[0]?.textContent || '',
                                dock: document.getElementById('puDockPill')?.textContent || '',
                                ship: document.getElementById('puShipPill')?.textContent || '',
                                headline: document.getElementById('puAbsenceHeadline')?.textContent || '',
                                frame: document.getElementById('puFramePill')?.textContent || '',
                            }))()"""
                        )
                        self.assertIsInstance(ui_check, dict)
                        for field, val in ui_check.items():
                            self.assertNotIn("_", str(val), f"Found raw underscore in web UI {field}: {val!r}")
                        self.assertEqual(ui_check["berth"], "Berth Alpha")
                        self.assertEqual(len(browser.errors), 0, browser.errors)
                finally:
                    await gw.close()
                    world.close(clean_shutdown=True)

        asyncio.run(_scenario())


if __name__ == "__main__":
    unittest.main()
