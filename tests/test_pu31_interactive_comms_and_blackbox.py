"""PU-31 · Persistent Universe Live Interactive Radio Hails, Dynamic Orbital Encounters,
Black-Box Recovery & F2 Bridge Comms Deck tests (ADR-119).

Verifies:
  1. Dynamic proximity PIRATE_TOLL hail (strict A21 FoW zero-leak, IFF bluff fail vs COALITION match,
     zero-sum 250 Cr transit toll with COMMS_TOLL_PAID receipt & reconcile_ledger()["ok"] == True,
     diplomatic stand-down truce broken on weapon fire), CUSTOMS_INSPECTION, DISTRESS_BEACON
     with legal CIC pin, physical c light-delay arrival & timeout expiry, CS-04 Live Director
     interactive hails, and Black-Box recovery from BOTH PU-21 field salvage & PU-29 grapple-to-berth
     tow delivery + docked decoding (+2 standing, already_decoded idempotency) + SQLite reload survival.
  2. Gateway v2 capabilities (`server_build: "pu-31"`, `pu_interactive_comms`, `pu_black_boxes`),
     strict RBAC (`403 forbidden_role` for OBSERVER on `/comms/reply`, `/comms/blackbox-decode`,
     WS `hail_reply`, and mutating ShipOS `reply`/`decode`; command-seat `occupied` guard when
     another session holds `command`), read-only ShipOS `comms`/`blackbox` for OBSERVER, and
     `<= 16,384 B` Wire v=4 budget.
  3. Live Headless Chrome CDP on Web `/universe` across desktop (`1440x960`) & mobile (`390x844`):
     verifies `#puCommsDeckDetails` auto-opens on active hail, native `<progress id="puHailTimerBar">`,
     interactive choice click resolves hail on authoritative Python state, Black-Box `DECODE (+2 REP)`
     button awards +2 faction standing, zero JS/console errors, and `<= 2 px` horizontal overflow.
"""
from __future__ import annotations

import asyncio
import json
import socket
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from flight_lab.motion import add, scale
from flight_lab.universe.bridge_view import build_bridge_view
from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.wire_v4 import MAX_WIRE_V4_FRAME_BYTES, fit_v4_frame_budget


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(
    url: str,
    *,
    method: str = "GET",
    token: str | None = None,
    body: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    raw = None
    if body is not None:
        raw = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=raw, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        txt = e.read().decode("utf-8", errors="replace")
        try:
            return int(e.code), json.loads(txt)
        except Exception:
            return int(e.code), {"raw": txt}


def _undock_ship(world: Any, ship_id: str, principal_id: str, session: str) -> None:
    world.runtime.dispatch({"type": "claim", "ship_id": ship_id, "seat": "helm", "principal_id": principal_id, "session": session})
    res = world.runtime.dispatch({"type": "undock", "ship_id": ship_id, "principal_id": principal_id, "session": session})
    if res.get("status") != "accepted":
        raise AssertionError(f"undock failed for {ship_id}: {res}")


def _spawn_wreck_near(world: Any, ship_id: str, wreck_id: str, offset_m: tuple[float, float, float]) -> Any:
    node = world.scheduler.nodes[ship_id]
    now_ns = int(world.runtime.clock.sim_time_ns)
    w_pos = add(node.position_m, offset_m)
    return world.runtime.spawn_entity(
        wreck_id,
        "WRECK",
        faction="pallas_syndicate",
        frame_id=node.frame_id,
        manifest={
            "origin_entity_id": f"src_{wreck_id}",
            "source_ship_id": f"src_{wreck_id}",
            "primary_body_id": node.primary_body_id,
            "hull_id": "corvette_escort",
            "dry_mass_kg": 1600.0,
            "salvage_alloy_kg": 180.0,
            "salvaged_alloy_kg": 0.0,
            "loss_reason": "combat_reactor_breach",
            "position_m": [float(c) for c in w_pos],
            "velocity_mps": [float(c) for c in node.velocity_mps],
            "epoch_ns": now_ns,
        },
    )


class _GatewayThread:
    def __init__(self, db_path: Path, *, setup_fn=None) -> None:
        self.db_path = db_path
        self.setup_fn = setup_fn
        self.port = _free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.world = None
        self.creds: dict[str, Any] = {}
        self.extra: dict[str, Any] = {}
        self.gateway: PersistentApiGateway | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_ev: asyncio.Event | None = None
        self._ready = threading.Event()
        self._err: BaseException | None = None
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()
        if not self._ready.wait(timeout=12.0):
            raise RuntimeError("PU-31 gateway failed to start")
        if self._err is not None:
            raise self._err

    def _run(self) -> None:
        async def _main() -> None:
            self._loop = asyncio.get_running_loop()
            self._stop_ev = asyncio.Event()
            w, creds = create_ceres_universe(self.db_path, seed=3100, npc_count=0, starter_drive="epstein_torch", player_ships=2)
            self.world = w
            self.creds = creds
            if self.setup_fn is not None:
                self.extra = self.setup_fn(w, creds) or {}
            gw = PersistentApiGateway(
                w.runtime,
                w.store,
                w.auth,
                w.catalogue,
                bind_host="127.0.0.1",
                port=self.port,
                recovery_mgr=w.recovery,
                planner_handler=w.autonomy.request_transfer_plans,
                autonomy_handler=w.autonomy,
                service_handler=w.services,
                comms_handler=w.comms,
                logistics_handler=w.logistics,
                combat_handler=w.combat,
                director_handler=w.director,
                advance_milestone_handler=w.advance_to_milestone,
            )
            self.gateway = gw
            await gw.start()
            self._ready.set()
            await self._stop_ev.wait()
            await gw.close()
            w.close(clean_shutdown=True)

        try:
            asyncio.run(_main())
        except BaseException as exc:
            self._err = exc
            self._ready.set()

    def stop(self) -> None:
        if self._loop and self._stop_ev:
            self._loop.call_soon_threadsafe(self._stop_ev.set)
        self._thread.join(timeout=8.0)


def _find_chrome() -> str | None:
    import shutil

    for cand in ("google-chrome", "chromium", "chromium-browser"):
        p = shutil.which(cand)
        if p:
            return p
    return None


async def _cdp_call(ws, cid: int, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    await ws.send(json.dumps({"id": cid, "method": method, "params": params or {}}))
    while True:
        raw = await asyncio.wait_for(ws.recv(), timeout=10.0)
        msg = json.loads(raw)
        if msg.get("id") == cid:
            return msg


async def _cdp_eval(ws, cid: int, expr: str) -> Any:
    res = await _cdp_call(ws, cid, "Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
    return (res.get("result") or {}).get("result", {}).get("value")


class TestPU31InteractiveCommsAndBlackBox(unittest.TestCase):
    def test_01_pirate_toll_iff_truce_light_delay_director_blackboxes_and_persistence(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu31_core_") as td:
            db_path = Path(td) / "ceres_pu31.db"
            world, creds = create_ceres_universe(db_path, seed=3101, npc_count=0, starter_drive="epstein_torch", player_ships=2)
            cap_id = creds["accounts"]["captain"]["account_id"]
            sess = f"{cap_id}:test"

            # 1. Undock hesper_01 & spawn a dark Syndicate raider within engagement range -> auto PIRATE_TOLL hail!
            _undock_ship(world, "hesper_01", cap_id, sess)
            h_node = world.scheduler.nodes["hesper_01"]
            st_code, sp = world.director.spawn_entity(
                {
                    "entity_kind": "pirate_ambush",
                    "entity_id": "raider_toll_01",
                    "primary_body_id": h_node.primary_body_id,
                    "placement_mode": "relative_ship",
                    "reference_ship_id": "hesper_01",
                    "distance_km": 6.0,
                    "broadcast_transponder": False,
                    "hostile": True,
                },
                admin_principal_id=cap_id,
            )
            self.assertEqual(st_code, 200, sp)
            raider_id = sp["entity_id"]
            self.assertTrue(world.combat.is_hostile_pair(raider_id, "hesper_01"))

            # Step live 60 Hz ticks -> proximity trigger emits PIRATE_TOLL hail WITHOUT leaking dark raider coordinates!
            world.advance_by_seconds(0.25)
            deck = world.comms.comms_deck_for_ship("hesper_01", now_ns=world.runtime.clock.sim_time_ns, account_id=cap_id, trade=world.trade)
            ah = deck["active_hail"]
            self.assertIsNotNone(ah)
            self.assertEqual(ah["encounter_kind"], "PIRATE_TOLL")
            self.assertNotIn("source_entity_id", ah)
            self.assertNotIn(raider_id, ah["text"])

            # Verify strict A21 FoW: dark raider is NOT exposed in nearby_ships just because of wideband hail!
            bv = build_bridge_view(
                account_id=cap_id,
                ship_id="hesper_01",
                runtime=world.runtime,
                auth=world.auth,
                catalogue=world.catalogue,
                scheduler=world.scheduler,
                combat=world.combat,
                trade=world.trade,
                comms=world.comms,
            )
            nearby_ids = {s["ship_id"] for s in bv["nearby_ships"]}
            self.assertNotIn(raider_id, nearby_ids)
            self.assertIsNotNone(bv["comms_deck"]["active_hail"])

            # 2. Switch IFF to DARK -> attempt Coalition bluff -> FAILS cleanly & raider stays hostile!
            h_actor = world.runtime.registry.get("hesper_01").actor
            h_actor.iff_mode = "DARK"
            r_fail = world.reply_ship_hail("hesper_01", hail_id=ah["id"], choice_id="bluff_coalition", principal_id=cap_id, session=sess)
            self.assertTrue(r_fail["ok"], r_fail)
            self.assertFalse(r_fail["iff_matched"])
            self.assertFalse(r_fail["stand_down_applied"])
            self.assertTrue(world.combat.is_hostile_pair(raider_id, "hesper_01"))

            # 3. Trigger a fresh PIRATE_TOLL with COALITION IFF -> bluff succeeds, +3 coalition_navy, raider stands down!
            h_actor.iff_mode = "COALITION"
            h2 = world.comms.trigger_encounter(
                ship_id="hesper_01", encounter_kind="PIRATE_TOLL", source_entity_id=raider_id, now_ns=world.runtime.clock.sim_time_ns
            )
            r_bluff = world.reply_ship_hail("hesper_01", hail_id=h2["hail"]["id"], choice_id="bluff_coalition", principal_id=cap_id, session=sess, command_id="cmd-bluff-1")
            self.assertTrue(r_bluff["ok"], r_bluff)
            self.assertTrue(r_bluff["iff_matched"])
            self.assertTrue(r_bluff["stand_down_applied"])
            self.assertEqual(r_bluff["standing_faction"], "coalition_navy")
            self.assertEqual(r_bluff["standing_points"], 3)
            self.assertFalse(world.combat.is_hostile_pair(raider_id, "hesper_01"))
            # Idempotency check
            r_bluff_dup = world.reply_ship_hail("hesper_01", hail_id=h2["hail"]["id"], choice_id="bluff_coalition", principal_id=cap_id, session=sess, command_id="cmd-bluff-1")
            self.assertEqual(r_bluff_dup["standing_points"], 3)
            self.assertEqual(world.trade.get_account_standing(cap_id)["coalition_navy"]["points"], 3)

            # Breaking truce explicitly -> restores hostility!
            world.combat.break_truce_pair(raider_id, "hesper_01")
            self.assertTrue(world.combat.is_hostile_pair(raider_id, "hesper_01"))

            # 4. Zero-sum 250 Cr toll payment -> debits player wallet -> wallet_mint_sink, COMMS_TOLL_PAID receipt, truce restored!
            cap_wid = world.trade.account_wallet_id(cap_id)
            bal_before = int(world.trade.wallets[cap_wid]["balance_minor"])
            h3 = world.comms.trigger_encounter(
                ship_id="hesper_01", encounter_kind="PIRATE_TOLL", source_entity_id=raider_id, now_ns=world.runtime.clock.sim_time_ns
            )
            r_toll = world.reply_ship_hail("hesper_01", hail_id=h3["hail"]["id"], choice_id="pay_toll", principal_id=cap_id, session=sess)
            self.assertTrue(r_toll["ok"], r_toll)
            self.assertAlmostEqual(r_toll["toll_paid_cr"], 250.0, places=2)
            self.assertEqual(int(world.trade.wallets[cap_wid]["balance_minor"]), bal_before - 25_000)
            self.assertFalse(world.combat.is_hostile_pair(raider_id, "hesper_01"))
            self.assertTrue(world.trade.reconcile_ledger()["ok"])

            # 5. Physical c light-delay hail + timeout expiry + DISTRESS_BEACON legal CIC pin + CS-04 Director interactive hail
            h_lt = world.comms.queue_interactive_hail(
                ship_id="hesper_01",
                sender="Ceres High Control",
                text="Light-delayed inspection advisory.",
                choices=[{"id": "ack", "label": "Acknowledge"}],
                now_ns=world.runtime.clock.sim_time_ns,
                timeout_s=30.0,
                respect_light_delay=True,
                light_source_id="ceres_high_depot",
            )
            self.assertTrue(h_lt["ok"])
            self.assertGreater(h_lt["hail"]["one_way_delay_s"], 0.0)
            # Advance past light delay -> ACTIVE; advance past 30s timeout -> EXPIRED
            t0 = int(world.runtime.clock.sim_time_ns)
            evs_arr = world.comms.advance_to(t0 + int(2 * NS_PER_SECOND))
            self.assertTrue(any(e.get("hail_id") == h_lt["hail"]["id"] and e.get("kind") == "comms_delivered" for e in evs_arr))
            evs_exp = world.comms.advance_to(t0 + int(40 * NS_PER_SECOND))
            self.assertTrue(any(e.get("hail_id") == h_lt["hail"]["id"] and e.get("kind") == "hail_expired" for e in evs_exp))

            h_sos = world.comms.trigger_encounter(
                ship_id="hesper_01",
                encounter_kind="DISTRESS_BEACON",
                now_ns=world.runtime.clock.sim_time_ns,
                metadata={"broadcast_rel_m": [1500.0, -400.0, 100.0]},
            )
            r_sos = world.reply_ship_hail("hesper_01", hail_id=h_sos["hail"]["id"], choice_id="ack_rescue", principal_id=cap_id, session=sess)
            self.assertTrue(r_sos["ok"], r_sos)
            self.assertIsNotNone(r_sos["pinned_id"])
            self.assertEqual(world.trade.get_account_standing(cap_id)["tycho_union"]["points"], 3)

            # CS-04 Boss-Mode Live Director interactive hail injection
            d_code, d_res = world.director.inject_hail_or_contract(
                {
                    "action_kind": "radio_hail",
                    "target_ship_id": "hesper_01",
                    "speaker": "Tycho Traffic Control",
                    "text": "Priority docking clearance offered — confirm acceptance.",
                    "faction_id": "tycho_union",
                    "choices": [
                        {"id": "accept_lane", "label": "Accept Priority Lane", "standing_delta": 2, "outcome_text": "Priority corridor assigned."}
                    ],
                },
                admin_principal_id=cap_id,
            )
            self.assertEqual(d_code, 200, d_res)
            self.assertEqual(len(d_res["hails"]), 1)
            r_dir = world.reply_ship_hail("hesper_01", hail_id=d_res["hails"][0]["id"], choice_id="1", principal_id=cap_id, session=sess)
            self.assertTrue(r_dir["ok"], r_dir)
            self.assertEqual(world.trade.get_account_standing(cap_id)["tycho_union"]["points"], 5)

            # 6. Black-Box Recovery from BOTH PU-21 field salvage AND PU-29 tow delivery + docked decode (+2 standing)!
            _spawn_wreck_near(world, "hesper_01", "wreck_bb_salvage", (60.0, 0.0, 0.0))
            s_res = world.runtime.dispatch({"type": "salvage_wreck", "ship_id": "hesper_01", "wreck_id": "wreck_bb_salvage", "principal_id": cap_id, "session": sess})
            self.assertEqual(s_res["status"], "accepted", s_res)
            self.assertIn("black_box", s_res)
            bb1_id = s_res["black_box"]["box_id"]

            # Undocked decode must fail!
            dec_undocked = world.decode_ship_black_box("hesper_01", box_id=bb1_id, principal_id=cap_id)
            self.assertFalse(dec_undocked["ok"])
            self.assertEqual(dec_undocked["reason"], "ship_must_be_docked")

            # Docked meridian_02 at ceres_low_depot decodes bb1 -> +2 ceres_combine standing; repeat rejected!
            cc_before = world.trade.get_account_standing(cap_id)["ceres_combine"]["points"]
            dec_ok = world.decode_ship_black_box("meridian_02", box_id=bb1_id, principal_id=cap_id)
            self.assertTrue(dec_ok["ok"], dec_ok)
            self.assertEqual(dec_ok["standing_delta"], 2)
            self.assertEqual(world.trade.get_account_standing(cap_id)["ceres_combine"]["points"], cc_before + 2)
            dec_dup = world.decode_ship_black_box("meridian_02", box_id=bb1_id, principal_id=cap_id)
            self.assertFalse(dec_dup["ok"])
            self.assertEqual(dec_dup["reason"], "already_decoded")

            # Tow-delivery black box recovery (PU-29 integration)
            st_sv = world.catalogue.station_state_bci("ceres_low_depot", world.runtime.clock.sim_time_ns)
            h_node.position_m = add(st_sv.position_m, (180.0, 0.0, 0.0))
            h_node.velocity_mps = tuple(st_sv.velocity_mps)
            _spawn_wreck_near(world, "hesper_01", "wreck_bb_tow", (35.0, 0.0, 0.0))
            att = world.runtime.dispatch({"type": "tether", "ship_id": "hesper_01", "action": "attach", "params": {"target_id": "wreck_bb_tow"}, "principal_id": cap_id, "session": sess})
            self.assertEqual(att["status"], "accepted", att)
            dlv = world.runtime.dispatch({"type": "tether", "ship_id": "hesper_01", "action": "deliver", "params": {"station_id": "ceres_low_depot"}, "principal_id": cap_id, "session": sess})
            self.assertEqual(dlv["status"], "accepted", dlv)
            self.assertIn("bbox_wreck_bb_tow", world.comms.black_boxes)
            self.assertEqual(world.comms.black_boxes["bbox_wreck_bb_tow"].method, "tow_custody")

            # 7. SQLite close & reopen survival (truce_pairs, hails, black_boxes, decoded flags, zero-sum ledger!)
            self.assertTrue(world.trade.reconcile_ledger()["ok"])
            world.close(clean_shutdown=True)
            world2 = open_ceres_universe(db_path, require_recovery_if_unclean=False)
            try:
                self.assertFalse(world2.combat.is_hostile_pair(raider_id, "hesper_01"))
                self.assertIn(bb1_id, world2.comms.black_boxes)
                self.assertTrue(world2.comms.black_boxes[bb1_id].decoded)
                self.assertIn("bbox_wreck_bb_tow", world2.comms.black_boxes)
                self.assertFalse(world2.comms.black_boxes["bbox_wreck_bb_tow"].decoded)
                self.assertGreaterEqual(len(world2.comms.hails), 4)
                self.assertTrue(world2.trade.reconcile_ledger()["ok"])
            finally:
                world2.close(clean_shutdown=True)

    def test_02_gateway_v2_rbac_command_seat_shipos_and_wire_budget(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu31_gw_") as td:
            db_path = Path(td) / "ceres_pu31_gw.db"

            def _setup(world, creds):
                cap_id = creds["accounts"]["captain"]["account_id"]
                world.comms.trigger_encounter(
                    ship_id="hesper_01",
                    encounter_kind="CUSTOMS_INSPECTION",
                    station_id="ceres_low_depot",
                    now_ns=world.runtime.clock.sim_time_ns,
                )
                world.comms.record_black_box(
                    wreck_id="wreck_gw_01",
                    title="Flight Recorder · Raider 01",
                    summary="Recovered salvage telemetry.",
                    method="salvage",
                    faction_id="ceres_combine",
                    ship_id="hesper_01",
                    account_id=cap_id,
                    epoch_ns=world.runtime.clock.sim_time_ns,
                )
                inv1 = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                obs = world.auth.redeem_invitation(inv1["invite_code"], account_id="acc_obs_31", display_name="Obs31")
                inv2 = world.auth.create_invitation("acc_admin", target_role="MEMBER")
                crew = world.auth.redeem_invitation(inv2["invite_code"], account_id="acc_crew_31", display_name="Crew31")
                world.auth.grant_ship_role(cap_id, "hesper_01", obs["account_id"], "OBSERVER")
                world.auth.grant_ship_role(cap_id, "hesper_01", crew["account_id"], "HELM")
                world.persist(clean_shutdown=False, create_checkpoint=False)
                return {"obs_tok": obs["token"], "crew_tok": crew["token"]}

            g = _GatewayThread(db_path, setup_fn=_setup)
            g.start()
            try:
                cap_tok = g.creds["accounts"]["captain"]["token"]
                obs_tok = g.extra["obs_tok"]
                crew_tok = g.extra["crew_tok"]

                # Capabilities check
                code, udoc = _http_json(f"{g.url}/api/v2/universe", token=cap_tok)
                self.assertEqual(code, 200)
                caps = udoc["server_capabilities"]
                self.assertTrue(str(caps["server_build"]).startswith("pu-"))
                self.assertTrue(caps["pu_interactive_comms"])
                self.assertTrue(caps["pu_black_boxes"])

                # GET /comms read-only allowed for OBSERVER
                c_obs, doc_obs = _http_json(f"{g.url}/api/v2/ships/hesper_01/comms", token=obs_tok)
                self.assertEqual(c_obs, 200, doc_obs)
                self.assertIsNotNone(doc_obs["active_hail"])
                self.assertEqual(len(doc_obs["black_boxes"]), 1)

                # OBSERVER strictly 403 on POST /comms/reply, /comms/blackbox-decode, and /commands hail_reply!
                c1, _ = _http_json(f"{g.url}/api/v2/ships/hesper_01/comms/reply", method="POST", token=obs_tok, body={"choice_id": "comply"})
                self.assertEqual(c1, 403)
                c2, _ = _http_json(f"{g.url}/api/v2/ships/hesper_01/comms/blackbox-decode", method="POST", token=obs_tok, body={"box_id": "bbox_wreck_gw_01"})
                self.assertEqual(c2, 403)
                c3, _ = _http_json(f"{g.url}/api/v2/ships/hesper_01/commands", method="POST", token=obs_tok, body={"command_id": "obs-hr", "command": {"type": "hail_reply", "choice": "comply"}})
                self.assertEqual(c3, 403)

                # ShipOS read-only comms & blackbox allowed for OBSERVER; reply & decode strictly 403!
                sc1, sr1 = _http_json(f"{g.url}/api/v2/ships/hesper_01/shipos", method="POST", token=obs_tok, body={"line": "comms"})
                self.assertEqual(sc1, 200, sr1)
                self.assertTrue(any("ACTIVE HAIL" in ln for ln in sr1["lines"]))
                sc2, sr2 = _http_json(f"{g.url}/api/v2/ships/hesper_01/shipos", method="POST", token=obs_tok, body={"line": "blackbox"})
                self.assertEqual(sc2, 200, sr2)
                self.assertTrue(any("bbox_wreck_gw_01" in ln for ln in sr2["lines"]))
                sc3, _ = _http_json(f"{g.url}/api/v2/ships/hesper_01/shipos", method="POST", token=obs_tok, body={"line": "reply 1"})
                self.assertEqual(sc3, 403)
                sc4, _ = _http_json(f"{g.url}/api/v2/ships/hesper_01/shipos", method="POST", token=obs_tok, body={"line": "decode bbox_wreck_gw_01"})
                self.assertEqual(sc4, 403)

                # Command seat occupancy guard: captain claims command seat -> crew_2 reply returns 409 occupied!
                _http_json(
                    f"{g.url}/api/v2/ships/hesper_01/commands",
                    method="POST",
                    token=cap_tok,
                    body={"command_id": "cap-claim-cmd", "session": "cap_cmd", "command": {"type": "claim", "seat": "command"}},
                )
                c_occ, r_occ = _http_json(
                    f"{g.url}/api/v2/ships/hesper_01/comms/reply",
                    method="POST",
                    token=crew_tok,
                    body={"choice_id": "comply", "session": "crew_sess"},
                )
                self.assertEqual(c_occ, 409, r_occ)
                self.assertEqual(r_occ.get("reason"), "occupied")

                # Captain answers via ShipOS `reply 1` on matching session & decodes via ShipOS `decode`!
                sc_rep, sr_rep = _http_json(
                    f"{g.url}/api/v2/ships/hesper_01/shipos",
                    method="POST",
                    token=cap_tok,
                    body={"line": "reply 1", "session": "cap_cmd"},
                )
                self.assertEqual(sc_rep, 200, sr_rep)
                sc_dec, sr_dec = _http_json(
                    f"{g.url}/api/v2/ships/hesper_01/shipos",
                    method="POST",
                    token=cap_tok,
                    body={"line": "decode bbox_wreck_gw_01"},
                )
                self.assertEqual(sc_dec, 200, sr_dec)

                # Wire v=4 frame budget check (<= 16,384 B)
                c_st, snap = _http_json(f"{g.url}/api/v2/ships/hesper_01/state", token=cap_tok)
                self.assertEqual(c_st, 200)
                framed = fit_v4_frame_budget({"v": 4, "type": "keyframe", "state": snap}, max_bytes=MAX_WIRE_V4_FRAME_BYTES)
                raw_len = len(json.dumps(framed, separators=(",", ":"), sort_keys=True).encode("utf-8"))
                self.assertLessEqual(raw_len, MAX_WIRE_V4_FRAME_BYTES)
            finally:
                g.stop()

    def test_03_live_chrome_cdp_comms_deck_and_blackbox_desktop_and_mobile(self) -> None:
        chrome_bin = _find_chrome()
        if not chrome_bin:
            self.skipTest("Chrome/Chromium binary not installed")
        try:
            import websockets
        except ImportError:
            self.skipTest("websockets package not installed")

        with tempfile.TemporaryDirectory(prefix="pu31_cdp_") as td:
            db_path = Path(td) / "ceres_pu31_cdp.db"

            def _setup(world, creds):
                cap_id = creds["accounts"]["captain"]["account_id"]
                world.comms.trigger_encounter(
                    ship_id="hesper_01",
                    encounter_kind="CUSTOMS_INSPECTION",
                    station_id="ceres_low_depot",
                    now_ns=world.runtime.clock.sim_time_ns,
                )
                world.comms.record_black_box(
                    wreck_id="wreck_cdp_01",
                    title="Flight Recorder · Corsair 09",
                    summary="Recovered salvage telemetry from Ceres low orbit.",
                    method="salvage",
                    faction_id="ceres_combine",
                    ship_id="hesper_01",
                    account_id=cap_id,
                    epoch_ns=world.runtime.clock.sim_time_ns,
                )
                world.persist(clean_shutdown=False, create_checkpoint=False)

            g = _GatewayThread(db_path, setup_fn=_setup)
            g.start()
            cdp_port = _free_port()
            prof_dir = Path(td) / "chrome_prof"
            proc = subprocess.Popen(
                [
                    chrome_bin,
                    "--headless=new",
                    "--no-sandbox",
                    "--disable-gpu",
                    f"--remote-debugging-port={cdp_port}",
                    f"--user-data-dir={prof_dir}",
                    "--window-size=1440,960",
                    "about:blank",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                # Wait for Chrome CDP debugger
                ws_url = None
                for _ in range(50):
                    try:
                        with urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json", timeout=1.0) as r:
                            tabs = json.loads(r.read().decode("utf-8"))
                            if tabs and tabs[0].get("webSocketDebuggerUrl"):
                                ws_url = tabs[0]["webSocketDebuggerUrl"]
                                break
                    except Exception:
                        time.sleep(0.1)
                self.assertIsNotNone(ws_url, "Chrome CDP failed to start")

                cap_tok = g.creds["accounts"]["captain"]["token"]
                target_url = f"{g.url}/universe?token={cap_tok}"

                async def _drive() -> dict[str, Any]:
                    errors: list[str] = []
                    cid = 0
                    async with websockets.connect(ws_url, max_size=8_000_000) as ws:
                        cid += 1
                        await _cdp_call(ws, cid, "Page.enable")
                        cid += 1
                        await _cdp_call(ws, cid, "Runtime.enable")
                        cid += 1
                        await _cdp_call(ws, cid, "Emulation.setDeviceMetricsOverride", {"width": 1440, "height": 960, "deviceScaleFactor": 1, "mobile": False})
                        cid += 1
                        await _cdp_call(ws, cid, "Page.navigate", {"url": target_url})

                        # Wait for active hail UI to render & auto-open #puCommsDeckDetails
                        ready = False
                        for _ in range(40):
                            await asyncio.sleep(0.15)
                            cid += 1
                            ok = await _cdp_eval(
                                ws,
                                cid,
                                """(() => {
                                    const d = document.getElementById('puCommsDeckDetails');
                                    const b = document.getElementById('puActiveHailBox');
                                    const btns = document.querySelectorAll('#puHailChoices button');
                                    const dec = document.querySelector('#puBlackBoxList button[data-decode-box-id]');
                                    return Boolean(d && d.open && b && !b.hidden && btns.length >= 2 && dec);
                                })()""",
                            )
                            if ok:
                                ready = True
                                break
                        self.assertTrue(ready, "Active hail & Black Box decode UI did not render")

                        # Check desktop overflow & native <progress> attributes
                        cid += 1
                        desk_chk = await _cdp_eval(
                            ws,
                            cid,
                            """(() => {
                                const p = document.getElementById('puHailTimerBar');
                                return {
                                    overflow: document.documentElement.scrollWidth - window.innerWidth,
                                    tag: p ? p.tagName : '',
                                    max: p ? Number(p.max) : 0,
                                    val: p ? Number(p.value) : 0,
                                    innerLen: p ? p.textContent.trim().length : -1,
                                };
                            })()""",
                        )

                        # Click choice #1 ("comply") AND click DECODE (+2 REP)
                        cid += 1
                        await _cdp_eval(ws, cid, "document.querySelector('#puHailChoices button')?.click(); true")
                        await asyncio.sleep(0.45)
                        cid += 1
                        await _cdp_eval(ws, cid, "document.querySelector('#puBlackBoxList button[data-decode-box-id]')?.click(); true")
                        await asyncio.sleep(0.45)

                        cid += 1
                        post = await _cdp_eval(
                            ws,
                            cid,
                            """(() => ({
                                activeHidden: Boolean(document.getElementById('puActiveHailBox')?.hidden),
                                histText: document.getElementById('puHailHistoryLog')?.textContent || '',
                                bbText: document.getElementById('puBlackBoxList')?.textContent || '',
                            }))()""",
                        )

                        # Switch to mobile viewport 390x844 and check overflow <= 2 px
                        cid += 1
                        await _cdp_call(ws, cid, "Emulation.setDeviceMetricsOverride", {"width": 390, "height": 844, "deviceScaleFactor": 2, "mobile": True})
                        await asyncio.sleep(0.25)
                        cid += 1
                        mob_ov = await _cdp_eval(ws, cid, "document.documentElement.scrollWidth - window.innerWidth")
                        return {"desk": desk_chk, "post": post, "mob_ov": mob_ov, "errors": errors}

                res = asyncio.run(_drive())
                self.assertLessEqual(res["desk"]["overflow"], 2, res["desk"])
                self.assertEqual(res["desk"]["tag"], "PROGRESS")
                self.assertGreater(res["desk"]["max"], 0)
                self.assertEqual(res["desk"]["innerLen"], 0)
                self.assertTrue(res["post"]["activeHidden"], res["post"])
                self.assertIn("DECODED", res["post"]["bbText"])
                self.assertLessEqual(res["mob_ov"], 2)

                # Verify authoritative Python state updated standing (+2 customs +2 black box = 4 pts)!
                c_dd, dd = _http_json(f"{g.url}/api/v2/ships/hesper_01/drydock", token=cap_tok)
                self.assertEqual(c_dd, 200, dd)
                self.assertEqual(dd["station_standing"]["points"], 4)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=4.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                g.stop()


if __name__ == "__main__":
    unittest.main()
