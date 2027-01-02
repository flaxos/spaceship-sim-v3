"""Living Sol Phase 6 / Track I (ADR-168): Full Android/Native Civilian & Connect Parity + Hardening Closure."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.ephemeris import CATALOGUE_VERSION_CERES
from flight_lab.universe.trade import CURRENCY_MINOR_PER_CR
from flight_lab.ws_client import http_json
from tests.test_ceres_freight_midflight import GODOT, ROOT, serve
from tests.test_ls02_freight_economy_and_career_depth import _move_and_dock


NODE = shutil.which("node")


class Phase6HardeningAndContractsTests(unittest.TestCase):
    def test_01_asyncapi_v2_and_openapi_v2_valid_and_synced(self) -> None:
        async_spec = json.loads((ROOT / "docs" / "asyncapi_v2.json").read_text(encoding="utf-8"))
        self.assertEqual(async_spec.get("asyncapi"), "3.0.0")
        self.assertGreaterEqual(str(async_spec.get("info", {}).get("version", "")), "2.1.0")
        channels = async_spec.get("channels", {})
        self.assertIn("/ws/v2/stream", channels)
        self.assertIn("/ws/v1/stream", channels)
        v2_msgs = channels["/ws/v2/stream"].get("messages", {})
        self.assertIn("pu_passenger_services", v2_msgs["hello"]["summary"])
        self.assertIn("4429", v2_msgs["auth"]["summary"])
        self.assertIn("company_route_leg_completed", v2_msgs["event"]["summary"])

        open_spec = json.loads((ROOT / "docs" / "openapi_v2.json").read_text(encoding="utf-8"))
        self.assertIn("/api/v2/ships/{id}/passengers/action", open_spec.get("paths", {}))
        self.assertIn("/api/v2/companies/{company_id}/action", open_spec.get("paths", {}))

    def test_02_universe_js_ws_backoff_jitter_and_per_request_busy_sweep(self) -> None:
        src = (ROOT / "web_cockpit" / "js" / "pages" / "universe.js").read_text(encoding="utf-8")
        self.assertIn("closeCode === 4401 || closeCode === 4403", src)
        self.assertIn("closeCode === 4429 || closeCode === 429", src)
        self.assertIn("jitterFactor", src)
        self.assertIn("dataset.puBusyTimeout", src)

        if NODE:
            # Execute the real JS syntax check & verify scheduleWsReconnect + sweepStaleBusyButtons logic
            chk = subprocess.run([NODE, "--check", str(ROOT / "web_cockpit" / "js" / "pages" / "universe.js")], capture_output=True, text=True)
            self.assertEqual(chk.returncode, 0, chk.stderr)

            # Behavioral JS unit probe for jittered backoff, 4401 halt, 4429 elevated floor, and per-request busy timeout
            probe = r"""
const fs = require('fs');
const src = fs.readFileSync('web_cockpit/js/pages/universe.js', 'utf8');
const fnSweep = src.match(/function sweepStaleBusyButtons\(\) \{[\s\S]*?\n\}/)[0];
const fnSched = src.match(/function scheduleWsReconnect\([\s\S]*?\n\}/)[0];
let scheduled = [];
let statusMsgs = [];
let wsReconnectTimer = null, wsIntentionalClose = false, token = 'tok', authRejected = false, wsRetryAttempt = 0, wsRecovering = false, activeShipId = 'hesper_01';
const els = { puStreamPill: { textContent: '', className: '' } };
const $ = (id) => els[id] || null;
const setStatusMsg = (m, err) => statusMsgs.push({ m, err });
const syncAuthModalStatus = () => {};
const connectWs = () => {};
const setTimeout = (_fn, ms) => { scheduled.push(ms); return 1; };
const now = Date.now();
const fakeBtns = [
  { disabled: true, dataset: { puBusy: '1', puBusySince: String(now - 5000), puBusyTimeout: '3000' } },
  { disabled: true, dataset: { puBusy: '1', puBusySince: String(now - 5000), puBusyTimeout: '20000' } },
];
const document = { querySelectorAll: () => fakeBtns };
eval(fnSweep + '\n' + fnSched);

sweepStaleBusyButtons();
if (fakeBtns[0].disabled !== false || fakeBtns[0].dataset.puBusy !== undefined) throw new Error('short-timeout busy button was not swept');
if (fakeBtns[1].disabled !== true || fakeBtns[1].dataset.puBusy !== '1') throw new Error('long-timeout busy button was swept prematurely');

// 4401 auth rejection must NOT schedule reconnect
scheduleWsReconnect('hesper_01', { closeCode: 4401 });
if (scheduled.length !== 0) throw new Error('4401 scheduled reconnect unexpectedly');
if (els.puStreamPill.textContent !== 'Auth required') throw new Error('4401 pill mismatch: ' + els.puStreamPill.textContent);

// 4429 rate limit must schedule elevated jittered backoff (8000..12000 ms for first attempt)
scheduleWsReconnect('hesper_01', { closeCode: 4429 });
if (scheduled.length !== 1 || scheduled[0] < 8000 || scheduled[0] > 12000) {
  throw new Error('4429 backoff out of jittered range: ' + JSON.stringify(scheduled));
}
if (els.puStreamPill.textContent !== 'Backoff') throw new Error('4429 pill mismatch: ' + els.puStreamPill.textContent);
console.log('JS_HARDENING_OK', scheduled[0]);
"""
            res = subprocess.run([NODE, "-e", probe], cwd=str(ROOT), capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("JS_HARDENING_OK", res.stdout)


@unittest.skipUnless(GODOT, "Native Godot required")
class Phase6LiveGodotMobileParityTests(unittest.IsolatedAsyncioTestCase):
    async def test_03_live_mobile_hud_invite_redeem_return_offer_wallet_events_mining_parity(self) -> None:
        """Exercise newly added mobile Connect invite redemption, Trade return offer, Service shipyard/hangar/refinery, Career wallet/receipts, Events pause, and Mining rendezvous directly from headless Godot --mobile-ui 1."""
        with tempfile.TemporaryDirectory(prefix="p6_mobile_parity_") as tmp:
            folder = Path(tmp)
            db = folder / "phase6_parity.db"
            world, creds = create_ceres_universe(db, seed=6006, catalogue_version=CATALOGUE_VERSION_CERES, npc_count=0)
            cap_id = creds["accounts"]["captain"]["account_id"]
            cap_tok = creds["accounts"]["captain"]["token"]
            adm_id = creds["accounts"]["admin"]["account_id"]
            adm_tok = creds["accounts"]["admin"]["token"]

            # Ensure acc_pilot2 exists so mobile wallet transfer has a real recipient
            if not world.auth.get_account("acc_pilot2"):
                world.auth.create_account("acc_pilot2", "Pilot Two")

            # Complete outbound ctr_ceres_water_01 to ceres_high_depot so direct_backhaul return offer is live on TRADE!
            self.assertTrue(
                world.trade.accept_contract(contract_id="ctr_ceres_water_01", ship_id="hesper_01", principal_id=cap_id)["ok"]
            )
            self.assertTrue(
                world.trade.execute_trade(ship_id="hesper_01", principal_id=cap_id, action="load_contract", contract_id="ctr_ceres_water_01")["ok"]
            )
            world.advance_by_seconds(60.0)
            _move_and_dock(world, "hesper_01", "ceres_high_depot")
            self.assertTrue(
                world.trade.execute_trade(ship_id="hesper_01", principal_id=cap_id, action="deliver_contract", contract_id="ctr_ceres_water_01")["ok"]
            )
            world.advance_by_seconds(60.0)

            # Mint single-use invite code with hesper_01 crew grant
            inv = world.auth.create_invitation(adm_id, target_role="MEMBER")
            self.assertTrue(inv.get("ok"), inv)
            inv_code = inv["invite_code"]
            world.runtime.config.setdefault("pu_invite_grants", {})[inv["invite_id"]] = {
                "ship_id": "hesper_01",
                "crew_roles": ["HELM", "ENGINEERING", "OPS"],
            }
            world.persist(create_checkpoint=False)
            p2_wid = world.trade.account_wallet_id("acc_pilot2")
            p2_before_minor = int(world.trade.wallets[p2_wid]["balance_minor"])
            world.close(clean_shutdown=True)

            async with serve(db, rate=1) as (_, url, _):
                proc = await asyncio.create_subprocess_exec(
                    GODOT,
                    "--headless",
                    "--rendering-method",
                    "gl_compatibility",
                    "--path",
                    str(ROOT / "cockpit"),
                    "--script",
                    "res://tests/test_phase6_android_parity_ui.gd",
                    "--",
                    "--mobile-ui",
                    "1",
                    env={
                        **os.environ,
                        "XDG_DATA_HOME": str(folder / "godot"),
                        "SSV3_TEST_PU_URL": url,
                        "SSV3_TEST_PU_TOKEN": cap_tok,
                        "SSV3_TEST_INVITE_CODE": inv_code,
                    },
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                )
                try:
                    output, _ = await asyncio.wait_for(proc.communicate(), 45)
                finally:
                    if proc.returncode is None:
                        proc.kill()
                        await proc.wait()
                log = output.decode(errors="replace")
                self.assertEqual(proc.returncode, 0, log)
                self.assertNotIn("SCRIPT ERROR", log)
                for tag in (
                    "PHASE6_CONNECT_INVITE_OK",
                    "PHASE6_TRADE_RETURN_OK",
                    "PHASE6_SERVICE_SHIPYARD_OK",
                    "PHASE6_CAREER_WALLET_OK",
                    "PHASE6_EVENTS_PAUSE_OK",
                    "PHASE6_MINING_RDV_OK",
                ):
                    self.assertIn(tag, log)

                # Verify authoritative Python server state for EVERY mobile mutation!
                c_inv, _, invs = await asyncio.to_thread(http_json, f"{url}/api/v2/admin/invites", token=adm_tok)
                self.assertEqual(c_inv, 200, invs)
                redeemed = [i for i in invs.get("invites", []) if i.get("invite_id") == inv["invite_id"]]
                self.assertTrue(redeemed and redeemed[0].get("redeemed_by"), invs)

                c_ctr, _, ctrs = await asyncio.to_thread(http_json, f"{url}/api/v2/contracts", token=cap_tok)
                self.assertEqual(c_ctr, 200, ctrs)
                active_on_hesper = [
                    c for c in ctrs.get("contracts", [])
                    if c.get("assigned_ship_id") == "hesper_01" and c.get("status") in ("ACCEPTED", "IN_PROGRESS")
                ]
                self.assertTrue(active_on_hesper, ctrs)
                self.assertEqual(active_on_hesper[0].get("dest_station_id"), "ceres_low_depot")

                c_car, _, car = await asyncio.to_thread(http_json, f"{url}/api/v2/career", token=cap_tok)
                self.assertEqual(c_car, 200, car)
                self.assertTrue(
                    any(r.get("kind") == "CREW_PAYMENT" for r in car.get("recent_receipts", [])),
                    car.get("recent_receipts"),
                )

                c_ev, _, evs = await asyncio.to_thread(http_json, f"{url}/api/v2/events", token=cap_tok)
                self.assertEqual(c_ev, 200, evs)
                self.assertFalse(evs.get("enabled", True), evs)

                c_st, _, st = await asyncio.to_thread(http_json, f"{url}/api/v2/ships/hesper_01/state", token=cap_tok)
                self.assertEqual(c_st, 200, st)
                self.assertFalse(st.get("orbital_state", {}).get("docked_station_id"))

            # Verify zero-sum wallet credit to acc_pilot2 persisted in SQLite!
            w2 = open_ceres_universe(db)
            try:
                p2_after_minor = int(w2.trade.wallets[w2.trade.account_wallet_id("acc_pilot2")]["balance_minor"])
                self.assertEqual(p2_after_minor, p2_before_minor + 150 * CURRENCY_MINOR_PER_CR)
                self.assertTrue(w2.trade.reconcile_ledger()["ok"], w2.trade.reconcile_ledger())
            finally:
                w2.close(clean_shutdown=True)


if __name__ == "__main__":
    unittest.main()
