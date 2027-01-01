"""A6 disposable career runs using production gateway actions and real flight."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import shutil
import tempfile
from time import perf_counter
import unittest
from unittest.mock import patch

from flight_lab.universe import ceres_world
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.sol_hubs import build_hub_bulletin
from flight_lab.universe.trade import CURRENCY_MINOR_PER_CR, MINOR_PER_UNIT
from tests.test_ls02_freight_economy_and_career_depth import _http_json, _make_gateway
from tools.tactical_browser_smoke import chrome

SHIP = "hesper_01"
CAPTAIN = "acc_captain"
LOW = "ceres_low_depot"
HIGH = "ceres_high_depot"
ICE = "ctr_ceres_water_01"
CIRCUIT = "ceres_open_gauntlet"
SHIP_PATH = f"/api/v2/ships/{SHIP}"
SEEDS = (2026, 2027, 2028, 2029, 2030)


class A6CivilianCareersTests(unittest.IsolatedAsyncioTestCase):
    @asynccontextmanager
    async def career(self, seed, starter_drive="epstein_torch"):
        with tempfile.TemporaryDirectory(prefix="sol-a6-") as temp:
            folder = Path(temp)
            world, creds = ceres_world.create_sol_universe(
                folder / "career.db", seed=seed, starter_drive=starter_drive,
            )
            world.runtime.start()
            gateway = _make_gateway(world)
            await gateway.start()
            base = f"http://127.0.0.1:{gateway.bound_port}"
            token = creds["accounts"]["captain"]["token"]

            async def api(route, *, expect=200, **body):
                status, data = await asyncio.to_thread(
                    _http_json, base, route, token=token,
                    method="POST" if body else "GET", body=body or None,
                )
                self.assertEqual(status, expect, data)
                return data

            try:
                yield world, api, base, token, folder
            finally:
                await gateway.close()
                world.close(clean_shutdown=True)

    async def run_career(self, seed, style, starter_drive="epstein_torch"):
        async with self.career(seed, starter_drive) as (world, api, _, _, _):
            trade = world.trade
            clock = world.runtime.clock
            node = world.scheduler.nodes[SHIP]
            account_wallet = trade.account_wallet_id(CAPTAIN)
            wallet = account_wallet
            if style == "company":
                created = await api("/api/v2/companies", name="A6 Passenger Service",
                                    initial_capital_cr=500.0, ship_ids=[SHIP])
                company = world.companies.companies[created["company"]["company_id"]]
                wallet = company.wallet_id

            started_ns = clock.sim_time_ns
            started_wall = perf_counter()
            fuel_before = node.engineering.main_fuel_kg
            first_entry = len(trade.money_ledger)
            downtime_s = 0.0

            async def rendezvous(target):
                result = await api(SHIP_PATH + "/rendezvous", target_id=target,
                                   advance=True, session=f"{CAPTAIN}:http")
                self.assertTrue(result["reached"], result)

            async def freight(action):
                return await api(SHIP_PATH + "/trade", action=action, contract_id=ICE)

            async def rotation(action, manifest):
                return await api(SHIP_PATH + "/passengers/action", action=action, manifest_id=manifest)

            async def fleet(action, **fields):
                return await api(SHIP_PATH + "/fleet-ops/action", action=action, **fields)

            if style == "freight":
                await api(f"/api/v2/contracts/{ICE}/accept", ship_id=SHIP)
                await freight("load_contract")
                world.advance_by_seconds(60)
            elif style == "company":
                pax = await api(SHIP_PATH + "/passengers")
                service = next(m for m in pax["available_services"] if m["service_code"] == "CERES-ROT-OUT")
                self.assertEqual(service["route_pace"], "Local job")
                manifest = service["manifest_id"]
                await rotation("accept", manifest)
                await rotation("board", manifest)
            elif style == "science":
                ops = await api(SHIP_PATH + "/fleet-ops")
                survey = next(s for s in ops["surveys"] if s["code"] == "SCI-CERES-PLUME")
                sid = survey["survey_id"]
                await fleet("accept_survey", survey_id=sid)
                await rendezvous(survey["rendezvous_target_id"])
                await fleet("collect_sample", survey_id=sid)
                transmitted = await fleet("transmit_data", survey_id=sid, command_id="a6-transmit")
                self.assertEqual(transmitted["settled_minor"], round(survey["transmit_payout_cr"] * CURRENCY_MINOR_PER_CR))
                self.assertEqual(await fleet("transmit_data", survey_id=sid, command_id="a6-transmit"),
                                 {**transmitted, "replayed": True})
                refreshed = await api(SHIP_PATH + "/fleet-ops")
                self.assertGreater(refreshed["public_survey_resample_s"], 0)
                self.assertFalse(any(s["code"] == survey["code"] and s["status"] == "OFFERED"
                                     for s in refreshed["surveys"]))
            elif style == "racing":
                await fleet("enter_race", circuit_id=CIRCUIT)
                for _ in range(3):
                    ops = await api(SHIP_PATH + "/fleet-ops")
                    await rendezvous(ops["active_race"]["next_gate_target_id"])
                ops = await api(SHIP_PATH + "/fleet-ops")
                self.assertIsNone(ops["active_race"])
                self.assertEqual(ops["race_leaderboard"][0]["medal"], "BRONZE")
                cooldown = await api(SHIP_PATH + "/fleet-ops/action", expect=409,
                                     action="enter_race", circuit_id=CIRCUIT)
                self.assertEqual(cooldown["reason"], "circuit_purse_cooldown")
                run = next(iter(world.phase_b.race_runs.values()))
                unused_purse = next(e for e in trade.money_ledger if e["settlement_ref"].startswith("race_unused_escrow:"))
                self.assertEqual(unused_purse["credit_wallet"], run.purse_wallet_id)
                self.assertEqual(run.prize_escrow_minor, 0)

            if style in {"freight", "company"}:
                proposal = await api(SHIP_PATH + "/plans", dest_station_id=HIGH)
                plan = next(p for p in proposal["candidates"] if p["profile_name"] == "BALANCED")
                await api(f"/api/v2/plans/{plan['plan_id']}/approve",
                          candidate_hash=plan["candidate_hash"], allow_offline_execution=True)
                departed = clock.sim_time_ns
                for _ in range(18):
                    world.advance_by_seconds(1200)
                    if node.docked_station_id == HIGH:
                        break
                self.assertEqual(node.docked_station_id, HIGH)
                downtime_s = (clock.sim_time_ns - departed) / NS_PER_SECOND
                if style == "freight":
                    await freight("deliver_contract")
                    world.advance_by_seconds(60)
                    self.assertEqual(trade.contracts[ICE].status, "COMPLETED")
                else:
                    await rotation("disembark", manifest)
                    self.assertEqual(world.passengers.manifests[manifest].status, "COMPLETED")

            burned = max(0.0, fuel_before - node.engineering.main_fuel_kg)
            if node.docked_station_id and burned >= 0.1:
                await api(SHIP_PATH + "/services", service="refuel_main", amount_kg=round(burned, 3))
                world.advance_by_seconds(60)
                self.assertGreaterEqual(node.engineering.main_fuel_kg, fuel_before - 0.01)

            entries = trade.money_ledger[first_entry:]
            player_wallets = {wallet, account_wallet}
            credits = sum(
                e["amount_minor"] for e in entries
                if e["credit_wallet"] in player_wallets and e["debit_wallet"] not in player_wallets
            )
            debits = sum(
                e["amount_minor"] for e in entries
                if e["debit_wallet"] in player_wallets and e["credit_wallet"] not in player_wallets
            )
            payout_prefix = {
                "freight": "contract_payout:", "company": "pax_payout:",
                "science": "sci_pay:", "racing": "race_win:",
            }
            payouts = [e for e in entries if e["settlement_ref"].startswith(payout_prefix[style])]
            self.assertEqual(len(payouts), 1, entries)
            self.assertEqual(payouts[0]["credit_wallet"], wallet)
            self.assertTrue(trade.reconcile_ledger()["ok"])
            unreplaced = max(0.0, fuel_before - node.engineering.main_fuel_kg)
            fuel_price = trade.unit_price_minor(node.docked_station_id or LOW, "main_fuel_kg")
            reserve_minor = round(unreplaced * MINOR_PER_UNIT) * fuel_price // MINOR_PER_UNIT
            if style == "freight":
                self.assertGreater(credits - debits - reserve_minor, 0)
            print(json.dumps({
                "seed": seed, "career": style, "drive": starter_drive,
                "payout_cr": payouts[0]["amount_minor"] / CURRENCY_MINOR_PER_CR,
                "cash_expense_cr": debits / CURRENCY_MINOR_PER_CR,
                "cash_net_cr": (credits - debits) / CURRENCY_MINOR_PER_CR,
                "fuel_kg": round(burned, 2), "fuel_reserve_cr": reserve_minor / CURRENCY_MINOR_PER_CR,
                "net_after_reserve_cr": (credits - debits - reserve_minor) / CURRENCY_MINOR_PER_CR,
                "sim_minutes": round((clock.sim_time_ns - started_ns) / NS_PER_SECOND / 60, 2),
                "unattended_sim_minutes": round(downtime_s / 60, 2),
                "script_wall_s": round(perf_counter() - started_wall, 2),
            }), flush=True)

    async def test_career_matrix(self):
        seeds = SEEDS if os.environ.get("SOL_A6_FULL") == "1" else SEEDS[:1]
        for seed in seeds:
            for style in ("freight", "science", "company", "racing"):
                with self.subTest(seed=seed, style=style):
                    await self.run_career(seed, style)

    async def test_default_starter_freight_remains_viable(self):
        await self.run_career(SEEDS[0], "freight", "ceres_courier_ntr")

    async def test_race_rejected_without_charging_if_sponsor_cannot_fund(self):
        async with self.career(SEEDS[0]) as (world, api, _, _, _):
            trade = world.trade
            wallet = trade.account_wallet_id(CAPTAIN)
            before = trade.wallets[wallet]["balance_minor"]
            ledger_length = len(trade.money_ledger)
            trade.ensure_wallet("a6_unfunded_sponsor", initial_minor=0)
            with patch.object(world.phase_b, "_funding_wallet_id", return_value="a6_unfunded_sponsor"):
                denied = await api(SHIP_PATH + "/fleet-ops/action", expect=409,
                                   action="enter_race", circuit_id=CIRCUIT)
            self.assertEqual(denied["reason"], "prize_pool_unavailable")
            self.assertEqual(trade.wallets[wallet]["balance_minor"], before)
            self.assertEqual(len(trade.money_ledger), ledger_length)
            self.assertFalse(world.phase_b.race_runs)

    @unittest.skipUnless(os.environ.get("SOL_A6_CLIENTS") == "1", "opt-in live Chrome and Godot")
    async def test_live_client_coaching(self):
        async with self.career(SEEDS[0]) as (world, _, base, token, folder):
            initial_epoch = world.runtime.clock.sim_time_ns
            initial_deadline = world.trade.contracts[ICE].deadline_ns
            chrome_bin = shutil.which("google-chrome") or shutil.which("chromium")
            self.assertIsNotNone(chrome_bin)
            async with chrome(chrome_bin, folder, "a6-freight") as browser:
                await browser.navigate(f"{base}/universe#token={token}&ship={SHIP}")
                await browser.text("#puStreamPill", "WS v4 LIVE")
                await browser.button("FULL MARKET & FREIGHT", "#puModeMarketBtn")
                await browser.wait(
                    f"Array.from(document.getElementById('puContractSelect').options).some(o => o.value === '{ICE}')",
                    "starter freight available",
                )
                await browser.evaluate(f"""(() => {{
                    const select = document.getElementById('puContractSelect');
                    select.value = '{ICE}';
                    select.dispatchEvent(new Event('change'));
                }})()""")
                await browser.text("#puContractCard", "Local job")
                await browser.text("#puContractCard", " reserve.")
                for mode, expected, removed in (
                    ("demanding", "Loaded leg and queues", " reserve."),
                    ("off", "issuer needs the cargo", "Loaded leg and queues"),
                ):
                    await browser.evaluate(f"""(() => {{
                        const select = document.getElementById('puFreightCoaching');
                        select.value = '{mode}';
                        select.dispatchEvent(new Event('change'));
                    }})()""")
                    await browser.text("#puContractCard", expected)
                    self.assertFalse(await browser.evaluate(
                        f"document.getElementById('puContractCard').innerText.includes({json.dumps(removed)})"
                    ))
                self.assertFalse(browser.errors, browser.errors)

            godot = shutil.which("godot") or shutil.which("godot4")
            self.assertIsNotNone(godot)
            cockpit = Path(__file__).resolve().parents[1] / "cockpit"
            process = await asyncio.create_subprocess_exec(
                godot, "--headless", "--path", str(cockpit),
                "--script", "res://tests/run_a6_freight_coaching.gd",
                env={**os.environ, "XDG_DATA_HOME": str(folder / "data"),
                     "XDG_CONFIG_HOME": str(folder / "config"),
                     "PU_TEST_URL": base, "PU_TEST_TOKEN": token, "PU_TEST_SHIP": SHIP},
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            )
            try:
                output, _ = await asyncio.wait_for(process.communicate(), 35)
            finally:
                if process.returncode is None:
                    process.terminate()
                    await process.wait()
            self.assertEqual(process.returncode, 0, output.decode())
            self.assertIn("PASS native Main Menu", output.decode())
            self.assertEqual(world.runtime.clock.sim_time_ns, initial_epoch)
            self.assertEqual(world.trade.contracts[ICE].deadline_ns, initial_deadline)


    def test_three_day_npc_economy_and_restart(self):
        with tempfile.TemporaryDirectory(prefix="sol-a6-soak-") as temp:
            db = Path(temp) / "soak.sqlite"
            world, _ = ceres_world.create_sol_universe(db, seed=SEEDS[0], npc_count=6)
            world.runtime.start()
            schema = world.store.conn.execute("PRAGMA user_version").fetchone()[0]
            try:
                for day in range(1, 4):
                    for _ in range(4):
                        world.advance_by_seconds(6 * 3600)
                    if day == 2:
                        epoch = world.runtime.clock.sim_time_ns
                        world.close(clean_shutdown=True)
                        world = ceres_world.open_ceres_universe(db)
                        self.assertEqual(world.runtime.clock.sim_time_ns, epoch)
                        world.runtime.start()
                    ledger = world.trade.reconcile_ledger()
                    self.assertTrue(ledger["ok"], ledger)
                    self.assertEqual(world.store.conn.execute("PRAGMA user_version").fetchone()[0], schema)
                    for station in (LOW, HIGH, "hygiea_shipyard", "titan_industrial_hub"):
                        bulletin = build_hub_bulletin(world.trade, station, world=world)
                        self.assertTrue(bulletin["open_contracts"], bulletin)
                        self.assertNotIn("refuel_main", bulletin["halted_services"], bulletin)
                self.assertTrue(world.trade.custody_receipts)
                self.assertTrue(world.trade.money_ledger)
            finally:
                world.close(clean_shutdown=True)
