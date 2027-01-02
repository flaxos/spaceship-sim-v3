"""Track H · G-01 verification: Opt-in remote Web alerts & manual 6-DOF RCS / tow trim (ADR-160)."""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
import queue
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.universe.ceres_world import create_ceres_universe, create_sol_universe  # noqa: E402
from flight_lab.universe.clock import NS_PER_SECOND  # noqa: E402
from flight_lab.universe.gateway_v2 import PersistentApiGateway  # noqa: E402
from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import _http_json  # noqa: E402
from tools.tactical_browser_smoke import chrome as cdp_chrome  # noqa: E402


class _G01GwThread:
    """Thread-safe gateway wrapper exposing `run_on_world(fn)` on the SQLite owner loop."""

    def __init__(self, db_path: Path, *, seed: int = 6102) -> None:
        self.db_path = db_path
        self.seed = seed
        self.url = ""
        self.creds: dict = {}
        self.world = None
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._tasks: queue.Queue = queue.Queue()
        self._err: BaseException | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=20.0)
        if self._err is not None:
            raise self._err

    def run_on_world(self, fn, timeout: float = 10.0):
        done = threading.Event()
        box: dict = {}
        self._tasks.put((fn, done, box))
        if not done.wait(timeout=timeout):
            raise TimeoutError("Timed out running task on world thread")
        if "err" in box:
            raise box["err"]
        return box.get("val")

    def _run(self) -> None:
        try:
            asyncio.run(self._main())
        except BaseException as exc:
            self._err = exc
            self._ready.set()

    async def _main(self) -> None:
        world, creds = create_sol_universe(self.db_path, seed=self.seed, npc_count=0, starter_drive="epstein_torch")
        world.runtime.start()
        self.world = world
        self.creds = creds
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
            combat_handler=world.combat,
            logistics_handler=world.logistics,
            metrics_handler=world.collect_operational_metrics,
            advance_milestone_handler=world.advance_to_milestone,
            on_admin_spawn_ship=world.spawn_player_ship,
        )
        host, port = await gw.start()
        self.url = f"http://{host}:{port}"
        self._ready.set()
        try:
            while not self._stop.is_set():
                while True:
                    try:
                        fn, done, box = self._tasks.get_nowait()
                    except queue.Empty:
                        break
                    try:
                        box["val"] = fn(world)
                    except BaseException as exc:
                        box["err"] = exc
                    finally:
                        done.set()
                await asyncio.sleep(0.02)
        finally:
            await gw.close()
            world.close(clean_shutdown=True)

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10.0)


class TestG01RemoteAlertsAndTrim(unittest.TestCase):
    def test_01_6dof_trim_impulse_and_gentle_tow_pace_simulation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="g01_sim_") as td:
            world, creds = create_ceres_universe(Path(td) / "g01.db", seed=6101, npc_count=0, starter_drive="epstein_torch", player_ships=2)
            try:
                cap_id = creds["accounts"]["captain"]["account_id"]
                world.runtime.start()
                sid = "hesper_01"
                sess = "g01_helm_s1"

                c_res = world.runtime.dispatch({"type": "claim", "ship_id": sid, "seat": "helm", "principal_id": cap_id, "session": sess})
                self.assertEqual(c_res.get("status"), "accepted", c_res)
                u_res = world.runtime.dispatch({"type": "undock", "ship_id": sid, "principal_id": cap_id, "session": sess})
                self.assertEqual(u_res.get("status"), "accepted", u_res)
                a_res = world.runtime.dispatch({
                    "type": "arm", "ship_id": sid, "principal_id": cap_id, "session": sess,
                    "throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0],
                })
                self.assertEqual(a_res.get("status"), "accepted", a_res)

                node = world.scheduler.nodes[sid]
                v0 = tuple(node.velocity_mps)

                # Step in 0.1 s substeps refreshing manual input (matching the 150 ms Web hold loop)
                for _ in range(5):
                    in_res = world.runtime.dispatch({
                        "type": "input", "ship_id": sid, "principal_id": cap_id, "session": sess,
                        "throttle": 0.0, "translation": [0.35, 0.0, 0.0], "rate": [0.0, 0.0, 0.0],
                    })
                    self.assertEqual(in_res.get("status"), "accepted", in_res)
                    world.advance_to(int(world.runtime.clock.sim_time_ns) + int(0.1 * NS_PER_SECOND))
                v1 = tuple(node.velocity_mps)
                dv_fwd = sum((b - a) ** 2 for a, b in zip(v0, v1)) ** 0.5
                self.assertGreater(dv_fwd, 0.01, f"Expected measurable FWD trim delta-v, got {dv_fwd}")

                # Zero translation and test gentle TOW PACE 10% throttle changes velocity without snapping tether
                for _ in range(5):
                    in_z = world.runtime.dispatch({
                        "type": "input", "ship_id": sid, "principal_id": cap_id, "session": sess,
                        "throttle": 0.10, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0],
                    })
                    self.assertEqual(in_z.get("status"), "accepted", in_z)
                    world.advance_to(int(world.runtime.clock.sim_time_ns) + int(0.1 * NS_PER_SECOND))
                v2 = tuple(node.velocity_mps)
                dv_tow = sum((b - a) ** 2 for a, b in zip(v1, v2)) ** 0.5
                self.assertGreater(dv_tow, 0.02, f"Expected gentle 10% throttle delta-v, got {dv_tow}")

                # Undock friendly meridian_02, position 60 m away matched in velocity, attach tether, tow at 10%
                world.runtime.grant_ship_role("meridian_02", cap_id, "CAPTAIN")
                c2 = world.runtime.dispatch({"type": "claim", "ship_id": "meridian_02", "seat": "helm", "principal_id": cap_id, "session": "g01_m2"})
                self.assertEqual(c2.get("status"), "accepted", (list(world.scheduler.nodes.keys()), c2))
                u2 = world.runtime.dispatch({"type": "undock", "ship_id": "meridian_02", "principal_id": cap_id, "session": "g01_m2"})
                self.assertEqual(u2.get("status"), "accepted", u2)
                m2 = world.scheduler.nodes["meridian_02"]
                m2.position_m = tuple(p + d for p, d in zip(node.position_m, (60.0, 0.0, 0.0)))
                m2.velocity_mps = tuple(node.velocity_mps)
                world.sync_ship_actors_from_nodes()
                att = world.runtime.dispatch({
                    "type": "tether", "ship_id": sid, "action": "attach", "target_id": "meridian_02",
                    "principal_id": cap_id, "session": sess,
                })
                self.assertEqual(att.get("status"), "accepted", att)
                for _ in range(10):
                    world.runtime.dispatch({
                        "type": "input", "ship_id": sid, "principal_id": cap_id, "session": sess,
                        "throttle": 0.10, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0],
                    })
                    world.advance_to(int(world.runtime.clock.sim_time_ns) + int(0.1 * NS_PER_SECOND))
                teth_info = world.combat.get_tether_snapshot_for_ship(sid, int(world.runtime.clock.sim_time_ns))
                self.assertEqual(teth_info["state"], "ATTACHED", teth_info)
                self.assertLess(float(teth_info.get("tension_n", 0.0)), float(teth_info.get("max_tension_n", 12000.0)))
            finally:
                world.close(clean_shutdown=True)

    @unittest.skipUnless(
        bool(shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")),
        "Chrome/Chromium binary required for CDP alerts & trim verification",
    )
    def test_02_opt_in_alerts_and_6dof_trim_live_chrome_cdp(self) -> None:
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
        assert chrome is not None
        with tempfile.TemporaryDirectory(prefix="g01_cdp_") as td:
            td_p = Path(td)
            with mock.patch.dict(os.environ, {"SSV3_UAT_FEEDBACK_DIR": str(td_p / "fb")}):
                gw = _G01GwThread(td_p / "g01_cdp.db", seed=6102)
                gw.start()
                try:
                    tok = gw.creds["accounts"]["captain"]["token"]
                    cap_id = gw.creds["accounts"]["captain"]["account_id"]
                    sc_h, hello = _http_json(f"{gw.url}/api/v2/hello")
                    self.assertEqual(sc_h, 200)
                    self.assertTrue(hello["server_capabilities"]["pu_remote_alerts_and_trim"])

                    async def _run_cdp() -> None:
                        async with cdp_chrome(chrome, td_p, "g01-web") as browser:
                            await browser.call("Emulation.setDeviceMetricsOverride", width=1440, height=960, deviceScaleFactor=1, mobile=False)
                            await browser.navigate(f"{gw.url}/universe#token={tok}&ship=hesper_01")
                            await browser.wait(
                                "document.getElementById('puWebAlertsToggleBtn') && document.getElementById('puTrimDetails') && document.getElementById('puStreamPill')?.dataset?.streamState === 'live'",
                                "G-01 alerts toggle & trim panel loaded over WS v4",
                                timeout=12.0,
                            )

                            # 1. Enable opt-in Web Alerts inside #puSettingsPopover
                            await browser.evaluate("document.getElementById('puWebAlertsToggleBtn').click()")
                            await browser.wait(
                                "document.getElementById('puWebAlertsToggleBtn').textContent.includes('ALERTS: ON')",
                                "ALERTS toggle flipped ON",
                                timeout=5.0,
                            )

                            # 2. Trigger incoming hail on world thread & verify remote alert banner surfaces it
                            gw.run_on_world(lambda w: w.comms.trigger_encounter(
                                ship_id="hesper_01", encounter_kind="DISTRESS_BEACON",
                                now_ns=int(w.runtime.clock.sim_time_ns), respect_light_delay=False,
                            ))
                            await browser.wait(
                                "document.getElementById('puRemoteAlertBanner') && !document.getElementById('puRemoteAlertBanner').hidden && document.getElementById('puRemoteAlertText').textContent.includes('INCOMING HAIL')",
                                "Incoming hail surfaced in #puRemoteAlertBanner",
                                timeout=12.0,
                            )

                            await browser.evaluate("document.getElementById('puRemoteAlertOpenBtn').click()")
                            opened = await browser.call("Runtime.evaluate", expression="({commsOpen: Boolean(document.getElementById('puCommsDeckDetails')?.open), bannerHidden: Boolean(document.getElementById('puRemoteAlertBanner')?.hidden)})", returnByValue=True)
                            o_val = opened["result"].get("value") or {}
                            self.assertTrue(o_val.get("commsOpen"), o_val)
                            self.assertTrue(o_val.get("bannerHidden"), o_val)

                            # 3. Trigger a sector crisis on world thread & verify alert banner fires
                            gw.run_on_world(lambda w: w.trigger_sector_crisis(kind="STATION_SHORTAGE_CRISIS", station_id="ceres_high_depot"))
                            await browser.wait(
                                "document.getElementById('puRemoteAlertBanner') && !document.getElementById('puRemoteAlertBanner').hidden && document.getElementById('puRemoteAlertText').textContent.includes('SECTOR EVENT')",
                                "Sector crisis surfaced in #puRemoteAlertBanner",
                                timeout=12.0,
                            )
                            await browser.evaluate("document.getElementById('puRemoteAlertDismissBtn').click()")

                            # 4. Undock via world thread, open Trim via Tether shortcut, click FWD pulse, verify input accepted & auto-zeroed
                            def _undock(w):
                                w.runtime.dispatch({"type": "claim", "ship_id": "hesper_01", "seat": "helm", "principal_id": cap_id, "session": "prep_undock"})
                                w.runtime.dispatch({"type": "undock", "ship_id": "hesper_01", "principal_id": cap_id, "session": "prep_undock"})
                                w.runtime.dispatch({"type": "release", "ship_id": "hesper_01", "seat": "helm", "principal_id": cap_id, "session": "prep_undock"})
                                return tuple(w.scheduler.nodes["hesper_01"].velocity_mps)

                            gw.run_on_world(_undock)
                            await browser.evaluate("document.getElementById('puTetherOpenTrimBtn').click()")
                            trim_open = await browser.call("Runtime.evaluate", expression="Boolean(document.getElementById('puTrimDetails')?.open)", returnByValue=True)
                            self.assertTrue(trim_open["result"].get("value"))

                            await browser.evaluate("document.querySelector('[data-trim-trans=\"1,0,0\"]').click()")
                            await browser.wait(
                                "(document.getElementById('puAdminMsg')?.textContent || '').includes('TRIM FWD: accepted')",
                                "FWD trim pulse accepted by server",
                                timeout=8.0,
                            )
                            await asyncio.sleep(0.45)
                            # After 250 ms fine pulse completes, demand must return to neutral (0, 0, 0)
                            trans = gw.run_on_world(lambda w: tuple(w.runtime.registry.get("hesper_01").actor.pilot.translation))
                            self.assertEqual(trans, (0.0, 0.0, 0.0), trans)

                            errs = [e for e in getattr(browser, "errors", []) if "SyntaxError" in e or "ReferenceError" in e or "TypeError" in e]
                            self.assertEqual(errs, [], errs)

                    asyncio.run(_run_cdp())
                finally:
                    gw.stop()


if __name__ == "__main__":
    unittest.main()
