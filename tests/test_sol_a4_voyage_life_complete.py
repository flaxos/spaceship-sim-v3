"""A4 Completion Proofs: Destination advice, service bookings (zero offline spend), coast updates, grouped notices, quiet mode, ShipOS, and Web/Godot clients."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from flight_lab.universe import ceres_world
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.trade import MINOR_PER_UNIT
from tests.test_ls02_freight_economy_and_career_depth import _http_json, _make_gateway
from tests.test_sol_last_shift import SHIP, SHIP_PATH
from tests.test_sol_passenger_watch import PAX, SATURN, _server
from tools.tactical_browser_smoke import chrome


class A4VoyageLifeCompleteTests(unittest.IsolatedAsyncioTestCase):
    async def test_destination_shortage_advice_and_refusal_when_service_halted(self):
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "shortage.sqlite"
            world, creds = ceres_world.create_sol_universe(db, seed=2026, starter_drive="epstein_torch", npc_count=0)
            world.runtime.start()
            world.ambient_events.enabled = False
            world.crises.enabled = False
            gw = _make_gateway(world)
            await gw.start()
            base = f"http://127.0.0.1:{gw.bound_port}"
            cap_tok = creds["accounts"]["captain"]["token"]
            crew_tok = creds["accounts"]["crew"]["token"]
            try:
                async def api(path, *, expect=200, tok=cap_tok, **body):
                    st, data = await asyncio.to_thread(
                        _http_json, base, path, method="POST" if body else "GET", token=tok, body=body or None
                    )
                    self.assertEqual(st, expect, data)
                    return data

                # Board Ceres Low -> Ceres High rotation and open watch brief
                px = await api(PAX)
                rot = next(m for m in px["available_services"] if m["service_code"] == "CERES-ROT-OUT")
                mid = rot["manifest_id"]
                await api(PAX + "/action", action="accept", manifest_id=mid)
                await api(PAX + "/action", action="board", manifest_id=mid)
                await api(PAX + "/action", action="watch_open", manifest_id=mid)

                # Create a real company & assign ship so coast_updates["company"] reflects live P&L + alerts
                co_res = await api("/api/v2/companies", name="Ceres Line Co", initial_capital_cr=500.0, ship_ids=[SHIP])
                self.assertTrue(co_res["ok"])
                co = world.companies.company_for_ship(SHIP)
                self.assertIsNotNone(co)
                world.companies._push_alert(
                    co, severity="WARN", kind="BERTH_DELAY", message="High Depot pump bay running low.", epoch_ns=world.runtime.clock.sim_time_ns, ship_id=SHIP
                )

                # Drain destination main_fuel_kg to 0 -> refuel_main halts honestly
                slot = world.trade.inventory[("ceres_high_depot", "main_fuel_kg")]
                slot.quantity_minor = 0

                view = await api(PAX)
                wb = view["watch_brief"]
                da = wb["destination_advice"]
                self.assertEqual(da["station_id"], "ceres_high_depot")
                self.assertIn("refuel_main", da["halted_services"])
                refuel_offer = next(o for o in da["service_offers"] if o["service_kind"] == "refuel_main")
                self.assertFalse(refuel_offer["available"])
                self.assertTrue(refuel_offer["unavailable_reason"])

                # Booking halted service must be refused (409 destination_service_unavailable)
                refused = await api(
                    PAX + "/action", expect=409, action="watch_book_service", manifest_id=mid, service_kind="refuel_main"
                )
                self.assertEqual(refused["reason"], "destination_service_unavailable")

                # Grouped notices surface real destination shortage + company dispatch alert
                adv_ids = [n["id"] for n in wb["grouped_notices"]["advisory"]]
                self.assertIn("dest_port_shortage", adv_ids)
                self.assertIn("company_alert", adv_ids)
                self.assertEqual(wb["coast_updates"]["company"]["name"], "Ceres Line Co")
                self.assertIn("High Depot pump bay", wb["coast_updates"]["company"]["summary"])

                # Crew cannot change quiet mode, practice, or book services (403 watch_requires_captain)
                for act, extra in [
                    ("watch_set_quiet_mode", {"quiet_mode": True}),
                    ("watch_set_practice", {"practice": "CONSERVATIVE"}),
                    ("watch_book_service", {"service_kind": "dockyard_inspection"}),
                ]:
                    den = await api(PAX + "/action", expect=403, tok=crew_tok, action=act, manifest_id=mid, **extra)
                    self.assertEqual(den["reason"], "watch_requires_captain")

                # ShipOS backup parity: crew can read watchbrief, captain can toggle quiet mode & practice
                rd_crew = await api(SHIP_PATH + "/shipos", tok=crew_tok, line="watchbrief")
                self.assertTrue(rd_crew["ok"])
                self.assertTrue(any("POSITION:" in ln for ln in rd_crew["lines"]))
                den_sh = await api(SHIP_PATH + "/shipos", expect=403, tok=crew_tok, line="watchbrief quiet on")
                self.assertEqual(den_sh["reason"], "watch_requires_captain")
                ok_q = await api(SHIP_PATH + "/shipos", line="watchbrief quiet on")
                self.assertTrue(ok_q["ok"])
                ok_p = await api(SHIP_PATH + "/shipos", line="watchbrief practice conservative")
                self.assertTrue(ok_p["ok"])
                self.assertEqual(world.scheduler.nodes[SHIP].engineering.engineering_practice, "CONSERVATIVE")

                # Restoring destination stock allows booking refuel + cancelling cleanly
                slot.quantity_minor = 50_000 * MINOR_PER_UNIT
                world.scheduler.nodes[SHIP].engineering.main_fuel_kg = 200.0
                bk_res = await api(PAX + "/action", action="watch_book_service", manifest_id=mid, service_kind="refuel_main")
                self.assertTrue(bk_res["ok"])
                bks = bk_res["watch_brief"]["bookings"]
                self.assertEqual(len(bks), 1)
                self.assertEqual(bks[0]["status"], "BOOKED")
                cn_res = await api(PAX + "/action", action="watch_cancel_booking", manifest_id=mid, booking_id=bks[0]["booking_id"])
                self.assertTrue(cn_res["ok"])
                self.assertEqual(cn_res["watch_brief"]["bookings"][0]["status"], "CANCELLED")
            finally:
                await gw.close()
                world.close(clean_shutdown=True)

    async def test_booking_survives_restart_zero_offline_spend_and_berth_confirmation_in_clients(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            db = folder / "a4-complete.sqlite"
            token = ""
            mid = ""
            bk_refuel_id = ""
            bk_insp_id = ""
            wallet_before_arrival = 0
            fuel_before_arrival = 0.0

            async def api(base, path, *, expect=200, use_token=None, **body):
                st, res = await asyncio.to_thread(
                    _http_json, base, path, method="POST" if body else "GET", token=use_token or token, body=body or None
                )
                self.assertEqual(st, expect, res)
                return res

            # Phase 1: Board Saturn rotation, open brief, book refuel + inspection, toggle Quiet Mode, depart, SIGKILL mid-flight
            async with _server(db, kill=True, source=SATURN.source) as (base, tokens, host):
                token = tokens["captain"]
                px = await api(base, PAX)
                manifest = next(m for m in px["available_services"] if m["service_code"] == SATURN.service)
                mid = manifest["manifest_id"]
                await api(base, PAX + "/action", action="accept", manifest_id=mid)
                await api(base, PAX + "/action", action="board", manifest_id=mid)
                await api(base, SHIP_PATH + "/crew-ops")
                await api(base, PAX + "/action", action="watch_open", manifest_id=mid)
                await api(base, PAX + "/action", action="watch_set_quiet_mode", manifest_id=mid, quiet_mode=True)
                await api(base, PAX + "/action", action="watch_set_practice", manifest_id=mid, practice="CONSERVATIVE")

                # Plot & approve offline transfer to Enceladus
                prop = await api(base, SHIP_PATH + "/plans", dest_station_id=SATURN.destination)
                plan = next(p for p in prop["candidates"] if p["profile_name"] == "BALANCED")
                await api(base, f"/api/v2/plans/{plan['plan_id']}/approve", candidate_hash=plan["candidate_hash"], allow_offline_execution=True)

                # Advance underway so tanks burn real propellant, then book refuel & inspection en route
                for _ in range(9):
                    mid_state = await host("advance", 3600)
                self.assertIsNone(mid_state["berth"])
                bk1 = await api(base, PAX + "/action", action="watch_book_service", manifest_id=mid, service_kind="refuel_main", amount_kg=120.0)
                bk2 = await api(base, PAX + "/action", action="watch_book_service", manifest_id=mid, service_kind="dockyard_inspection")
                bookings = bk2["watch_brief"]["bookings"]
                self.assertEqual(len(bookings), 2)
                bk_refuel_id = bookings[0]["booking_id"]
                bk_insp_id = bookings[1]["booking_id"]
                self.assertTrue(all(b["status"] == "BOOKED" for b in bookings))
                self.assertTrue(bk2["watch_brief"]["quiet_mode"])
                # Record wallet balance before offline arrival
                w_info = await api(base, SHIP_PATH + "/cargo")
                wallet_before_arrival = int(w_info["wallet_balance_minor"])
                await host("checkpoint")

            # Phase 2: Recover after SIGKILL, finish transfer offline -> verify ZERO offline spending -> confirm in Chrome phone/desktop!
            async with _server(db, recover=True, source=SATURN.source) as (base, _, host):
                for _ in range(SATURN.latest_hour - 9):
                    docked = await host("advance", 3600)
                    if docked["berth"]:
                        break
                self.assertEqual(docked["berth"], SATURN.berth)
                fuel_before_arrival = docked["fuel"]

                # Verify ZERO offline auto-spend! Bookings are READY_AT_BERTH, not FULFILLED!
                w_arr = await api(base, SHIP_PATH + "/cargo")
                self.assertEqual(int(w_arr["wallet_balance_minor"]), wallet_before_arrival)
                px_arr = await api(base, PAX)
                wb = px_arr["watch_brief"]
                self.assertTrue(wb["quiet_mode"])
                rb = wb["return_brief"]
                self.assertIn("Docked at", rb["current_position"])
                self.assertIn("Arrived at", rb["completed_leg"])
                self.assertTrue(any("expired" in s.lower() for s in rb["expired_choices"]))
                self.assertTrue(any("confirm booked" in s.lower() for s in rb["pending_choices"]))
                self.assertEqual(wb["grouped_notices"]["visible_badge_count"], wb["grouped_notices"]["counts"]["actionable"])
                by_id = {b["booking_id"]: b for b in wb["bookings"]}
                self.assertEqual(by_id[bk_refuel_id]["status"], "READY_AT_BERTH")
                self.assertEqual(by_id[bk_insp_id]["status"], "READY_AT_BERTH")

                # Exercise real Chrome phone (390x844 touch) & desktop UI + native Godot when SOL_A4_CLIENTS=1,
                # or direct gateway confirmation in headless CI environments without desktop binaries.
                client_checks = os.environ.get("SOL_A4_CLIENTS") == "1"
                if client_checks:
                    chrome_bin = shutil.which("google-chrome") or shutil.which("chromium")
                    self.assertIsNotNone(chrome_bin)
                    async with chrome(chrome_bin, folder, "a4-complete-phone") as browser:
                        await browser.call("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True)
                        await browser.call("Emulation.setTouchEmulationEnabled", enabled=True)
                        browser.touch = True
                        url = f"{base}/universe#token={token}&ship={SHIP}"
                        await browser.navigate(url)
                        await browser.text("#puStreamPill", "WS v4 LIVE")
                        title = f"Watch officer brief · {SATURN.title}"
                        await browser.button(title, "#puPassengerWatchTitle")
                        await browser.text("#puPassengerWatchReturn", "Return brief")
                        await browser.text("#puPassengerWatchReturn", "Closed while away")
                        await browser.text("#puPassengerWatchNotices", "Quiet mode active")
                        await browser.text("#puPassengerWatchBookings", "READY AT BERTH")

                        # Check layout: zero horizontal overflow and >= 44 px buttons
                        layout_ok = await browser.evaluate("""(() => {
                            const panel = document.querySelector('#puPassengerWatch');
                            const r = panel.getBoundingClientRect();
                            const btns = [...panel.querySelectorAll('button')].filter(b => !b.hidden && b.getClientRects().length);
                            return r.left >= 0 && r.right <= innerWidth + 1 && btns.length >= 3 && btns.every(b => b.offsetHeight >= 44);
                        })()""")
                        self.assertTrue(layout_ok)

                        # Toggle Quiet Mode off via phone touch button
                        await browser.button("Quiet mode: On", "#puWatchQuiet")
                        await browser.text("#puWatchQuiet", "Quiet mode: Off")
                        await browser.text("#puPassengerWatchNotices", "Routine watch notes")

                        # Confirm booked refuel at berth via phone touch button!
                        await browser.button("Confirm at berth", f"button[data-watch-fulfill='{bk_refuel_id}']")
                        await browser.text("#puPassengerWatchBookings", "FULFILLED")
                        self.assertFalse(browser.errors, browser.errors)
                else:
                    q_off = await api(base, PAX + "/action", action="watch_set_quiet_mode", manifest_id=mid, quiet_mode=False)
                    self.assertFalse(q_off["watch_brief"]["quiet_mode"])
                    f_ref = await api(
                        base, PAX + "/action", action="watch_fulfill_booking", manifest_id=mid, booking_id=bk_refuel_id, command_id="refuel-once"
                    )
                    self.assertTrue(f_ref["ok"])
                    f_rep = await api(
                        base, PAX + "/action", action="watch_fulfill_booking", manifest_id=mid, booking_id=bk_refuel_id, command_id="refuel-once"
                    )
                    self.assertTrue(f_rep["replayed"])

                # Confirm fuel actually increased, exact-once deduction occurred, and ledger reconciles
                after_refuel = await host()
                self.assertGreater(after_refuel["fuel"], fuel_before_arrival + 100.0)
                self.assertTrue(after_refuel["ledger_ok"])
                w_after = await api(base, SHIP_PATH + "/cargo")
                self.assertLess(int(w_after["wallet_balance_minor"]), wallet_before_arrival)

                # Confirm second booking (dockyard_inspection) via native Godot Main Menu -> Trade UI (when SOL_A4_CLIENTS=1)
                if client_checks:
                    godot_bin = shutil.which("godot") or shutil.which("godot4")
                    self.assertIsNotNone(godot_bin)
                    proc = await asyncio.create_subprocess_exec(
                        godot_bin, "--headless", "--path", str(Path(__file__).resolve().parents[1] / "cockpit"),
                        "--script", "res://tests/run_a2_rescue_yard.gd",
                        env={
                            **os.environ,
                            "XDG_DATA_HOME": str(folder / "native-data"),
                            "XDG_CONFIG_HOME": str(folder / "native-config"),
                            "PU_TEST_URL": base,
                            "PU_TEST_TOKEN": token,
                            "PU_TEST_SHIP": SHIP,
                            "PU_TEST_ACTION": "watch_confirm_booking",
                            "PU_TEST_TARGET": bk_insp_id,
                        },
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                    )
                    out, err = await asyncio.wait_for(proc.communicate(), timeout=50)
                    self.assertEqual(proc.returncode, 0, (out.decode(), err.decode()))
                    self.assertIn(b"PASS Main Menu join and native watch_confirm_booking", out)
                else:
                    insp_ok = await api(
                        base, PAX + "/action", action="watch_fulfill_booking", manifest_id=mid, booking_id=bk_insp_id, command_id="insp-once"
                    )
                    self.assertTrue(insp_ok["ok"])
                    insp_rep = await api(
                        base, PAX + "/action", action="watch_fulfill_booking", manifest_id=mid, booking_id=bk_insp_id, command_id="insp-once"
                    )
                    self.assertTrue(insp_rep["replayed"])

                # Double-fulfill must be rejected without duplicate effects
                insp_dup = await api(
                    base, PAX + "/action", expect=409, action="watch_fulfill_booking", manifest_id=mid, booking_id=bk_insp_id
                )
                self.assertEqual(insp_dup["reason"], "booking_already_closed")

                # Disembark & verify ledger + monotonic entries
                paid = await api(base, PAX + "/action", action="disembark", manifest_id=mid)
                self.assertEqual(paid["settled_minor"], SATURN.fare_minor)
                final_wb = (await api(base, PAX))["watch_brief"]
                epochs = [int(e["epoch_ns"]) for e in final_wb["entries"]]
                self.assertEqual(epochs, sorted(epochs))
                final_state = await host()
                self.assertTrue(final_state["ledger_ok"])
                self.assertEqual(final_state["payouts"], [SATURN.fare_minor])


if __name__ == "__main__":
    unittest.main()
