"""Regression tests for Flight Audit P2 (F4.3):
Contact Visibility & FoW-Preserving Taxonomy across authoritative bridge_view,
wire_v4 budget truncation signalling, and live Chrome Web /universe rendering.
"""
from __future__ import annotations

import asyncio
import json
import math
import shutil
import tempfile
import unittest
from pathlib import Path

from flight_lab.motion import add
from flight_lab.universe.bridge_view import MAX_NEARBY_SHIP_RANGE_M, build_bridge_view
from flight_lab.universe.ceres_world import create_sol_universe
from flight_lab.universe.engineering import ShipEngineeringState
from flight_lab.universe.gateway_v2 import PersistentApiGateway
from flight_lab.universe.propulsion import get_propulsion_profile
from flight_lab.universe.scheduler import HybridShipNode
from flight_lab.universe.wire_v4 import MAX_WIRE_V4_FRAME_BYTES, fit_v4_frame_budget
from tools.tactical_browser_smoke import chrome as cdp_chrome


def _find_chrome() -> str | None:
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _spawn_ungranted_npc(world, ship_id: str, pos_m: tuple[float, float, float], vel_mps: tuple[float, float, float]) -> None:
    """Add an ungranted rival/NPC vessel in Ceres orbit (must NEVER leak via A21 FoW)."""
    world.runtime.registry.spawn_ship(
        ship_id=ship_id,
        hull_id="lab_courier",
        created_ns=int(world.runtime.clock.sim_time_ns),
        position_m=list(pos_m),
        velocity_mps=list(vel_mps),
        drive_profile="ceres_courier_ntr",
        faction="rival",
        owner_account_id="acc_rival_npc",
        frame_id="BCI:ceres",
        fidelity="ACTIVE",
    )
    node = HybridShipNode(
        ship_id=ship_id,
        primary_body_id="ceres",
        epoch_ns=int(world.runtime.clock.sim_time_ns),
        position_m=tuple(pos_m),
        velocity_mps=tuple(vel_mps),
        fidelity="ACTIVE",
        profile=get_propulsion_profile("ceres_courier_ntr"),
        engineering=ShipEngineeringState(),
        faction="rival",
    )
    world.scheduler.add_node(node)


class PUContactVisibilityP2Tests(unittest.TestCase):
    def test_contact_visibility_end_to_end_fow_occlusion_range_and_truncation(self) -> None:
        """F4.3: Verify FoW zero-leak, station/body occlusion, >100km out-of-range accounting, and wire_v4 truncation flags."""
        with tempfile.TemporaryDirectory() as td:
            w, _ = create_sol_universe(Path(td) / "vis.db", npc_count=0, starter_drive="epstein_torch", player_ships=3)
            try:
                w.runtime.start()
                h1 = w.scheduler.nodes["hesper_01"]

                # Spawn two ungranted NPCs: one at 500 m (inside tactical range) and one at 300 km (outside tactical range)
                _spawn_ungranted_npc(w, "npc_ceres_rival_near", add(h1.position_m, (0.0, 500.0, 0.0)), h1.velocity_mps)
                _spawn_ungranted_npc(w, "npc_ceres_rival_far", add(h1.position_m, (0.0, 300_000.0, 0.0)), h1.velocity_mps)

                # 1. t=0: meridian_02 across ceres_low_depot (160 m, station-occluded), kestrel_03 at 633.3 km (out-of-range)
                bv0 = build_bridge_view(
                    account_id="acc_captain", ship_id="hesper_01", runtime=w.runtime,
                    auth=w.auth, catalogue=w.catalogue, scheduler=w.scheduler,
                )
                self.assertIsNotNone(bv0)
                self.assertEqual(bv0["nearby_ships_range_m"], MAX_NEARBY_SHIP_RANGE_M)
                self.assertEqual(bv0["nearby_ships_truncated"], 0)
                self.assertEqual(bv0["out_of_range_ship_count"], 1)

                near_ids0 = [s["ship_id"] for s in bv0["nearby_ships"]]
                oor_ids0 = [s["ship_id"] for s in bv0["fleet_contacts_out_of_range"]]
                self.assertEqual(near_ids0, ["meridian_02"])
                self.assertEqual(oor_ids0, ["kestrel_03"])
                # Strict A21 FoW: neither ungranted NPC may appear anywhere in bridge_view!
                self.assertNotIn("npc_ceres_rival_near", json.dumps(bv0))
                self.assertNotIn("npc_ceres_rival_far", json.dumps(bv0))

                m2_0 = bv0["nearby_ships"][0]
                self.assertAlmostEqual(m2_0["range_m"], 160.0, delta=2.0)
                self.assertTrue(m2_0["occluded"])
                self.assertEqual(m2_0["occluded_by"], "station:ceres_low_depot")
                self.assertEqual(m2_0["visibility"], "OCCLUDED")
                self.assertEqual(m2_0["docked_station_id"], "ceres_low_depot")

                k3_0 = bv0["fleet_contacts_out_of_range"][0]
                self.assertGreater(k3_0["range_m"], MAX_NEARBY_SHIP_RANGE_M)
                self.assertEqual(k3_0["visibility"], "OUT_OF_RANGE")
                self.assertEqual(k3_0["docked_station_id"], "ceres_high_depot")

                # 2. Body limb occlusion check (grazing chord through Ceres radius 473 km inside 100 km range)
                m2_node = w.scheduler.nodes["meridian_02"]
                saved_h1_pos, saved_h1_fid = h1.position_m, h1.fidelity
                saved_m2_pos, saved_m2_fid = m2_node.position_m, m2_node.fidelity
                r_ceres = w.catalogue.bodies["ceres"].radius_m
                h1.fidelity = "ACTIVE"
                m2_node.fidelity = "ACTIVE"
                h1.position_m = (r_ceres + 800.0, 40_000.0, 0.0)
                m2_node.position_m = (r_ceres + 800.0, -40_000.0, 0.0)
                # Chord midpoint is (r_ceres + 800, 0, 0)? Wait: put points at (r_ceres - 500, +-45_000) -> radius sqrt((r-500)^2 + 45000^2) > r, midpoint < r!
                h1.position_m = (r_ceres - 500.0, 45_000.0, 0.0)
                m2_node.position_m = (r_ceres - 500.0, -45_000.0, 0.0)
                bv_body = build_bridge_view(
                    account_id="acc_captain", ship_id="hesper_01", runtime=w.runtime,
                    auth=w.auth, catalogue=w.catalogue, scheduler=w.scheduler,
                )
                m2_body = next(s for s in bv_body["nearby_ships"] if s["ship_id"] == "meridian_02")
                self.assertTrue(m2_body["occluded"])
                self.assertEqual(m2_body["occluded_by"], "body:ceres")
                self.assertEqual(m2_body["visibility"], "OCCLUDED")
                h1.position_m, h1.fidelity = saved_h1_pos, saved_h1_fid
                m2_node.position_m, m2_node.fidelity = saved_m2_pos, saved_m2_fid

                # 3. t=60 s after departing ceres_low_depot: meridian_02 is in clear line of sight (~3.27 km)
                res = w.autonomy.request_transfer_plans(
                    ship_id="hesper_01", principal_id="acc_captain",
                    request={"dest_station_id": "ceres_high_depot"},
                )
                bal = next(c for c in res["candidates"] if c["profile_name"] == "BALANCED")
                w.autonomy.approve_plan(bal["plan_id"], "acc_captain", {"candidate_hash": bal["candidate_hash"]})
                w.advance_by_seconds(60.0)
                bv60 = build_bridge_view(
                    account_id="acc_captain", ship_id="hesper_01", runtime=w.runtime,
                    auth=w.auth, catalogue=w.catalogue, scheduler=w.scheduler,
                )
                m2_60 = next(s for s in bv60["nearby_ships"] if s["ship_id"] == "meridian_02")
                self.assertGreater(m2_60["range_m"], 1_000.0)
                self.assertFalse(m2_60["occluded"])
                self.assertEqual(m2_60["visibility"], "CLEAR")
                self.assertNotIn("occluded_by", m2_60)

                # 4. Forced wire_v4 budget truncation MUST emit nearby_ships_truncated > 0 & wire_truncated=True (never silent!)
                bloated_frame = {
                    "v": 4,
                    "type": "keyframe",
                    "state": {
                        "filler": "x" * 13_500,
                        "bridge_view": {
                            "nearby_ships": [
                                {"ship_id": f"wing_{i}", "range_m": 100.0 * (i + 1), "rel_position_m": [100.0 * i, 0.0, 0.0], "pad": "y" * 350}
                                for i in range(6)
                            ],
                            "fleet_contacts_out_of_range": [
                                {"ship_id": f"far_{i}", "range_m": 250_000.0 * (i + 1), "position_m": [1e6, 0.0, 0.0], "pad": "z" * 250}
                                for i in range(4)
                            ],
                            "nearby_ships_truncated": 0,
                            "out_of_range_truncated": 0,
                        },
                    },
                }
                fitted = fit_v4_frame_budget(bloated_frame)
                encoded = (json.dumps(fitted, separators=(",", ":"), sort_keys=True) + "\n").encode("utf-8")
                self.assertLessEqual(len(encoded), MAX_WIRE_V4_FRAME_BYTES)
                bv_fit = fitted["state"]["bridge_view"]
                self.assertTrue(bv_fit.get("wire_truncated"))
                self.assertGreater(int(bv_fit.get("nearby_ships_truncated", 0)), 0)
                self.assertEqual(len(bv_fit["nearby_ships"]) + int(bv_fit["nearby_ships_truncated"]), 6)
                self.assertGreater(int(bv_fit.get("out_of_range_truncated", 0)), 0)
                self.assertEqual(len(bv_fit["fleet_contacts_out_of_range"]) + int(bv_fit["out_of_range_truncated"]), 4)
            finally:
                w.close(clean_shutdown=True)

    def test_live_chrome_web_universe_renders_permitted_contacts_without_fow_leak(self) -> None:
        """F4.3: Live headless Chromium on /universe renders meridian_02 & kestrel_03 on canvas + DOM strip with zero FoW leak."""
        chrome_bin = _find_chrome()
        if not chrome_bin:
            self.skipTest("Chrome/Chromium binary not available")

        async def _run() -> None:
            with tempfile.TemporaryDirectory() as td:
                w, tokens = create_sol_universe(Path(td) / "web_vis.db", npc_count=0, starter_drive="epstein_torch", player_ships=3)
                w.runtime.start()
                h1 = w.scheduler.nodes["hesper_01"]
                _spawn_ungranted_npc(w, "npc_hidden_fow_99", add(h1.position_m, (0.0, 500.0, 0.0)), h1.velocity_mps)

                gw = PersistentApiGateway(
                    w.runtime,
                    w.store,
                    w.auth,
                    w.catalogue,
                    bind_host="127.0.0.1",
                    port=0,
                    recovery_mgr=w.recovery,
                    planner_handler=w.autonomy.request_transfer_plans,
                    autonomy_handler=w.autonomy,
                    service_handler=w.services,
                    comms_handler=w.comms,
                    logistics_handler=w.logistics,
                    metrics_handler=w.collect_operational_metrics,
                    advance_milestone_handler=w.advance_to_milestone,
                )
                host, port = await gw.start()
                cap_tok = tokens["accounts"]["captain"]["token"]
                url = f"http://{host}:{port}/universe#token={cap_tok}&ship=hesper_01"
                try:
                    async with cdp_chrome(chrome_bin, Path(td), "p2-contacts") as browser:
                        for vp_name, vw, vh, is_mob in [("desktop", 1440, 960, False), ("mobile", 390, 844, True)]:
                            await browser.call(
                                "Emulation.setDeviceMetricsOverride",
                                width=vw, height=vh, deviceScaleFactor=1, mobile=is_mob,
                            )
                            await browser.navigate(url)
                            await browser.wait(
                                "window.__puMapState && Array.isArray(window.__puMapState.nearbyShipsDrawn) && window.__puMapState.nearbyShipsDrawn.includes('meridian_02')",
                                f"meridian_02 drawn on {vp_name} canvas",
                                timeout=10.0,
                            )
                            snap = await browser.evaluate("""(() => {
                                const ms = window.__puMapState || {};
                                const boxes = window.__puCanvasLabelBoxes || [];
                                const contactsTxt = (document.getElementById('puContactsReadout')?.textContent || '');
                                const bodyTxt = document.body.innerText || '';
                                let overlaps = 0;
                                for (let i = 0; i < boxes.length; i++) {
                                    for (let j = i + 1; j < boxes.length; j++) {
                                        const a = boxes[i], b = boxes[j];
                                        if (!(a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y)) {
                                            overlaps++;
                                        }
                                    }
                                }
                                return {
                                    nearby: ms.nearbyShipsDrawn || [],
                                    oor: ms.outOfRangeShipsDrawn || [],
                                    trunc: ms.nearbyShipsTruncated || 0,
                                    labels: boxes.map((b) => b.text),
                                    overlaps,
                                    contactsTxt,
                                    leakedNpc: bodyTxt.includes('npc_hidden_fow_99') || bodyTxt.includes('NPC HIDDEN FOW 99'),
                                    overflowPx: document.documentElement.scrollWidth - window.innerWidth,
                                };
                            })()""")
                            self.assertIn("meridian_02", snap["nearby"], f"{vp_name}: {snap}")
                            self.assertIn("kestrel_03", snap["oor"], f"{vp_name}: {snap}")
                            self.assertFalse(snap["leakedNpc"], f"{vp_name} leaked ungranted NPC!")
                            self.assertTrue(any("MERIDIAN 02" in t for t in snap["labels"]), f"{vp_name}: {snap['labels']}")
                            self.assertTrue(any("KESTREL 03" in t for t in snap["labels"]), f"{vp_name}: {snap['labels']}")
                            self.assertEqual(snap["overlaps"], 0, f"{vp_name} canvas label overlap: {snap['labels']}")
                            self.assertIn("MERIDIAN 02", snap["contactsTxt"])
                            self.assertIn("OCCLUDED", snap["contactsTxt"])
                            self.assertIn("KESTREL 03", snap["contactsTxt"])
                            self.assertIn("OUT OF RANGE", snap["contactsTxt"])
                            self.assertLessEqual(snap["overflowPx"], 2, f"{vp_name} overflow={snap['overflowPx']}")
                        self.assertEqual(browser.errors, [])
                finally:
                    await gw.close()
                    w.close(clean_shutdown=True)

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
