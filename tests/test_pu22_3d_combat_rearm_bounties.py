"""PU-22 · 3D Combat VFX/CIC Rendering, Conserved Dock Rearm & Full Repair, Pirate Bounties & Replacement Commissioning (ADR-110)."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

from flight_lab.motion import add, norm, sub
from flight_lab.universe.bridge_view import build_bridge_view
from flight_lab.universe.ceres_world import create_ceres_universe, open_ceres_universe
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.wire_v4 import MAX_WIRE_V4_FRAME_BYTES, encode_v4_frame, fit_v4_frame_budget


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(
    url: str,
    *,
    method: str = "GET",
    body: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req_headers = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return int(exc.code), json.loads(raw)
        except Exception:
            return int(exc.code), {"raw": raw}


def _cdp_eval(ws_url: str, expr: str, *, timeout: float = 15.0):
    import base64
    import struct
    from urllib.parse import urlparse

    parsed = urlparse(ws_url)
    sock = socket.create_connection((parsed.hostname or "127.0.0.1", int(parsed.port or 80)), timeout=timeout)
    try:
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        hs = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {parsed.hostname}:{parsed.port}\r\n"
            f"Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(hs.encode("ascii"))
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                raise RuntimeError("cdp_eof")
            buf += chunk
        buf = buf.split(b"\r\n\r\n", 1)[1]

        def _send(obj: dict) -> None:
            payload = json.dumps(obj).encode("utf-8")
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
            masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
            sock.sendall(bytes(hdr) + masked)

        def _recv_msg() -> dict:
            nonlocal buf
            while True:
                while len(buf) < 2:
                    buf += sock.recv(8192)
                b0, b1 = buf[0], buf[1]
                ln = b1 & 0x7F
                idx = 2
                if ln == 126:
                    while len(buf) < 4:
                        buf += sock.recv(8192)
                    ln = struct.unpack("!H", buf[2:4])[0]
                    idx = 4
                elif ln == 127:
                    while len(buf) < 10:
                        buf += sock.recv(8192)
                    ln = struct.unpack("!Q", buf[2:10])[0]
                    idx = 10
                while len(buf) < idx + ln:
                    buf += sock.recv(16384)
                payload = buf[idx : idx + ln]
                buf = buf[idx + ln :]
                if (b0 & 0x0F) == 0x8:
                    raise RuntimeError("cdp_closed")
                if (b0 & 0x0F) == 0x1:
                    return json.loads(payload.decode("utf-8"))

        _send({
            "id": 1,
            "method": "Runtime.evaluate",
            "params": {"expression": expr, "awaitPromise": True, "returnByValue": True},
        })
        while True:
            msg = _recv_msg()
            if msg.get("id") == 1:
                if "error" in msg:
                    raise RuntimeError(f"cdp_error:{msg['error']}")
                res = msg.get("result", {}).get("result", {})
                if "exceptionDetails" in msg.get("result", {}):
                    raise RuntimeError(f"cdp_js_exception:{msg['result']['exceptionDetails']}")
                return res.get("value")
    finally:
        sock.close()


class Pu22CombatRearmBountiesTests(unittest.TestCase):
    def test_conserved_dock_full_repair_and_rearm_weapons_with_sqlite_reload(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu22_rearm_") as td:
            db = Path(td) / "ceres_rearm.db"
            world, tokens = create_ceres_universe(db, seed=31, starter_drive="epstein_torch")
            cap_id = tokens["accounts"]["captain"]["account_id"]
            try:
                node = world.scheduler.nodes["hesper_01"]
                rec = world.runtime.registry.get("hesper_01")
                actor = rec.actor
                # Inflict combat subsystem, radiator, reactor, O2 breach, and ammo depletion while undocked -> redocked
                actor.systems.railgun_ammo = 2
                actor.systems.torpedo_ammo = 1
                actor.systems.cm_ammo = 3
                actor.systems.pd_ammo = 10
                actor.systems.pd_capacitor_mj = 2.0
                node.engineering.hull_integrity = 0.62
                node.engineering.o2_leak_kg_s = 0.004
                node.engineering.reactor_power_w *= 0.55
                node.engineering.radiator_area_m2 *= 0.60
                actor.subsystems.node("radiators").health = 0.40
                actor.subsystems.node("radiators").status = "DAMAGED"
                actor.subsystems.node("drive_a").health = 0.50
                actor.subsystems.node("drive_a").status = "DEGRADED"
                comp_eng = actor.compartments.compartments["engineering"]
                comp_eng.breach_rate = 0.35
                comp_eng.pressure_kpa = 45.0

                parts_before = world.trade.available_stock_minor("ceres_low_depot", "machine_parts_kg")
                ru_before = world.trade.available_stock_minor("ceres_low_depot", "repair_units")
                cap_wid = world.trade.account_wallet_id(cap_id)
                bal_before = int(world.trade.wallets[cap_wid]["balance_minor"])

                # 1. Full repair_hull restores hull, subsystems, reactor, radiators & seals O2 leak!
                rep = world.trade.request_service(
                    ship_id="hesper_01",
                    principal_id=cap_id,
                    request={"service": "repair_hull", "command_id": "cmd-rep-1"},
                )
                self.assertTrue(rep.get("ok"), rep)
                self.assertAlmostEqual(float(node.engineering.hull_integrity), 1.0, places=3)
                self.assertAlmostEqual(float(node.engineering.o2_leak_kg_s), 0.0, places=6)
                self.assertTrue(rep.get("o2_leak_sealed"))
                self.assertIn("radiators", rep.get("subsystems_repaired", []))
                self.assertEqual(actor.subsystems.node("radiators").status, "NOMINAL")
                self.assertAlmostEqual(float(comp_eng.breach_rate), 0.0, places=4)
                self.assertGreaterEqual(float(comp_eng.pressure_kpa), 100.0)
                self.assertLess(world.trade.available_stock_minor("ceres_low_depot", "repair_units"), ru_before)

                # 2. Conserved rearm_weapons refills all magazines using finite machine_parts_kg + credits!
                rearm = world.trade.request_service(
                    ship_id="hesper_01",
                    principal_id=cap_id,
                    request={"service": "rearm_weapons", "command_id": "cmd-rearm-1"},
                )
                self.assertTrue(rearm.get("ok"), rearm)
                self.assertFalse(rearm.get("already_armed"))
                self.assertEqual(actor.systems.railgun_ammo, actor.systems.railgun_ammo_cap)
                self.assertEqual(actor.systems.torpedo_ammo, actor.systems.torpedo_ammo_cap)
                self.assertEqual(actor.systems.cm_ammo, actor.systems.cm_ammo_cap)
                self.assertEqual(actor.systems.pd_ammo, actor.systems.pd_ammo_cap)
                self.assertAlmostEqual(actor.systems.pd_capacitor_mj, actor.systems.pd_capacitor_max_mj, places=3)
                self.assertLess(world.trade.available_stock_minor("ceres_low_depot", "machine_parts_kg"), parts_before)
                self.assertLess(int(world.trade.wallets[cap_wid]["balance_minor"]), bal_before)

                # Idempotent replay returns identical result with zero extra debit
                bal_after = int(world.trade.wallets[cap_wid]["balance_minor"])
                rearm_dup = world.trade.request_service(
                    ship_id="hesper_01",
                    principal_id=cap_id,
                    request={"service": "rearm_weapons", "command_id": "cmd-rearm-1"},
                )
                self.assertTrue(rearm_dup.get("ok"))
                self.assertEqual(int(world.trade.wallets[cap_wid]["balance_minor"]), bal_after)

                # Second new command reports already_armed with 0 cost
                rearm_full = world.trade.request_service(
                    ship_id="hesper_01",
                    principal_id=cap_id,
                    request={"service": "rearm_weapons", "command_id": "cmd-rearm-2"},
                )
                self.assertTrue(rearm_full.get("ok") and rearm_full.get("already_armed"))
                self.assertEqual(int(rearm_full.get("cost_minor", -1)), 0)

                led = world.trade.reconcile_ledger()
                self.assertTrue(led["ok"], led)
                self.assertEqual(int(world.trade.phantom_replenishments), 0)

                # SQLite close/reopen keeps full magazines, repaired systems & conserved ledger!
                world.close(clean_shutdown=True)
                w2 = open_ceres_universe(db)
                try:
                    rec2 = w2.runtime.registry.get("hesper_01")
                    self.assertEqual(rec2.actor.systems.railgun_ammo, rec2.actor.systems.railgun_ammo_cap)
                    self.assertEqual(rec2.actor.subsystems.node("radiators").status, "NOMINAL")
                    self.assertTrue(w2.trade.reconcile_ledger()["ok"])
                finally:
                    w2.close()
            finally:
                try:
                    world.store.close()
                except Exception:
                    pass

    def test_escrowed_pirate_bounty_3d_fx_and_zero_sum_hull_replacement(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pu22_bty_") as td:
            db = Path(td) / "ceres_bounty.db"
            world, tokens = create_ceres_universe(db, seed=32, starter_drive="epstein_torch")
            cap_id = tokens["accounts"]["captain"]["account_id"]
            cap_wid = world.trade.account_wallet_id(cap_id)
            try:
                # 1. List & accept Ceres Syndicate bounty contract
                bounties = world.trade.list_bounties(ship_id="hesper_01", account_id=cap_id)
                self.assertGreaterEqual(len(bounties), 1)
                bid = bounties[0]["bounty_id"]
                reward_m = int(bounties[0]["reward_minor"])
                bal0 = int(world.trade.wallets[cap_wid]["balance_minor"])

                acc = world.trade.accept_bounty(
                    bounty_id=bid, ship_id="hesper_01", principal_id=cap_id,
                    epoch_ns=int(world.runtime.clock.sim_time_ns), command_id="bty-acc-1",
                )
                self.assertTrue(acc.get("ok"), acc)
                target_sid = str(acc["bounty"]["target_ship_id"])
                self.assertIn(target_sid, world.scheduler.nodes)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])

                # Undock hesper_01; verify dark bounty target obeys strict A21 FoW (invisible before ping!)
                world.runtime.dispatch({"ship_id": "hesper_01", "type": "claim", "seat": "helm", "principal_id": cap_id, "session": f"{cap_id}:s1"})
                world.runtime.dispatch({"ship_id": "hesper_01", "type": "undock", "principal_id": cap_id, "session": f"{cap_id}:s1"})
                bv_dark = build_bridge_view(
                    account_id=cap_id, ship_id="hesper_01",
                    runtime=world.runtime, auth=world.auth,
                    catalogue=world.catalogue, scheduler=world.scheduler,
                    combat=world.combat, trade=world.trade,
                )
                self.assertNotIn(target_sid, [s["ship_id"] for s in bv_dark["nearby_ships"]])

                # Close to 1.0 km, ping, engage PDC + fire railgun -> verify 3D dir_world, pdc_tracers & combat_fx_events!
                n_h = world.scheduler.nodes["hesper_01"]
                n_t = world.scheduler.nodes[target_sid]
                n_h.q_wxyz = (1.0, 0.0, 0.0, 0.0)
                world.runtime.registry.get("hesper_01").actor.motion.q = (1.0, 0.0, 0.0, 0.0)
                n_t.position_m = add(n_h.position_m, (1_000.0, 0.0, 0.0))
                n_t.velocity_mps = tuple(n_h.velocity_mps)
                n_t.q_wxyz = (0.0, 0.0, 0.0, 1.0)
                world.runtime.dispatch({"ship_id": "hesper_01", "type": "sensor_ping", "principal_id": cap_id, "session": f"{cap_id}:s1"})
                world.runtime.dispatch({"ship_id": "hesper_01", "type": "set_pdc_mode", "mode": "INTERCEPT", "principal_id": cap_id, "session": f"{cap_id}:s1"})
                world.runtime.dispatch({"ship_id": "hesper_01", "type": "fire", "target_id": target_sid, "principal_id": cap_id, "session": f"{cap_id}:s1"})
                world.combat.launch_ordnance(
                    target_sid, principal_id="npc_director", session="npc_ai",
                    target_id="hesper_01", ordnance_kind="torpedo", now_ns=int(world.runtime.clock.sim_time_ns),
                )
                world.advance_by_seconds(0.1)
                bv_live = build_bridge_view(
                    account_id=cap_id, ship_id="hesper_01",
                    runtime=world.runtime, auth=world.auth,
                    catalogue=world.catalogue, scheduler=world.scheduler,
                    combat=world.combat, trade=world.trade,
                )
                self.assertTrue(any("dir_world" in s for s in bv_live.get("salvos", [])), bv_live)
                self.assertTrue(len(bv_live.get("combat_fx_events", [])) > 0, bv_live)
                # Ensure Wire v=4 frame stays strictly <= 16,384 B with tracers & combat FX
                sn = world.auth.scoped_snapshot(cap_id, "hesper_01")
                sn["bridge_view"] = bv_live
                raw = encode_v4_frame(fit_v4_frame_budget({"v": 4, "type": "snapshot", "ship_id": "hesper_01", "snapshot": sn}))
                self.assertLessEqual(len(raw), MAX_WIRE_V4_FRAME_BYTES)

                # 2. Kill bounty raider -> exact-once escrow payout + immutable receipt + orbiting WRECK!
                for _ in range(4):
                    if n_t.fidelity == "DESTROYED":
                        break
                    world.combat.apply_combat_hit(
                        target_sid, damage=0.95, attacker_id="hesper_01",
                        weapon_label="Railgun slug", now_ns=int(world.runtime.clock.sim_time_ns),
                        preferred_subsystem="reactor",
                    )
                self.assertEqual(n_t.fidelity, "DESTROYED")
                self.assertEqual(world.trade.bounties[bid]["status"], "SETTLED")
                self.assertIsNotNone(world.trade.bounties[bid]["receipt_id"])
                self.assertEqual(int(world.trade.wallets[cap_wid]["balance_minor"]), bal0 + reward_m)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])

                # 3. Commission replacement rejected while hesper_01 is still alive!
                not_dead = world.commission_replacement_ship("hesper_01", station_id="ceres_low_depot", principal_id=cap_id)
                self.assertFalse(not_dead.get("ok"))
                self.assertEqual(not_dead.get("reason"), "ship_not_destroyed")

                # 4. Permanently destroy hesper_01 -> commission hesper_01_mk2 cleanly while keeping tombstone & wreck!
                for _ in range(4):
                    if n_h.fidelity == "DESTROYED":
                        break
                    world.combat.apply_combat_hit(
                        "hesper_01", damage=0.95, attacker_id=target_sid,
                        weapon_label="Torpedo", now_ns=int(world.runtime.clock.sim_time_ns),
                        preferred_subsystem="reactor",
                    )
                self.assertEqual(n_h.fidelity, "DESTROYED")
                old_wrecks = [r for r in world.runtime.registry.all_records() if r.kind == "WRECK" and r.manifest.get("origin_entity_id") == "hesper_01"]
                self.assertEqual(len(old_wrecks), 1)
                bal_pre_comm = int(world.trade.wallets[cap_wid]["balance_minor"])
                parts_pre = world.trade.available_stock_minor("ceres_low_depot", "machine_parts_kg")

                comm = world.commission_replacement_ship("hesper_01", station_id="ceres_low_depot", principal_id=cap_id)
                self.assertTrue(comm.get("ok"), comm)
                self.assertEqual(comm["new_ship_id"], "hesper_01_mk2")
                self.assertEqual(world.scheduler.nodes["hesper_01_mk2"].fidelity, "DOCKED")
                self.assertEqual(world.scheduler.nodes["hesper_01"].fidelity, "DESTROYED")
                self.assertIsNotNone(world.runtime.registry.get(old_wrecks[0].entity_id))
                self.assertEqual(int(world.trade.wallets[cap_wid]["balance_minor"]), bal_pre_comm - 150_000)
                self.assertLess(world.trade.available_stock_minor("ceres_low_depot", "machine_parts_kg"), parts_pre)
                self.assertTrue(world.trade.reconcile_ledger()["ok"])
                self.assertEqual(int(world.trade.phantom_replenishments), 0)

                # Persist & reload SQLite DB -> mk2 ship, old tombstone, old wreck, settled bounty & ledger all survive!
                world.close(clean_shutdown=True)
                w2 = open_ceres_universe(db)
                try:
                    self.assertIn("hesper_01_mk2", w2.scheduler.nodes)
                    self.assertEqual(w2.scheduler.nodes["hesper_01"].fidelity, "DESTROYED")
                    self.assertEqual(w2.trade.bounties[bid]["status"], "SETTLED")
                    self.assertTrue(w2.trade.reconcile_ledger()["ok"])
                finally:
                    w2.close()
            finally:
                try:
                    world.store.close()
                except Exception:
                    pass

    def test_observer_rbac_and_chrome_cdp_rearm_bounties_and_commission_e2e(self) -> None:
        chrome_bin = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        self.assertIsNotNone(chrome_bin, "Chrome/Chromium binary required for PU-22 Web E2E")

        td_ctx = tempfile.TemporaryDirectory(prefix="pu22_web_")
        td = Path(td_ctx.name)
        pu_port = _free_port()
        cdp_port = _free_port()
        pu_stop = threading.Event()
        pu_ready = threading.Event()
        pu_box: dict = {}

        def _run_pu() -> None:
            pu_loop = asyncio.new_event_loop()
            asyncio.set_event_loop(pu_loop)
            w, toks = create_ceres_universe(td / "pu22_web.db", seed=33, starter_drive="epstein_torch")
            inv = w.auth.create_invitation("acc_admin", target_role="MEMBER")
            obs = w.auth.redeem_invitation(inv["invite_code"], account_id="acc_obs", display_name="Observer")
            w.auth.grant_ship_role("acc_captain", "hesper_01", "acc_obs", "OBSERVER")
            # Deplete 4 railgun slugs on docked hesper_01 so REARM AMMO does real conserved work in Chrome E2E
            rec = w.runtime.registry.get("hesper_01")
            rec.actor.systems.railgun_ammo = max(0, rec.actor.systems.railgun_ammo_cap - 4)
            w.scheduler.nodes["hesper_01"].engineering.hull_integrity = 0.85
            pu_box["tokens"] = toks
            pu_box["obs_token"] = obs["token"]
            gw_p = PersistentApiGateway(
                w.runtime, w.store, w.auth, w.catalogue,
                bind_host="127.0.0.1", port=pu_port,
                recovery_mgr=w.recovery,
                planner_handler=w.autonomy.request_transfer_plans,
                autonomy_handler=w.autonomy,
                service_handler=w.services,
                comms_handler=w.comms,
                logistics_handler=w.logistics,
                combat_handler=w.combat,
                commission_replacement_handler=w.commission_replacement_ship,
                metrics_handler=w.collect_operational_metrics,
                director_handler=w.director,
            )

            async def _pump() -> None:
                while not pu_stop.is_set():
                    w.advance_by_seconds(1.0 / 60.0)
                    await asyncio.sleep(0.03)

            pu_loop.run_until_complete(gw_p.start())
            pu_box["pump"] = pu_loop.create_task(_pump())
            pu_ready.set()
            pu_loop.run_forever()
            try:
                pu_box["pump"].cancel()
                pu_loop.run_until_complete(gw_p.close())
            except Exception:
                pass
            w.close()
            pu_loop.close()

        pu_thread = threading.Thread(target=_run_pu, daemon=True)
        pu_thread.start()
        self.assertTrue(pu_ready.wait(6.0))

        cap_tok = pu_box["tokens"]["accounts"]["captain"]["token"]
        obs_tok = pu_box["obs_token"]

        # 1. Verify strict OBSERVER 403 RBAC across PU-22 endpoints
        for url, body in (
            (f"http://127.0.0.1:{pu_port}/api/v2/ships/hesper_01/services", {"service": "rearm_weapons"}),
            (f"http://127.0.0.1:{pu_port}/api/v2/bounties/bty_ceres_syndicate_01/accept", {"ship_id": "hesper_01"}),
            (f"http://127.0.0.1:{pu_port}/api/v2/ships/hesper_01/commission-replacement", {"station_id": "ceres_low_depot"}),
        ):
            st_c, out_c = _http_json(url, method="POST", body=body, headers={"Authorization": f"Bearer {obs_tok}"})
            self.assertEqual(st_c, 403, f"OBSERVER must get 403 on {url}, got {st_c}: {out_c}")

        # 2. Verify capabilities advertise PU-22 features
        st_h, hello_b = _http_json(f"http://127.0.0.1:{pu_port}/api/v2/hello")
        self.assertEqual(st_h, 200)
        caps = hello_b.get("server_capabilities", {})
        self.assertTrue(caps.get("rearm_weapons") and caps.get("bounty_contracts") and caps.get("hull_replacement"))

        # 3. Chrome CDP E2E: click REPAIR HULL & SYS, REARM AMMO, ACCEPT BOUNTY, CANCEL BOUNTY + overflow checks
        chrome_proc = subprocess.Popen(
            [
                chrome_bin, "--headless=new", "--disable-gpu", "--no-sandbox",
                f"--remote-debugging-port={cdp_port}", "--window-size=1440,960",
                f"--user-data-dir={td / 'chrome_prof'}", "about:blank",
            ],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        try:
            ws_url = None
            for _ in range(60):
                try:
                    code, targets = _http_json(f"http://127.0.0.1:{cdp_port}/json")
                    if code == 200 and targets:
                        ws_url = targets[0]["webSocketDebuggerUrl"]
                        break
                except Exception:
                    pass
                time.sleep(0.1)
            self.assertIsNotNone(ws_url, "Chrome CDP failed to start")

            pu_url = f"http://127.0.0.1:{pu_port}/universe#token={cap_tok}"
            _cdp_eval(ws_url, f"location.href = {json.dumps(pu_url)}; true;")
            time.sleep(1.5)

            res_ui = _cdp_eval(
                ws_url,
                """(async () => {
                    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
                    let errs = [];
                    window.addEventListener('error', (e) => errs.push(String(e.message || e)));
                    for (let i = 0; i < 40; i++) {
                        if (document.getElementById('puRearmBtn') && document.getElementById('puBountySelect')?.options?.length > 0 && document.getElementById('puBountySelect').value) break;
                        await sleep(100);
                    }
                    const ovDesktop = document.documentElement.scrollWidth - window.innerWidth;
                    document.getElementById('puRepairBtn')?.click();
                    await sleep(350);
                    document.getElementById('puRearmBtn')?.click();
                    await sleep(350);
                    const rearmStatus = document.getElementById('puAdminMsg')?.textContent || '';
                    document.getElementById('puBountyAcceptBtn')?.click();
                    await sleep(450);
                    const acceptStatus = document.getElementById('puAdminMsg')?.textContent || '';
                    document.getElementById('puBountyCancelBtn')?.click();
                    await sleep(450);
                    const cancelStatus = document.getElementById('puAdminMsg')?.textContent || '';

                    // Mobile 390px check
                    document.body.style.width = '390px';
                    document.documentElement.style.width = '390px';
                    const cbox = document.getElementById('puCombatBox')?.getBoundingClientRect();
                    return {
                        ok: true,
                        ovDesktop,
                        mobRight: cbox ? cbox.right : 999,
                        rearmStatus,
                        acceptStatus,
                        cancelStatus,
                        errs,
                    };
                })()""",
            )
            self.assertTrue(res_ui.get("ok"), res_ui)
            self.assertLessEqual(int(res_ui.get("ovDesktop", 99)), 2, res_ui)
            self.assertLessEqual(float(res_ui.get("mobRight", 999)), 394.0, res_ui)
            self.assertIn("REARMED", res_ui.get("rearmStatus", ""), res_ui)
            self.assertIn("BOUNTY ACCEPTED", res_ui.get("acceptStatus", ""), res_ui)
            self.assertIn("CANCELLED", res_ui.get("cancelStatus", ""), res_ui)
            self.assertEqual(res_ui.get("errs"), [])

            # Verify live ship state has 100% hull & 100% railgun ammo after browser clicks
            st_s, ship_st = _http_json(
                f"http://127.0.0.1:{pu_port}/api/v2/ships/hesper_01/state",
                headers={"Authorization": f"Bearer {cap_tok}"},
            )
            self.assertEqual(st_s, 200)
            cbt = ship_st["bridge_view"]["combat"]
            self.assertEqual(int(cbt["railgun_ammo"]), int(cbt["railgun_ammo_cap"]))
            self.assertAlmostEqual(float(ship_st["bridge_view"]["telemetry"]["hull_integrity"]), 1.0, places=2)
        finally:
            chrome_proc.terminate()
            try:
                chrome_proc.wait(timeout=3.0)
            except Exception:
                chrome_proc.kill()
            pu_stop.set()
            pu_thread.join(timeout=4.0)
            td_ctx.cleanup()


if __name__ == "__main__":
    unittest.main()
