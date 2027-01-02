"""Living Sol A8 End-to-End Release Shakedown.

Exercises one continuous fresh-to-developed Sol career on a disposable SQLite world:
  1. Starter local freight (`ctr_ceres_water_01`, 450 kg water-ice) + authored chain
     (`The Last Shift`: distress, Newtonian Finch salvage >17 km, black-box decode,
     120 kg parts delivery, Ceres High 1.25x commissioning aftermath).
  2. Return freight (`ctr_ceres_rations_return_03`) with an explicitly declined civilian
     encounter (`ceres_rations_watch` -> `decline`), verifying zero soft-lock.
  3. Earned Drydock refit upgrade (`cargo_pod`) + company founding (`Sol Pioneer Freight`).
  4. Offline-approved Ceres rotation (`CERES-ROT-OUT`), mid-flight `SIGKILL` crash and
     `FREEZE` recovery on the same SQLite file, zero offline auto-spend, Return Brief,
     exact-once berth confirmation + disembark, and Ceres High revisit recognition.
  5. Multi-seat authorization (`CAPTAIN` vs `CREW` vs `OBSERVER` 403 boundaries) and,
     when `SOL_A8_CLIENTS=1`, live Chrome `/universe` and headless Godot `MainMenu` -> PU
     verification against the exact same authoritative server.
  6. Pre-A6 legacy save compatibility (`career_profile` default `STANDARD`) and 24-hour
     sustained NPC economy soak with mid-soak SQLite close/reopen.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
import math
import multiprocessing
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest

from flight_lab.universe import ceres_world, last_shift
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.sol_hubs import build_hub_bulletin
from tests.test_ls02_freight_economy_and_career_depth import _http_json, _make_gateway
from tools.tactical_browser_smoke import chrome

SHIP = "hesper_01"
SHIP_PATH = f"/api/v2/ships/{SHIP}"
PAX = SHIP_PATH + "/passengers"
ARC = "/api/v2/story-arcs"
LOW = "ceres_low_depot"
HIGH = "ceres_high_depot"
ICE = "ctr_ceres_water_01"
RATIONS = "ctr_ceres_rations_return_03"


async def _a8_host(pipe, db_path: str, recover: bool, enable_ambient: bool) -> None:
    db = Path(db_path)
    if recover:
        world = ceres_world.open_ceres_universe(db, require_recovery_if_unclean=True)
        assert world.runtime.lifecycle == "RECOVERY_REQUIRED", world.runtime.lifecycle
        preview = world.recovery.preview(mode="FREEZE", admin_principal_id="acc_admin")
        res = world.recovery.commit(preview["preview_hash"], admin_principal_id="acc_admin")
        assert res["ok"], res
        world.rebind_runtime(res["runtime"])
        tokens: dict[str, str] = {}
    else:
        world, creds = ceres_world.create_sol_universe(
            db, seed=2026, starter_drive="epstein_torch", npc_count=4,
        )
        cap_id = creds["accounts"]["captain"]["account_id"]
        obs = world.auth.create_account(
            "acc_observer_a8",
            "Observer A8",
            role="MEMBER",
        )
        grant_res = world.auth.grant_ship_role(
            cap_id,
            SHIP,
            "acc_observer_a8",
            "OBSERVER",
        )
        assert grant_res.get("ok"), grant_res
        world.auth.sync_grants_to_runtime()
        tokens = {
            "admin": creds["accounts"]["admin"]["token"],
            "captain": creds["accounts"]["captain"]["token"],
            "crew": creds["accounts"]["crew"]["token"],
            "observer": obs["token"],
        }

    world.runtime.start()
    world.ambient_events.enabled = enable_ambient
    world.ambient_events.next_event_ns = world.runtime.clock.sim_time_ns + 7 * 86400 * NS_PER_SECOND
    world.crises.enabled = False
    world.crises.next_crisis_ns = world.runtime.clock.sim_time_ns + 7 * 86400 * NS_PER_SECOND
    gateway = _make_gateway(world)
    await gateway.start()
    pipe.send((f"http://127.0.0.1:{gateway.bound_port}", tokens))
    try:
        while True:
            op, arg = await asyncio.to_thread(pipe.recv)
            if op == "stop":
                break
            if op == "advance":
                world.advance_by_seconds(float(arg))
            elif op == "set_ambient":
                world.ambient_events.enabled = bool(arg)
                if arg:
                    world.ambient_events.next_event_ns = world.runtime.clock.sim_time_ns
            elif op == "checkpoint":
                world.persist(clean_shutdown=False, create_checkpoint=False)
            elif op == "clean_persist":
                world.persist(clean_shutdown=True, create_checkpoint=True)

            node = world.scheduler.nodes[SHIP]
            plan = world.autonomy.active_plan_for_ship(SHIP)
            high_srv = world.trade.station_services(HIGH)
            high_hub = build_hub_bulletin(world.trade, HIGH, world=world)
            wreck = world.runtime.registry.get(last_shift.WRECK_ID)
            ls_proj = world.trade.station_project_states.get(last_shift.PROJECT_ID)
            drydock_info = world.get_ship_drydock(SHIP, account_id="acc_captain")
            pipe.send({
                "time_ns": int(world.runtime.clock.sim_time_ns),
                "catalogue_hash": world.catalogue.catalogue_hash,
                "berth": node.docked_berth_id,
                "station": node.docked_station_id,
                "loadout_id": str(drydock_info.get("loadout_id", "standard")),
                "cargo_cap_kg": float(node.engineering.cargo_cap_kg),
                "fuel_kg": float(node.engineering.main_fuel_kg),
                "pos": list(node.position_m),
                "vel": list(node.velocity_mps),
                "wreck_pos": list(wreck.manifest["position_m"]) if wreck else None,
                "plan_phase": plan.progress.phase if plan else None,
                "high_cargo_rate": float(high_srv["service_rates"]["cargo_kg_s"]),
                "high_hub_projects": [p.get("project_id") for p in high_hub.get("projects", [])],
                "last_shift_contract_id": ls_proj.get("contract_id") if ls_proj else None,
                "last_shift_commissioned": last_shift.PROJECT_ID in world.trade.commissioned_station_projects,
                "ledger_ok": bool(world.trade.reconcile_ledger()["ok"]),
                "freight_payouts": [
                    (r["settlement_ref"], int(r["amount_minor"]))
                    for r in world.trade.money_ledger
                    if r["settlement_ref"].startswith("contract_payout:")
                ],
                "pax_payouts": [
                    (r["settlement_ref"], int(r["amount_minor"]))
                    for r in world.trade.money_ledger
                    if r["settlement_ref"].startswith("pax_payout:")
                ],
                "watch_reasons": dict(world.ambient_events.civilian_watch.reasons),
            })
    finally:
        await gateway.close()
        world.close(clean_shutdown=True)


def _run_a8_host(pipe, db_path: str, recover: bool, enable_ambient: bool) -> None:
    asyncio.run(_a8_host(pipe, db_path, recover, enable_ambient))


@asynccontextmanager
async def _a8_server(db: Path, *, recover: bool = False, kill: bool = False, enable_ambient: bool = False):
    ctx = multiprocessing.get_context("spawn")
    parent, child = ctx.Pipe()
    proc = ctx.Process(target=_run_a8_host, args=(child, str(db), recover, enable_ambient))
    proc.start()
    child.close()
    try:
        base, tokens = await asyncio.to_thread(parent.recv)

        async def host(op: str = "state", arg=None):
            parent.send((op, arg))
            return await asyncio.to_thread(parent.recv)

        yield base, tokens, host
    finally:
        if kill:
            proc.kill()
        else:
            with suppress(OSError):
                parent.send(("stop", None))
        await asyncio.to_thread(proc.join, 20)
        if proc.is_alive():
            proc.kill()
            await asyncio.to_thread(proc.join, 5)
        parent.close()


class LivingSolA8ReleaseShakedownTests(unittest.IsolatedAsyncioTestCase):
    async def _api(self, base: str, path: str, token: str, *, expect: int = 200, method: str | None = None, **body):
        m = method or ("POST" if body else "GET")
        st, data = await asyncio.to_thread(
            _http_json, base, path, method=m, token=token, body=body or None,
        )
        self.assertEqual(st, expect, f"{m} {path} expected {expect}, got {st}: {data}")
        return data

    async def _fly_station(self, base: str, token: str, host, dest: str, *, allow_offline: bool = False, max_steps: int = 120):
        prop = await self._api(base, SHIP_PATH + "/plans", token, dest_station_id=dest)
        cand = next(
            (c for c in prop["candidates"] if c.get("profile_name") == "BALANCED"),
            prop["candidates"][0],
        )
        await self._api(
            base,
            f"/api/v2/plans/{cand['plan_id']}/approve",
            token,
            candidate_hash=cand["candidate_hash"],
            allow_offline_execution=allow_offline,
        )
        st = await host("state")
        for _ in range(max_steps):
            st = await host("advance", 600)
            if st["station"] == dest and st["berth"]:
                return st
        self.fail(f"Did not arrive at {dest}: {st}")

    async def _hear_hail(self, base: str, token: str, host, kind: str, *, step_s: float = 65.0):
        last_hail = None
        for _ in range(10):
            await self._api(base, SHIP_PATH + "/state", token)
            await host("advance", step_s)
            await host("advance", 2.0)
            comms = await self._api(base, SHIP_PATH + "/comms", token)
            last_hail = comms.get("active_hail")
            if last_hail and last_hail.get("encounter_kind") == kind:
                return last_hail
        self.fail(f"Missing hail {kind}; last={last_hail}; state={await host('state')}")

    async def test_01_fresh_to_developed_vertical_career_crash_recovery_rbac_and_clients(self) -> None:
        client_checks = os.environ.get("SOL_A8_CLIENTS") == "1"
        with tempfile.TemporaryDirectory(prefix="sol-a8-shakedown-") as td:
            folder = Path(td)
            db = folder / "sol_a8_career.db"
            tokens: dict[str, str] = {}
            mid = ""
            bk_refuel_id = ""
            wallet_before_offline = 0
            ls_parts_cid = ""

            # PHASE A: Fresh starter freight + The Last Shift + Commissioning + Return Freight + Declined Opportunity
            #          + Earned Upgrade (`cargo_pod`) + Company Founding + Offline Rotation -> Mid-Flight SIGKILL!
            async with _a8_server(db, recover=False, kill=True, enable_ambient=True) as (base, toks, host):
                tokens = toks
                cap = tokens["captain"]
                crew = tokens["crew"]
                obs = tokens["observer"]
                adm = tokens["admin"]

                # 1. Starter world baseline invariants
                st0 = await host("state")
                self.assertTrue(st0["catalogue_hash"].startswith("9c514fb7"), st0["catalogue_hash"])
                self.assertEqual(st0["station"], LOW)
                self.assertTrue(st0["ledger_ok"])
                base_high_rate = st0["high_cargo_rate"]

                # 2. Accept & load starter local freight (`ctr_ceres_water_01`, 450 kg water-ice)
                await self._api(base, f"/api/v2/contracts/{ICE}/accept", cap, ship_id=SHIP)
                await self._api(base, SHIP_PATH + "/trade", cap, action="load_contract", contract_id=ICE)
                await host("advance", 150)

                # 3. Start Authored Adventure (`The Last Shift`), accept rescue, recover Finch's black box (>17 km)
                await self._api(base, f"{ARC}/{last_shift.ARC_ID}/start", cap, ship_id=SHIP)
                distress = await self._hear_hail(base, cap, host, "LAST_SHIFT_DISTRESS")
                await self._api(base, SHIP_PATH + "/comms/reply", cap, hail_id=distress["id"], choice_id="assist")

                st_w = await host("state")
                self.assertIsNotNone(st_w["wreck_pos"])
                self.assertGreater(math.dist(st_w["pos"], st_w["wreck_pos"]), 17_000.0)

                sess = "acc_captain:http"
                await self._api(base, SHIP_PATH + "/commands", cap, session=sess, command={"type": "claim", "seat": "helm"})
                await self._api(base, SHIP_PATH + "/commands", cap, session=sess, command={"type": "claim", "seat": "ops"})
                await self._api(base, SHIP_PATH + "/commands", cap, session=sess, command={"type": "undock"})
                rv = await self._api(
                    base, SHIP_PATH + "/rendezvous", cap, target_id=last_shift.WRECK_ID, advance=True, session=sess,
                )
                self.assertTrue(rv["reached"], rv)
                await self._api(
                    base, SHIP_PATH + "/commands", cap, session=sess, command={"type": "salvage_wreck", "wreck_id": last_shift.WRECK_ID},
                )
                await self._api(base, SHIP_PATH + "/commands", cap, session=sess, command={"type": "abort_assist"})

                # Return to Ceres Low, decode recorder, take 120 kg parts relay to Ceres High
                await self._fly_station(base, cap, host, LOW)
                box_id = f"bbox_{last_shift.WRECK_ID}"
                await self._api(base, SHIP_PATH + "/comms/blackbox-decode", cap, box_id=box_id)
                await self._api(base, SHIP_PATH + "/comms/blackbox-decode", cap, expect=409, box_id=box_id)

                rec_hail = await self._hear_hail(base, cap, host, "LAST_SHIFT_RECORDER")
                await self._api(base, SHIP_PATH + "/comms/reply", cap, hail_id=rec_hail["id"], choice_id="carry")

                ls_parts_cid = (await host("state"))["last_shift_contract_id"]
                self.assertTrue(ls_parts_cid)
                await self._api(base, f"/api/v2/contracts/{ls_parts_cid}/accept", cap, ship_id=SHIP)
                await self._api(base, SHIP_PATH + "/trade", cap, action="load_contract", contract_id=ls_parts_cid)
                await host("advance", 20)

                # Fly to Ceres High Depot, deliver both parts & starter water-ice -> observe 1.25x commissioning!
                await self._fly_station(base, cap, host, HIGH)
                await self._api(base, SHIP_PATH + "/trade", cap, action="deliver_contract", contract_id=ls_parts_cid)
                await host("advance", 30)
                await self._api(base, SHIP_PATH + "/trade", cap, action="deliver_contract", contract_id=ICE)
                await host("advance", 150)
                # Duplicate delivery must fail with zero duplicate payout
                dup_ice = await self._api(base, SHIP_PATH + "/trade", cap, expect=400, action="deliver_contract", contract_id=ICE)
                self.assertIn("COMPLETED", str(dup_ice.get("reason", "")))
                st_comm = await host("advance", 900)
                self.assertTrue(st_comm["last_shift_commissioned"])
                self.assertAlmostEqual(st_comm["high_cargo_rate"], base_high_rate * 1.25, places=3)

                yard_hail = await self._hear_hail(base, cap, host, "LAST_SHIFT_YARD")
                await self._api(base, SHIP_PATH + "/comms/reply", cap, hail_id=yard_hail["id"], choice_id="revisit")

                # 4. Return freight + DECLINED optional civilian opportunity (`ceres_rations_watch` -> `decline`)
                await self._api(base, f"/api/v2/contracts/{RATIONS}/accept", cap, ship_id=SHIP)
                await self._api(base, SHIP_PATH + "/trade", cap, action="load_contract", contract_id=RATIONS)
                await host("advance", 120)
                prop_ret = await self._api(base, SHIP_PATH + "/plans", cap, dest_station_id=LOW)
                cand_ret = next(
                    (c for c in prop_ret["candidates"] if c.get("profile_name") == "BALANCED"),
                    prop_ret["candidates"][0],
                )
                await self._api(
                    base,
                    f"/api/v2/plans/{cand_ret['plan_id']}/approve",
                    cap,
                    candidate_hash=cand_ret["candidate_hash"],
                    allow_offline_execution=False,
                )
                # Civilian watch during/after transit -> receive an eligible optional opportunity & explicitly DECLINE it
                await host("advance", 90)
                dec_hail = None
                for _ in range(12):
                    await self._api(base, SHIP_PATH + "/state", cap)
                    await host("advance", 65.0)
                    await host("advance", 2.0)
                    comms = await self._api(base, SHIP_PATH + "/comms", cap)
                    cand_h = comms.get("active_hail")
                    if cand_h and any(c.get("id") == "decline" for c in cand_h.get("choices", [])):
                        dec_hail = cand_h
                        break
                self.assertIsNotNone(dec_hail, f"Expected an optional declinable civilian offer; state={await host('state')}")
                dec_res = await self._api(
                    base, SHIP_PATH + "/comms/reply", cap, hail_id=dec_hail["id"], choice_id="decline",
                )
                self.assertTrue(dec_res["ok"])

                # Continue safely to Ceres Low Depot & settle rations (zero soft-lock after decline!)
                for _ in range(120):
                    st_low = await host("advance", 600)
                    if st_low["station"] == LOW and st_low["berth"]:
                        break
                self.assertEqual(st_low["station"], LOW)
                await self._api(base, SHIP_PATH + "/trade", cap, action="deliver_contract", contract_id=RATIONS)
                await host("advance", 120)

                # 5. Earned real upgrade (`cargo_pod` refit) purely from legitimate career earnings!
                before_cap = (await host("state"))["cargo_cap_kg"]
                if client_checks:
                    # Exercise Native Godot Main Menu -> Drydock Refit button on live server!
                    godot_bin = shutil.which("godot") or shutil.which("godot4")
                    self.assertIsNotNone(godot_bin)
                    proc = await asyncio.create_subprocess_exec(
                        godot_bin, "--headless", "--path", str(Path(__file__).resolve().parents[1] / "cockpit"),
                        "--script", "res://tests/run_a2_rescue_yard.gd",
                        env={
                            **os.environ,
                            "XDG_DATA_HOME": str(folder / "godot-refit-data"),
                            "XDG_CONFIG_HOME": str(folder / "godot-refit-cfg"),
                            "PU_TEST_URL": base,
                            "PU_TEST_TOKEN": cap,
                            "PU_TEST_SHIP": SHIP,
                            "PU_TEST_ACTION": "refit",
                            "PU_TEST_TARGET": "cargo_pod",
                        },
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                    )
                    out, err = await asyncio.wait_for(proc.communicate(), timeout=55)
                    self.assertEqual(proc.returncode, 0, (out.decode(), err.decode()))
                    self.assertIn(b"PASS Main Menu join and native refit: cargo_pod", out)
                else:
                    ref_res = await self._api(
                        base, SHIP_PATH + "/drydock/refit", cap, loadout_id="cargo_pod",
                    )
                    self.assertTrue(ref_res["ok"], ref_res)
                st_up = await host("state")
                self.assertEqual(st_up["loadout_id"], "cargo_pod")
                self.assertGreater(st_up["cargo_cap_kg"], before_cap)

                # 6. Found real transport company (`Sol Pioneer Freight`) & board passenger rotation back to Ceres High
                co_res = await self._api(
                    base, "/api/v2/companies", cap,
                    name="Sol Pioneer Freight", initial_capital_cr=800.0, ship_ids=[SHIP],
                )
                self.assertTrue(co_res["ok"], co_res)

                # Advance >1h so Last Shift revisit window triggers cleanly on next arrival at Ceres High
                await host("advance", 3700)
                px = await self._api(base, PAX, cap)
                rot = next(m for m in px["available_services"] if m["service_code"] == "CERES-ROT-OUT")
                mid = rot["manifest_id"]
                rot_title = str(rot.get("title") or "Ceres Crew Rotation")
                await self._api(base, PAX + "/action", cap, action="accept", manifest_id=mid)
                await self._api(base, PAX + "/action", cap, action="board", manifest_id=mid)
                await self._api(base, PAX + "/action", cap, action="watch_open", manifest_id=mid)
                await self._api(base, PAX + "/action", cap, action="watch_set_quiet_mode", manifest_id=mid, quiet_mode=True)

                # Approve offline transfer back to Ceres High Depot, advance mid-flight, book arrival refuel, SIGKILL!
                prop_pax = await self._api(base, SHIP_PATH + "/plans", cap, dest_station_id=HIGH)
                cand_pax = next(
                    (c for c in prop_pax["candidates"] if c.get("profile_name") == "BALANCED"),
                    prop_pax["candidates"][0],
                )
                await self._api(
                    base,
                    f"/api/v2/plans/{cand_pax['plan_id']}/approve",
                    cap,
                    candidate_hash=cand_pax["candidate_hash"],
                    allow_offline_execution=True,
                )
                st_mid = await host("advance", 1200)
                self.assertIsNone(st_mid["berth"])
                bk = await self._api(
                    base, PAX + "/action", cap,
                    action="watch_book_service", manifest_id=mid, service_kind="refuel_main", amount_kg=120.0,
                )
                bk_refuel_id = bk["watch_brief"]["bookings"][0]["booking_id"]
                wallet_before_offline = int((await self._api(base, SHIP_PATH + "/cargo", cap))["wallet_balance_minor"])
                await host("checkpoint")

                # Multi-seat RBAC checks before crash: OBSERVER & CREW boundaries
                await self._api(base, SHIP_PATH + "/trade", obs, expect=403, action="buy", commodity_id="water_ice_kg", quantity_kg=10)
                await self._api(base, SHIP_PATH + "/shipos", obs, expect=403, line="watchbrief quiet off")
                await self._api(base, SHIP_PATH + "/drydock/refit", obs, expect=403, loadout_id="standard")
                co_id = co_res["company"]["company_id"]
                await self._api(base, f"/api/v2/companies/{co_id}/action", obs, expect=403, action="withdraw_capital", amount_cr=100.0)
                await self._api(base, f"/api/v2/companies/{co_id}/action", crew, expect=403, action="withdraw_capital", amount_cr=100.0)
                await self._api(base, "/api/v2/admin/career-profile", obs, expect=403, profile="RELAXED")
                await self._api(base, PAX + "/action", crew, expect=403, action="watch_set_quiet_mode", manifest_id=mid, quiet_mode=False)
                await self._api(base, "/api/v2/admin/career-profile", crew, expect=403, profile="RELAXED")
                # Crew & Admin lawful actions succeed
                crew_sh = await self._api(base, SHIP_PATH + "/shipos", crew, line="watchbrief")
                self.assertTrue(crew_sh["ok"])
                adm_prof = await self._api(base, "/api/v2/admin/career-profile", adm, profile="STANDARD")
                self.assertEqual(adm_prof["career_profile"]["profile_id"], "STANDARD")

            # PHASE B: Forced SIGKILL Crash Recovery (`FREEZE`), Offline Arrival, Zero Auto-Spend,
            #          Revisit Consequence Recognition, Exact-Once Payout, & Live Chrome + Godot Clients!
            async with _a8_server(db, recover=True, kill=False, enable_ambient=True) as (base, _, host):
                cap = tokens["captain"]
                crew = tokens["crew"]
                obs = tokens["observer"]

                # Finish transfer offline -> hard latch at Ceres High Depot
                st_arr = await host("state")
                for _ in range(120):
                    st_arr = await host("advance", 600)
                    if st_arr["station"] == HIGH and st_arr["berth"]:
                        break
                self.assertEqual(st_arr["station"], HIGH)
                # Upgraded hull loadout & commissioned 1.25x gantry survived SIGKILL recovery!
                self.assertEqual(st_arr["loadout_id"], "cargo_pod")
                self.assertTrue(st_arr["last_shift_commissioned"])

                # Zero offline auto-spending: wallet unchanged and booking waits at READY_AT_BERTH
                w_arr = int((await self._api(base, SHIP_PATH + "/cargo", cap))["wallet_balance_minor"])
                self.assertEqual(w_arr, wallet_before_offline)
                px_arr = await self._api(base, PAX, cap)
                wb = px_arr["watch_brief"]
                self.assertTrue(wb["quiet_mode"])
                self.assertIn("Docked at", wb["return_brief"]["current_position"])
                self.assertEqual(wb["bookings"][0]["status"], "READY_AT_BERTH")

                # Revisit recognition at Ceres High completes The Last Shift!
                ret_hail = await self._hear_hail(base, cap, host, "LAST_SHIFT_RETURN")
                self.assertIn("Finch", ret_hail["text"])
                await self._api(base, SHIP_PATH + "/comms/reply", cap, hail_id=ret_hail["id"], choice_id="log")
                journal = (await self._api(base, f"{ARC}?ship_id={SHIP}", cap))["journey"]
                self.assertEqual(journal["status"], "completed")

                # Live Chrome `/universe` & Native Godot `MainMenu -> Trade` verification on same live server!
                if client_checks:
                    chrome_bin = shutil.which("google-chrome") or shutil.which("chromium")
                    self.assertIsNotNone(chrome_bin)
                    async with chrome(chrome_bin, folder, "a8-shakedown-chrome") as browser:
                        await browser.navigate(f"{base}/universe#token={cap}&ship={SHIP}")
                        await browser.text("#puStreamPill", "WS v4 LIVE")
                        await browser.text("#puHubBulletin", "Ceres")
                        await browser.wait("document.getElementById('puCareerProfileSelect')?.value === 'STANDARD'", "career profile synced")
                        # Confirm booked refuel via live Chrome button!
                        await browser.wait("Boolean(document.getElementById('puPassengerWatch'))", "watch panel present")
                        await browser.evaluate("""(() => {
                            const d = document.getElementById('puPassengerWatch');
                            if (d && !d.open) d.open = true;
                            return true;
                        })()""")
                        await browser.button("Confirm at berth", f"button[data-watch-fulfill='{bk_refuel_id}']")
                        await browser.text("#puPassengerWatchBookings", "FULFILLED")
                        self.assertFalse(browser.errors, browser.errors)

                    # Native Godot Main Menu -> PU Trade disembarks passengers on the exact same server!
                    godot_bin = shutil.which("godot") or shutil.which("godot4")
                    self.assertIsNotNone(godot_bin)
                    proc = await asyncio.create_subprocess_exec(
                        godot_bin, "--headless", "--path", str(Path(__file__).resolve().parents[1] / "cockpit"),
                        "--script", "res://tests/run_a2_rescue_yard.gd",
                        env={
                            **os.environ,
                            "XDG_DATA_HOME": str(folder / "godot-pax-data"),
                            "XDG_CONFIG_HOME": str(folder / "godot-pax-cfg"),
                            "PU_TEST_URL": base,
                            "PU_TEST_TOKEN": cap,
                            "PU_TEST_SHIP": SHIP,
                            "PU_TEST_ACTION": "pax_disembark",
                            "PU_TEST_TARGET": mid,
                        },
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                    )
                    out, err = await asyncio.wait_for(proc.communicate(), timeout=55)
                    self.assertEqual(proc.returncode, 0, (out.decode(), err.decode()))
                    self.assertIn(b"PASS Main Menu join and native pax_disembark", out)
                else:
                    ok_bk = await self._api(
                        base, PAX + "/action", cap,
                        action="watch_fulfill_booking", manifest_id=mid, booking_id=bk_refuel_id, command_id="a8-bk-1",
                    )
                    self.assertTrue(ok_bk["ok"])
                    rep_bk = await self._api(
                        base, PAX + "/action", cap,
                        action="watch_fulfill_booking", manifest_id=mid, booking_id=bk_refuel_id, command_id="a8-bk-1",
                    )
                    self.assertTrue(rep_bk["replayed"])
                    paid = await self._api(base, PAX + "/action", cap, action="disembark", manifest_id=mid)
                    self.assertGreater(int(paid["settled_minor"]), 0)

                # Reject duplicate booking fulfillment & duplicate disembark!
                await self._api(
                    base, PAX + "/action", cap, expect=409,
                    action="watch_fulfill_booking", manifest_id=mid, booking_id=bk_refuel_id,
                )
                await self._api(base, PAX + "/action", cap, expect=409, action="disembark", manifest_id=mid)

                # Verify Observer RBAC persisted cleanly across SIGKILL recovery
                await self._api(base, SHIP_PATH + "/trade", obs, expect=403, action="buy", commodity_id="water_ice_kg", quantity_kg=10)
                await self._api(base, SHIP_PATH + "/shipos", crew, line="portnews")

                # Final accounting, exact-once payouts & monotonic watch log checks
                final = await host("clean_persist")
                self.assertTrue(final["ledger_ok"])
                freight_refs = [ref for ref, _ in final["freight_payouts"]]
                self.assertEqual(len(freight_refs), len(set(freight_refs)), freight_refs)
                self.assertGreaterEqual(len(freight_refs), 3)  # ICE + Last Shift parts + RATIONS
                pax_refs = [ref for ref, _ in final["pax_payouts"]]
                self.assertEqual(len(pax_refs), 1, pax_refs)
                final_wb = (await self._api(base, PAX, cap))["watch_brief"]
                epochs = [int(e["epoch_ns"]) for e in final_wb["entries"]]
                self.assertEqual(epochs, sorted(epochs))

    def test_02_legacy_save_migration_and_sustained_npc_economy_soak(self) -> None:
        with tempfile.TemporaryDirectory(prefix="sol-a8-soak-") as td:
            db = Path(td) / "sol_a8_soak.db"
            world, _creds = ceres_world.create_sol_universe(
                db, seed=2027, starter_drive="epstein_torch", npc_count=12,
            )
            try:
                world.runtime.start()
                world.advance_by_seconds(6 * 3600)
                world.persist(clean_shutdown=True, create_checkpoint=True)
            finally:
                world.close(clean_shutdown=True)

            # Simulate pre-A6 legacy save: strip `_pu_career_profile` from universe_meta while preserving schema version 4
            con = sqlite3.connect(str(db))
            try:
                uv = con.execute("PRAGMA user_version").fetchone()[0]
                self.assertEqual(uv, 4)
                row = con.execute("SELECT universe_id, config_json FROM universes LIMIT 1").fetchone()
                self.assertIsNotNone(row)
                import json as _json
                cfg = _json.loads(row[1])
                cfg.pop(ceres_world.CAREER_PROFILE_CONFIG_KEY, None)
                con.execute("UPDATE universes SET config_json = ? WHERE universe_id = ?", (_json.dumps(cfg), row[0]))
                con.commit()
            finally:
                con.close()

            # Reopen legacy save -> must default cleanly to STANDARD and continue 18h soak (24h total)
            reopened = ceres_world.open_ceres_universe(db, require_recovery_if_unclean=True)
            try:
                self.assertEqual(reopened.get_career_profile()["profile_id"], "STANDARD")
                self.assertTrue(reopened.catalogue.catalogue_hash.startswith("9c514fb7"))
                reopened.runtime.start()
                reopened.advance_by_seconds(18 * 3600)
                for (st_id, cid), slot in reopened.trade.inventory.items():
                    self.assertGreaterEqual(slot.quantity_minor, 0, f"Negative stock {st_id}:{cid}")
                rec = reopened.trade.reconcile_ledger()
                self.assertTrue(rec["ok"], rec)
                self.assertEqual(int(rec.get("phantom_replenishments", 0)), 0)
            finally:
                reopened.close(clean_shutdown=True)


if __name__ == "__main__":
    unittest.main()
