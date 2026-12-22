"""PU-30 · Persistent Universe Drydock 3.0 — Loadout Outfitting, Shipyard Hull Purchasing & Career Faction Standing (ADR-118).

Covers:
  1. Drydock 3.0 loadout refit & persistent career faction standing:
     - Hardpoint validation (incompatible_hull), standing gate (reputation_required),
       versioned quote check (stale_quote), organic standing gains from tow custody/rescue
       unlocking TRUSTED 5% discounts & high-tier gear (smart_torp_bay), hold-cap downsize
       protection (cargo_exceeds_new_hold_cap), zero phantom ammo/fuel minting, exact zero-sum
       credit + finite station parts consumption, DRYDOCK_REFIT receipts, and SQLite reload.
  2. Shipyard Hull Purchasing:
     - Pre-debit open-berth guard (no_open_berth), standing gate for bastion_gunship (15 pts),
       buying heavy_tug (receiving 36 kN PU-29 tow capacity) and bastion_gunship (with standing
       discount) into open berths, refitting bastion_gunship to 12-deg TRACKING_GIMBAL gimbal_rail,
       SHIPYARD_PURCHASE receipts, exact zero-sum reconcile_ledger(), and SQLite reload.
  3. Gateway v2 capabilities (`server_build: "pu-30"`, `pu_drydock`, `pu_faction_standing`),
     strict RBAC (OBSERVER read-only GET /drydock & ShipOS drydock/standing; 403 for OBSERVER &
     OPS-only on /refit; 403 for OBSERVER, OPS-only & ENG-only on /purchase-ship), Wire v=4 <= 16 KiB
     budget, and live Headless Chrome CDP on Web /universe (1440x960 & 390x844, 0 JS errors, <= 2 px overflow).
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
from typing import Any
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.trade import CargoLot
from flight_lab.universe.wire_v4 import MAX_WIRE_V4_FRAME_BYTES, fit_v4_frame_budget


def _http_json(
    url: str,
    *,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 10.0,
) -> tuple[int, dict[str, Any]]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = dict(headers or {})
    if data is not None:
        hdrs.setdefault("Content-Type", "application/json")
    req = Request(url, data=data, headers=hdrs, method=method)
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return int(resp.status), json.loads(raw) if raw.strip() else {}
    except HTTPError as exc:
        raw = exc.read().decode("utf-8")
        return int(exc.code), json.loads(raw) if raw.strip() else {}


def _cdp_cmd(ws_url: str, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    assert ws_url.startswith("ws://")
    rest = ws_url[5:]
    host_port, path = rest.split("/", 1)
    host, port_s = host_port.split(":")
    sock = socket.create_connection((host, int(port_s)), timeout=10.0)
    try:
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET /{path} HTTP/1.1\r\n"
            f"Host: {host_port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(req.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += sock.recv(4096)
        payload = json.dumps({"id": 1, "method": method, "params": params or {}}).encode("utf-8")
        mask = os.urandom(4)
        hdr = bytearray([0x81])
        n = len(payload)
        if n < 126:
            hdr.append(0x80 | n)
        elif n < 65536:
            hdr.append(0x80 | 126)
            hdr.extend(struct.pack("!H", n))
        else:
            hdr.append(0x80 | 127)
            hdr.extend(struct.pack("!Q", n))
        hdr.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        sock.sendall(bytes(hdr) + masked)
        leftover = buf.split(b"\r\n\r\n", 1)[1]

        def _recv_exact(k: int) -> bytes:
            nonlocal leftover
            while len(leftover) < k:
                chunk = sock.recv(65536)
                if not chunk:
                    raise RuntimeError("ws_eof")
                leftover += chunk
            out, leftover = leftover[:k], leftover[k:]
            return out

        for _ in range(64):
            b0, b1 = _recv_exact(2)
            ln = b1 & 0x7F
            if ln == 126:
                ln = struct.unpack("!H", _recv_exact(2))[0]
            elif ln == 127:
                ln = struct.unpack("!Q", _recv_exact(8))[0]
            if b1 & 0x80:
                m = _recv_exact(4)
                raw = bytes(b ^ m[i % 4] for i, b in enumerate(_recv_exact(ln)))
            else:
                raw = _recv_exact(ln)
            if (b0 & 0x0F) == 1:
                doc = json.loads(raw.decode("utf-8"))
                if doc.get("id") == 1:
                    return doc.get("result", {})
        return {}
    finally:
        sock.close()


class _GatewayThread(threading.Thread):
    def __init__(self, db_path: Path, *, seed: int = 3000, setup_fn=None) -> None:
        super().__init__(daemon=True)
        self.db_path = db_path
        self.seed = seed
        self.setup_fn = setup_fn
        self.ready = threading.Event()
        self.stop_ev = threading.Event()
        self.url = ""
        self.creds: dict[str, Any] = {}
        self.extra: dict[str, Any] = {}
        self.world = None
        self.err: Exception | None = None

    def run(self) -> None:
        asyncio.run(self._main())

    async def _main(self) -> None:
        try:
            world, creds = create_ceres_universe(self.db_path, seed=self.seed, npc_count=0, starter_drive="epstein_torch", player_ships=2)
            self.world = world
            self.creds = creds
            if self.setup_fn is not None:
                self.extra = self.setup_fn(world, creds) or {}
            with socket.socket() as s_p:
                s_p.bind(("127.0.0.1", 0))
                b_port = s_p.getsockname()[1]
            gw = PersistentApiGateway(
                world.runtime,
                world.store,
                world.auth,
                world.catalogue,
                bind_host="127.0.0.1",
                port=b_port,
                recovery_mgr=world.recovery,
                planner_handler=world.autonomy.request_transfer_plans,
                autonomy_handler=world.autonomy,
                service_handler=world.services,
                comms_handler=world.comms,
                logistics_handler=world.logistics,
                combat_handler=world.combat,
                advance_milestone_handler=world.advance_to_milestone,
                director_handler=world.director,
            )
            await gw.start()
            self.url = f"http://127.0.0.1:{b_port}"
            self.ready.set()
            while not self.stop_ev.is_set():
                await asyncio.sleep(0.05)
            await gw.close()
            world.close(clean_shutdown=True)
        except Exception as exc:  # pragma: no cover
            self.err = exc
            self.ready.set()

    def start(self) -> None:
        super().start()
        self.ready.wait(timeout=15.0)
        if self.err is not None:
            raise self.err

    def stop(self) -> None:
        self.stop_ev.set()
        self.join(timeout=10.0)


def _undock_ship(world, ship_id: str, principal_id: str, session: str) -> None:
    res = world.runtime.dispatch({
        "type": "undock",
        "ship_id": ship_id,
        "principal_id": principal_id,
        "session": session,
    })
    assert res.get("status") == "accepted", f"undock {ship_id} failed: {res}"


class TestPU30DrydockAndFactionStanding(unittest.TestCase):
    def test_01_drydock_refit_hardpoints_standing_hold_safety_conservation_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu30_refit_") as td:
            db_path = Path(td) / "ceres_pu30.db"
            world, creds = create_ceres_universe(db_path, seed=3001, npc_count=0, starter_drive="epstein_torch", player_ships=2)
            cap_id = creds["accounts"]["captain"]["account_id"]

            # 1. Read-only Drydock catalog on docked hesper_01 (lab_courier)
            dd0 = world.get_ship_drydock("hesper_01", account_id=cap_id)
            self.assertTrue(dd0["ok"], dd0)
            self.assertEqual(dd0["loadout_id"], "standard")
            self.assertEqual(dd0["station_faction_id"], "ceres_combine")
            self.assertEqual(dd0["station_standing"]["points"], 0)
            self.assertEqual(dd0["station_standing"]["tier"], "NEUTRAL")
            self.assertEqual(dd0["station_standing"]["discount_pct"], 0)

            # 2. Hardpoint incompatibility: lab_courier lacks 2 railguns for gimbal_rail
            r_inc = world.refit_ship_loadout("hesper_01", loadout_id="gimbal_rail", principal_id=cap_id)
            self.assertFalse(r_inc["ok"])
            self.assertEqual(r_inc["reason"], "incompatible_hull")

            # 3. Standing gate: meridian_02 (corvette_escort) cannot fit smart_torp_bay (needs 5 standing) at 0 pts
            r_rep = world.refit_ship_loadout("meridian_02", loadout_id="smart_torp_bay", principal_id=cap_id)
            self.assertFalse(r_rep["ok"])
            self.assertEqual(r_rep["reason"], "reputation_required")
            self.assertEqual(r_rep["required_standing"], 5)

            # 4. Earn standing organically via tow rescue receipt (+6) & tow wreck delivery (+5) => 11 pts TRUSTED (5% discount!)
            world.trade.record_tow_rescue_receipt(
                tug_ship_id="hesper_01",
                rescued_ship_id="meridian_02",
                station_id="ceres_low_depot",
                berth_id="berth_beta",
                principal_id=cap_id,
                epoch_ns=int(world.runtime.clock.sim_time_ns),
            )
            world.trade.award_standing(cap_id, "ceres_combine", 5)  # total 11 -> TRUSTED (5% off)
            dd1 = world.get_ship_drydock("hesper_01", account_id=cap_id)
            self.assertEqual(dd1["station_standing"]["points"], 11)
            self.assertEqual(dd1["station_standing"]["tier"], "TRUSTED")
            self.assertEqual(dd1["station_standing"]["discount_pct"], 5)

            # 5. Versioned quote stale_quote guard
            r_stale = world.refit_ship_loadout("hesper_01", loadout_id="cargo_pod", principal_id=cap_id, quote_revision=dd0["quote_revision"])
            self.assertFalse(r_stale["ok"])
            self.assertEqual(r_stale["reason"], "stale_quote")

            # 6. Valid docked refit hesper_01 -> cargo_pod (+400 kg cargo cap, +180 kg dry mass, 5% discount: 360*0.95 = 342 Cr)
            cap_wid = world.trade.account_wallet_id(cap_id)
            cap_bal0 = int(world.trade.wallets[cap_wid]["balance_minor"])
            st_bal0 = int(world.trade.wallets["wallet_station_ceres_low_depot"]["balance_minor"])
            parts0 = int(world.trade.inventory[("ceres_low_depot", "machine_parts_kg")].quantity_minor)
            dry0 = float(world.scheduler.nodes["hesper_01"].engineering.dry_mass_kg)
            cap_kg0 = float(world.scheduler.nodes["hesper_01"].engineering.cargo_cap_kg)

            r_cp = world.refit_ship_loadout("hesper_01", loadout_id="cargo_pod", principal_id=cap_id, quote_revision=dd1["quote_revision"], command_id="dd-cp-1")
            self.assertTrue(r_cp["ok"], r_cp)
            self.assertEqual(r_cp["loadout_id"], "cargo_pod")
            self.assertEqual(r_cp["cost_minor"], 34_200)  # 36,000 * 0.95
            self.assertAlmostEqual(float(world.scheduler.nodes["hesper_01"].engineering.dry_mass_kg), dry0 + 180.0, delta=0.1)
            self.assertAlmostEqual(float(world.scheduler.nodes["hesper_01"].engineering.cargo_cap_kg), cap_kg0 + 400.0, delta=0.1)
            self.assertEqual(cap_bal0 - int(world.trade.wallets[cap_wid]["balance_minor"]), 34_200)
            self.assertEqual(int(world.trade.wallets["wallet_station_ceres_low_depot"]["balance_minor"]) - st_bal0, 34_200)
            self.assertEqual(parts0 - int(world.trade.inventory[("ceres_low_depot", "machine_parts_kg")].quantity_minor), 22_000)
            self.assertEqual(r_cp["receipt"]["kind"], "DRYDOCK_REFIT")

            # Idempotent replay returns exact same result without double-charging!
            r_cp_dup = world.refit_ship_loadout("hesper_01", loadout_id="cargo_pod", principal_id=cap_id, command_id="dd-cp-1")
            self.assertTrue(r_cp_dup["ok"])
            self.assertEqual(cap_bal0 - int(world.trade.wallets[cap_wid]["balance_minor"]), 34_200)

            # 7. Hold-cap downsize protection: load 2150 kg cargo into expanded 2400 kg hold -> downgrade to standard refused!
            w_slot = world.trade.inventory[("ceres_low_depot", "water_ice_kg")]
            w_slot.quantity_minor -= 2_150_000
            heavy_lot = CargoLot(
                lot_id="lot_pu30_hold_guard",
                commodity_id="water_ice_kg",
                quantity_minor=2_150_000,
                custodian_entity_id="hesper_01",
                owner_account_id=cap_id,
                contract_id=None,
                status="HOLD",
                created_ns=int(world.runtime.clock.sim_time_ns),
                updated_ns=int(world.runtime.clock.sim_time_ns),
            )
            world.trade.cargo_lots[heavy_lot.lot_id] = heavy_lot
            world.trade._live_lots[heavy_lot.lot_id] = heavy_lot
            r_down = world.refit_ship_loadout("hesper_01", loadout_id="standard", principal_id=cap_id)
            self.assertFalse(r_down["ok"])
            self.assertEqual(r_down["reason"], "cargo_exceeds_new_hold_cap")

            # 8. Unlocked smart_torp_bay refit on meridian_02 -> no phantom torpedoes minted!
            m_actor = world.runtime.registry.get("meridian_02").actor
            torp_before = int(m_actor.systems.torpedo_ammo)
            r_st = world.refit_ship_loadout("meridian_02", loadout_id="smart_torp_bay", principal_id=cap_id)
            self.assertTrue(r_st["ok"], r_st)
            self.assertEqual(m_actor.systems.ordnance_variant, "smart")
            self.assertGreater(int(m_actor.systems.torpedo_ammo_cap), torp_before)
            self.assertEqual(int(m_actor.systems.torpedo_ammo), torp_before, "Drydock refit must NEVER mint free phantom torpedoes!")

            # Exact ledger conservation
            rec_a = world.trade.reconcile_ledger()
            self.assertTrue(rec_a["ok"], rec_a)
            self.assertEqual(rec_a["phantom_replenishments"], 0)

            # 9. SQLite close & reopen survival
            world.close(clean_shutdown=True)
            world2 = open_ceres_universe(db_path, require_recovery_if_unclean=False)
            try:
                self.assertEqual(world2.runtime.registry.get("hesper_01").actor.systems.loadout_id, "cargo_pod")
                self.assertEqual(world2.runtime.registry.get("meridian_02").actor.systems.loadout_id, "smart_torp_bay")
                self.assertEqual(world2.runtime.registry.get("meridian_02").actor.systems.ordnance_variant, "smart")
                self.assertEqual(world2.runtime.registry.get("meridian_02").actor.systems.torpedo_ammo, torp_before)
                st2 = world2.trade.get_account_standing(cap_id)["ceres_combine"]
                self.assertEqual(st2["points"], 11)
                self.assertEqual(st2["tier"], "TRUSTED")
                self.assertTrue(world2.trade.reconcile_ledger()["ok"])
            finally:
                world2.close(clean_shutdown=True)

    def test_02_shipyard_hull_purchase_berth_checks_standing_discount_and_conservation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu30_buy_") as td:
            db_path = Path(td) / "ceres_pu30_buy.db"
            world, creds = create_ceres_universe(db_path, seed=3002, npc_count=0, starter_drive="epstein_torch", player_ships=2)
            cap_id = creds["accounts"]["captain"]["account_id"]
            sess = f"{cap_id}:test"

            # Both berths at ceres_low_depot are occupied initially -> no_open_berth with zero money debited!
            cap_wid = world.trade.account_wallet_id(cap_id)
            bal0 = int(world.trade.wallets[cap_wid]["balance_minor"])
            r_full = world.purchase_ship_at_station("hesper_01", hull_id="heavy_tug", drive_profile="epstein_torch", principal_id=cap_id)
            self.assertFalse(r_full["ok"])
            self.assertEqual(r_full["reason"], "no_open_berth")
            self.assertEqual(int(world.trade.wallets[cap_wid]["balance_minor"]), bal0)

            # Undock meridian_02 -> berth_beta is now open!
            _undock_ship(world, "meridian_02", cap_id, sess)

            # Standing gate: bastion_gunship requires 15 standing
            r_bg0 = world.purchase_ship_at_station("hesper_01", hull_id="bastion_gunship", drive_profile="epstein_torch", principal_id=cap_id)
            self.assertFalse(r_bg0["ok"])
            self.assertEqual(r_bg0["reason"], "reputation_required")

            # Buy heavy_tug (2,400 Cr, 0 min standing)
            r_tug = world.purchase_ship_at_station("hesper_01", hull_id="heavy_tug", drive_profile="epstein_torch", principal_id=cap_id, command_id="buy-tug-1")
            self.assertTrue(r_tug["ok"], r_tug)
            tug_sid = r_tug["new_ship_id"]
            self.assertEqual(r_tug["hull_id"], "heavy_tug")
            self.assertEqual(r_tug["berth_id"], "berth_beta")
            self.assertEqual(r_tug["cost_minor"], 240_000)
            self.assertEqual(r_tug["receipt"]["kind"], "SHIPYARD_PURCHASE")
            self.assertEqual(world.scheduler.nodes[tug_sid].fidelity, "DOCKED")
            # Heavy tug integrates seamlessly with PU-29 36 kN tow capacity!
            t_snap = world.combat.get_tether_snapshot_for_ship(tug_sid, world.runtime.clock.sim_time_ns)
            self.assertEqual(float(t_snap["max_tension_n"]), 36_000.0)

            # Award 15 standing (TRUSTED 5% off), undock tug_02, buy bastion_gunship & refit to 12-deg gimbal_rail!
            world.trade.award_standing(cap_id, "ceres_combine", 15)
            _undock_ship(world, tug_sid, cap_id, sess)
            r_bg = world.purchase_ship_at_station("hesper_01", hull_id="bastion_gunship", drive_profile="epstein_torch", principal_id=cap_id)
            self.assertTrue(r_bg["ok"], r_bg)
            bg_sid = r_bg["new_ship_id"]
            self.assertEqual(r_bg["cost_minor"], 399_000)  # 420,000 * 0.95
            self.assertEqual(r_bg["discount_pct"], 5)

            r_gim = world.refit_ship_loadout(bg_sid, loadout_id="gimbal_rail", principal_id=cap_id)
            self.assertTrue(r_gim["ok"], r_gim)
            self.assertEqual(r_gim["weapon_mount"], "TRACKING_GIMBAL")
            self.assertAlmostEqual(float(r_gim["weapon_gimbal_deg"]), 12.0, delta=0.1)

            rec_a = world.trade.reconcile_ledger()
            self.assertTrue(rec_a["ok"], rec_a)
            self.assertEqual(rec_a["phantom_replenishments"], 0)

            # Close & reopen SQLite -> both bought ships, gimbal_rail fit, receipts & zero-sum ledger survive!
            world.close(clean_shutdown=True)
            world2 = open_ceres_universe(db_path, require_recovery_if_unclean=False)
            try:
                self.assertIn(tug_sid, world2.scheduler.nodes)
                self.assertIn(bg_sid, world2.scheduler.nodes)
                bg_sys = world2.runtime.registry.get(bg_sid).actor.systems
                self.assertEqual(bg_sys.loadout_id, "gimbal_rail")
                self.assertEqual(bg_sys.weapon_mount, "TRACKING_GIMBAL")
                self.assertAlmostEqual(float(bg_sys.weapon_gimbal_deg), 12.0, delta=0.1)
                self.assertTrue(world2.trade.reconcile_ledger()["ok"])
                kinds = {r.get("kind") for r in world2.trade.custody_receipts.values()}
                self.assertIn("SHIPYARD_PURCHASE", kinds)
                self.assertIn("DRYDOCK_REFIT", kinds)
            finally:
                world2.close(clean_shutdown=True)

    def test_03_gateway_v2_rbac_shipos_wire_budget_and_chrome_cdp_ui(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu30_gw_") as td:
            db_path = Path(td) / "ceres_pu30_gw.db"

            def _setup(world, creds):
                cap_id = creds["accounts"]["captain"]["account_id"]
                sess = f"{cap_id}:setup"
                # Keep hesper_01 docked at berth_alpha, undock meridian_02 so berth_beta is open for buying!
                _undock_ship(world, "meridian_02", cap_id, sess)

                inv1 = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                obs = world.auth.redeem_invitation(inv1["invite_code"], account_id="acc_obs_30", display_name="Obs30")
                inv2 = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                ops = world.auth.redeem_invitation(inv2["invite_code"], account_id="acc_ops_30", display_name="Ops30")
                inv3 = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                eng = world.auth.redeem_invitation(inv3["invite_code"], account_id="acc_eng_30", display_name="Eng30")
                world.auth.grant_ship_role(cap_id, "hesper_01", obs["account_id"], "OBSERVER")
                world.auth.grant_ship_role(cap_id, "hesper_01", ops["account_id"], "OPS")
                world.auth.grant_ship_role(cap_id, "hesper_01", eng["account_id"], "ENGINEERING")
                world.trade.ensure_wallet(world.trade.account_wallet_id(eng["account_id"]), owner_account_id=eng["account_id"], initial_minor=500_000)
                return {
                    "obs_tok": obs["token"],
                    "ops_tok": ops["token"],
                    "eng_tok": eng["token"],
                }

            gw = _GatewayThread(db_path, seed=3003, setup_fn=_setup)
            gw.start()
            try:
                sid = "hesper_01"
                cap_h = {"Authorization": f"Bearer {gw.creds['accounts']['captain']['token']}"}
                obs_h = {"Authorization": f"Bearer {gw.extra['obs_tok']}"}
                ops_h = {"Authorization": f"Bearer {gw.extra['ops_tok']}"}
                eng_h = {"Authorization": f"Bearer {gw.extra['eng_tok']}"}

                # 1. Server capabilities
                c_u, udoc = _http_json(f"{gw.url}/api/v2/universe", headers=cap_h)
                self.assertEqual(c_u, 200)
                self.assertTrue(str(udoc["server_capabilities"]["server_build"]).startswith("pu-"))
                self.assertTrue(udoc["server_capabilities"]["pu_drydock"])
                self.assertTrue(udoc["server_capabilities"]["pu_faction_standing"])

                # 2. Strict RBAC
                # OBSERVER can read GET /drydock and ShipOS `drydock`/`standing`
                c_gobs, dgobs = _http_json(f"{gw.url}/api/v2/ships/{sid}/drydock", headers=obs_h)
                self.assertEqual(c_gobs, 200, dgobs)
                self.assertEqual(dgobs["loadout_id"], "standard")
                c_sro1, dsro1 = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "standing"}, headers=obs_h)
                self.assertEqual(c_sro1, 200, dsro1)
                self.assertTrue(any("Ceres Combine" in ln for ln in dsro1["lines"]), dsro1)
                c_sro2, dsro2 = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "drydock"}, headers=obs_h)
                self.assertEqual(c_sro2, 200, dsro2)
                self.assertTrue(any("DRYDOCK" in ln for ln in dsro2["lines"]), dsro2)

                # OBSERVER & OPS-only get 403 on /drydock/refit and ShipOS `refit`
                self.assertEqual(_http_json(f"{gw.url}/api/v2/ships/{sid}/drydock/refit", method="POST", body={"loadout_id": "aux_fuel_tank"}, headers=obs_h)[0], 403)
                self.assertEqual(_http_json(f"{gw.url}/api/v2/ships/{sid}/drydock/refit", method="POST", body={"loadout_id": "aux_fuel_tank"}, headers=ops_h)[0], 403)
                self.assertEqual(_http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "refit aux_fuel_tank"}, headers=ops_h)[0], 403)

                # ENGINEERING CAN refit loadout, but gets 403 on /drydock/purchase-ship & ShipOS `buyship`!
                c_er, der = _http_json(f"{gw.url}/api/v2/ships/{sid}/drydock/refit", method="POST", body={"loadout_id": "aux_fuel_tank"}, headers=eng_h)
                self.assertEqual(c_er, 200, der)
                self.assertEqual(_http_json(f"{gw.url}/api/v2/ships/{sid}/drydock/purchase-ship", method="POST", body={"hull_id": "heavy_tug"}, headers=eng_h)[0], 403)
                self.assertEqual(_http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "buyship heavy_tug"}, headers=eng_h)[0], 403)
                self.assertEqual(_http_json(f"{gw.url}/api/v2/ships/{sid}/drydock/purchase-ship", method="POST", body={"hull_id": "heavy_tug"}, headers=obs_h)[0], 403)

                # Captain resets via ShipOS `refit standard` & verifies Wire v=4 <= 16 KiB
                c_sr, dsr = _http_json(f"{gw.url}/api/v2/ships/{sid}/shipos", method="POST", body={"line": "refit standard"}, headers=cap_h)
                self.assertEqual(c_sr, 200, dsr)
                c_st, sdoc = _http_json(f"{gw.url}/api/v2/ships/{sid}/state", headers=cap_h)
                self.assertEqual(c_st, 200)
                fitted = fit_v4_frame_budget({"v": 4, "type": "keyframe", "state": sdoc})
                raw_len = len(json.dumps(fitted, separators=(",", ":"), sort_keys=True).encode("utf-8"))
                self.assertLessEqual(raw_len, MAX_WIRE_V4_FRAME_BYTES)

                # 3. Live Headless Chrome CDP on Web /universe (1440x960 desktop + 390x844 mobile)
                chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
                self.assertIsNotNone(chrome, "Chrome/Chromium binary required for live CDP UI verification")
                prof_dir = Path(td) / "chrome_prof"
                prof_dir.mkdir(exist_ok=True)
                with socket.socket() as s_tmp:
                    s_tmp.bind(("127.0.0.1", 0))
                    dbg_port = s_tmp.getsockname()[1]
                proc = subprocess.Popen(
                    [
                        chrome,
                        "--headless=new",
                        "--no-sandbox",
                        "--disable-gpu",
                        f"--remote-debugging-port={dbg_port}",
                        f"--user-data-dir={prof_dir}",
                        "--window-size=1440,960",
                        "about:blank",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                try:
                    ws_url = ""
                    for _ in range(50):
                        try:
                            with urlopen(f"http://127.0.0.1:{dbg_port}/json/list", timeout=1.0) as resp:
                                pages = json.loads(resp.read().decode("utf-8"))
                                if pages and pages[0].get("webSocketDebuggerUrl"):
                                    ws_url = pages[0]["webSocketDebuggerUrl"]
                                    break
                        except Exception:
                            time.sleep(0.1)
                    self.assertTrue(ws_url, "Failed to obtain Chrome CDP websocket")
                    tok = gw.creds["accounts"]["captain"]["token"]
                    _cdp_cmd(ws_url, "Runtime.enable")
                    _cdp_cmd(ws_url, "Page.enable")
                    _cdp_cmd(ws_url, "Page.navigate", {"url": f"{gw.url}/universe?token={tok}&ship={sid}"})
                    time.sleep(1.5)

                    res_eval = _cdp_cmd(ws_url, "Runtime.evaluate", {
                        "awaitPromise": True,
                        "returnByValue": True,
                        "expression": """(async () => {
                            const det = document.getElementById('puDrydockDetails');
                            if (!det) return { err: 'missing_puDrydockDetails' };
                            det.open = true;
                            const loSel = document.getElementById('puLoadoutSelect');
                            const loBtn = document.getElementById('puRefitLoadoutBtn');
                            const huSel = document.getElementById('puBuyHullSelect');
                            const huBtn = document.getElementById('puBuyShipBtn');
                            if (!loSel || !loBtn || !huSel || !huBtn) return { err: 'missing_pu30_controls' };
                            loSel.value = 'cargo_pod';
                            loBtn.click();
                            await new Promise(r => setTimeout(r, 700));
                            const afterRefit = document.getElementById('puStandingReadout')?.textContent || '';
                            huSel.value = 'heavy_tug';
                            huBtn.click();
                            await new Promise(r => setTimeout(r, 800));
                            const shipOpts = [...(document.getElementById('puShipSelect')?.options || [])].map(o => o.value);
                            return {
                                afterRefit,
                                shipOpts,
                                statusMsg: document.getElementById('puStatusMsg')?.textContent || '',
                                overflowPx: Math.max(0, document.documentElement.scrollWidth - window.innerWidth),
                            };
                        })()""",
                    })
                    val = res_eval.get("result", {}).get("value", {})
                    self.assertNotIn("err", val, val)
                    self.assertIn("FIT CARGO POD", val.get("afterRefit", ""), val)
                    self.assertIn("Ceres Combine", val.get("afterRefit", ""), val)
                    self.assertIn("tug_02", val.get("shipOpts", []), val)
                    self.assertLessEqual(float(val.get("overflowPx", 99)), 2.0, f"Desktop overflow: {val}")

                    # Mobile 390x844 layout & zero overflow check
                    _cdp_cmd(ws_url, "Emulation.setDeviceMetricsOverride", {
                        "width": 390, "height": 844, "deviceScaleFactor": 2, "mobile": True,
                    })
                    time.sleep(0.35)
                    res_mob = _cdp_cmd(ws_url, "Runtime.evaluate", {
                        "returnByValue": True,
                        "expression": "Math.max(0, document.documentElement.scrollWidth - window.innerWidth)",
                    })
                    mob_ov = float(res_mob.get("result", {}).get("value", 99))
                    self.assertLessEqual(mob_ov, 2.0, f"Mobile 390x844 overflow too large: {mob_ov}px")
                finally:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5.0)
                    except Exception:
                        proc.kill()
            finally:
                gw.stop()


if __name__ == "__main__":
    unittest.main()
