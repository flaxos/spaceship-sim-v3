"""Sprint 73 — Salvage as one complete job: positive run, wrong-berth recovery, cold disk reload & no duplicate payout."""
import json
from pathlib import Path
import tempfile
import unittest

from flight_lab.simulation import Simulation
from flight_lab.wire import send_frame


def _msg(sim, session, seq, msg_type, **fields):
    return (session, {"v": 2, "type": msg_type, "epoch": sim.epoch, "session": session, "seq": seq, "seen_tick": sim.tick, **fields})


def _do(sim, session, seq, msg_type, **fields):
    return sim.step([_msg(sim, session, seq, msg_type, **fields)])


class Sprint73SalvageJobTests(unittest.TestCase):
    def test_manifest_framing_and_wire_budget(self):
        sim = Simulation("salvage_job_01", seed=73, solo_mode=True)
        snap = sim.snapshot()
        self.assertEqual(snap["hull_id"], "heavy_tug")
        self.assertEqual(snap["tether_max_n"], 900.0)
        self.assertEqual(snap["credits"], 0)
        self.assertIn("salvage_ice_core_01", snap["contracts"])
        job = snap["contracts"]["salvage_ice_core_01"]
        self.assertEqual(job["target_id"], "freight_pod_08")
        self.assertEqual(job["dest_berth"], "tycho_south_collar")
        self.assertEqual(job["customer"], "Tycho Union Logistics")
        self.assertEqual(job["reward_credits"], 650)
        self.assertEqual(job["status"], "AVAILABLE")
        self.assertIn("ceres_north_collar", snap["berth_ids"])
        self.assertIn("tycho_south_collar", snap["berth_ids"])
        self.assertNotIn("salvage_receipt", snap)
        self.assertNotIn("salvage_rejection", snap)
        self.assertLessEqual(len(send_frame(snap)), 15000)

        # Zero idle wire-budget regression on sector_sandbox_v2
        sb = Simulation("sector_sandbox_v2", seed=330, solo_mode=True)
        sb_snap = sb.snapshot()
        self.assertNotIn("salvage_rejection", sb_snap)
        self.assertLessEqual(len(send_frame(sb_snap)), 15000)

    def test_positive_full_job_accept_grapple_winch_deliver_receipt(self):
        sim = Simulation("salvage_job_01", seed=73, solo_mode=True)
        sess = "tug_pilot"
        seq = 1
        _do(sim, sess, seq, "claim", seat="helm"); seq += 1

        # 1. Accept job
        acks, events = _do(sim, sess, seq, "contract", contract_id="salvage_ice_core_01"); seq += 1
        self.assertTrue(any(e["reason"] == "contract_accepted" for e in events))
        self.assertEqual(sim.snapshot()["active_contract_id"], "salvage_ice_core_01")

        # 2. Out-of-range grapple denied cleanly
        acks, _ = _do(sim, sess, seq, "tether", action="attach", target_id="freight_pod_08"); seq += 1
        self.assertEqual(acks[-1]["status"], "denied")
        self.assertEqual(acks[-1]["reason"], "out_of_tether_range")

        # 3. Too-fast relative speed grapple denied cleanly
        pod = sim._find_contact("freight_pod_08")
        sim.primary_ship.motion.position = (pod["position_m"][0] - 14.0, pod["position_m"][1], 0.0)
        sim.primary_ship.motion.velocity = (1.2, 0.0, 0.0)
        acks, _ = _do(sim, sess, seq, "tether", action="attach", target_id="freight_pod_08"); seq += 1
        self.assertEqual(acks[-1]["status"], "denied")
        self.assertEqual(acks[-1]["reason"], "relative_speed_too_high")

        # 4. Match speed within envelope (<=22 m, <=0.55 m/s) -> attach + reel -> momentum conserved
        sim.primary_ship.motion.velocity = (0.0, 0.0, 0.0)
        acks, events = _do(sim, sess, seq, "tether", action="attach", target_id="freight_pod_08"); seq += 1
        self.assertEqual(acks[-1]["status"], "accepted")
        self.assertTrue(any(e["reason"] == "tether_attached" for e in events))

        _do(sim, sess, seq, "tether", action="reel", target_id=None); seq += 1
        for _ in range(90):
            sim.step()
        tug = sim.primary_ship
        self.assertEqual(tug.tether.state, "ATTACHED")
        self.assertGreater(tug.tether.peak_tension_n, 5.0)
        self.assertLess(tug.tether.peak_tension_n, 900.0)
        # Momentum conservation along X (initial total momentum was 0)
        px = tug.motion.velocity[0] * tug.systems.mass_kg + pod["velocity_mps"][0] * pod["mass_kg"]
        self.assertAlmostEqual(px, 0.0, places=5)

        # 5. Deliver inside booked receiving collar (tycho_south_collar <=120 m, <=1.5 m/s)
        dest = sim._find_contact("tycho_south_collar")
        tug.motion.position = (dest["position_m"][0] + 28.0, dest["position_m"][1], 0.0)
        tug.motion.velocity = (0.0, 0.0, 0.0)
        pod["position_m"] = [dest["position_m"][0] + 40.0, dest["position_m"][1], 0.0]
        pod["velocity_mps"] = [0.0, 0.0, 0.0]
        _, events = sim.step()
        self.assertTrue(any(e["reason"] == "cargo_received" for e in events))
        self.assertTrue(any(e["reason"] == "contract_completed" for e in events))

        snap = sim.snapshot()
        self.assertEqual(snap["credits"], 650)
        self.assertIsNone(snap["active_contract_id"])
        self.assertIn("salvage_ice_core_01", snap["completed_contracts"])
        self.assertEqual(snap["contracts"]["salvage_ice_core_01"]["status"], "COMPLETED")
        self.assertEqual(snap["tether_state"], "FREE")
        rcp = snap.get("salvage_receipt")
        self.assertIsInstance(rcp, dict)
        self.assertEqual(rcp["id"], "RCV-salvage_ice_core_01")
        self.assertEqual(rcp["custodian"], "tycho_south_collar")
        self.assertEqual(rcp["berth_id"], "tycho_south_collar")
        self.assertEqual(rcp["customer"], "Tycho Union Logistics")
        self.assertEqual(rcp["reward_credits"], 650)
        self.assertGreater(rcp["peak_load_n"], 0.0)
        self.assertTrue(rcp["credited"])
        self.assertEqual(pod.get("custodian"), "tycho_south_collar")
        self.assertTrue(pod.get("delivered"))

    def test_wrong_berth_rejection_preserves_custody_and_recovers_to_booked_berth(self):
        sim = Simulation("salvage_job_01", seed=73, solo_mode=True)
        sess = "tug_pilot"
        seq = 1
        _do(sim, sess, seq, "claim", seat="helm"); seq += 1
        _do(sim, sess, seq, "claim", seat="ops"); seq += 1
        _do(sim, sess, seq, "contract", contract_id="salvage_ice_core_01"); seq += 1

        pod = sim._find_contact("freight_pod_08")
        tug = sim.primary_ship
        tug.motion.position = (pod["position_m"][0] - 12.0, pod["position_m"][1], 0.0)
        tug.motion.velocity = (0.0, 0.0, 0.0)
        _do(sim, sess, seq, "tether", action="attach", target_id="freight_pod_08"); seq += 1
        self.assertEqual(tug.tether.state, "ATTACHED")

        # Approach wrong receiving berth (ceres_north_collar)
        wrong = sim._find_contact("ceres_north_collar")
        tug.motion.position = (wrong["position_m"][0] + 22.0, wrong["position_m"][1], 0.0)
        tug.motion.velocity = (0.0, 0.0, 0.0)
        pod["position_m"] = [wrong["position_m"][0] + 34.0, wrong["position_m"][1], 0.0]
        pod["velocity_mps"] = [0.0, 0.0, 0.0]
        _, events = sim.step()

        rej_events = [e for e in events if e["reason"] == "salvage_transfer_rejected"]
        self.assertEqual(len(rej_events), 1)
        self.assertEqual(rej_events[0]["berth_id"], "ceres_north_collar")
        self.assertEqual(rej_events[0]["expected_berth"], "tycho_south_collar")
        self.assertEqual(rej_events[0]["custodian"], "resolute")

        snap = sim.snapshot()
        self.assertEqual(snap["credits"], 0)
        self.assertEqual(snap["active_contract_id"], "salvage_ice_core_01")
        self.assertEqual(snap["tether_state"], "ATTACHED")
        self.assertNotIn("salvage_receipt", snap)
        rej = snap.get("salvage_rejection")
        self.assertIsInstance(rej, dict)
        self.assertEqual(rej["berth_id"], "ceres_north_collar")
        self.assertEqual(rej["expected_berth"], "tycho_south_collar")
        self.assertEqual(rej["custodian"], "resolute")

        # Explicit deliver_salvage at wrong berth is also denied while preserving custody
        acks, _ = _do(sim, sess, seq, "ops", action="deliver_salvage", params={}); seq += 1
        self.assertEqual(acks[-1]["status"], "denied")
        self.assertEqual(acks[-1]["reason"], "wrong_receiving_berth")
        self.assertEqual(sim.snapshot()["tether_state"], "ATTACHED")
        self.assertEqual(sim.snapshot()["credits"], 0)

        # Leave wrong berth (>180 m away) -> rejection clears cleanly
        tug.motion.position = (0.0, 0.0, 0.0)
        pod["position_m"] = [12.0, 0.0, 0.0]
        sim.step()
        self.assertNotIn("salvage_rejection", sim.snapshot())

        # Divert and deliver at booked berth (tycho_south_collar) -> succeeds cleanly!
        dest = sim._find_contact("tycho_south_collar")
        tug.motion.position = (dest["position_m"][0] + 24.0, dest["position_m"][1], 0.0)
        tug.motion.velocity = (0.0, 0.0, 0.0)
        pod["position_m"] = [dest["position_m"][0] + 36.0, dest["position_m"][1], 0.0]
        pod["velocity_mps"] = [0.0, 0.0, 0.0]
        _, events = sim.step()
        self.assertTrue(any(e["reason"] == "cargo_received" for e in events))
        final_snap = sim.snapshot()
        self.assertEqual(final_snap["credits"], 650)
        self.assertEqual(final_snap["salvage_receipt"]["custodian"], "tycho_south_collar")
        self.assertNotIn("salvage_rejection", final_snap)

    def test_cold_disk_save_reload_mid_tow_and_post_receipt_no_duplicate_payout(self):
        with tempfile.TemporaryDirectory() as tmp:
            mid_save = Path(tmp) / "mid_tow.json"
            done_save = Path(tmp) / "post_receipt.json"

            # Phase A: Accept, attach, spool winch, and save mid-tow checkpoint to disk via sector_save
            sim = Simulation("salvage_job_01", seed=73, solo_mode=True, sector_save_path=mid_save)
            sess = "tug_pilot"
            seq = 1
            _do(sim, sess, seq, "claim", seat="helm"); seq += 1
            _do(sim, sess, seq, "contract", contract_id="salvage_ice_core_01"); seq += 1

            pod = sim._find_contact("freight_pod_08")
            sim.primary_ship.motion.position = (pod["position_m"][0] - 13.0, pod["position_m"][1], 0.0)
            sim.primary_ship.motion.velocity = (0.0, 0.0, 0.0)
            _do(sim, sess, seq, "tether", action="attach", target_id="freight_pod_08"); seq += 1
            _do(sim, sess, seq, "tether", action="reel", target_id=None); seq += 1
            for _ in range(75):
                sim.step()
            pre_peak = sim.primary_ship.tether.peak_tension_n
            self.assertGreater(pre_peak, 5.0)

            acks, events = _do(sim, sess, seq, "sector_save"); seq += 1
            self.assertEqual(acks[-1]["status"], "accepted")
            self.assertTrue(any(e["reason"] == "sector_saved" for e in events))
            self.assertTrue(mid_save.exists())
            saved_json = json.loads(mid_save.read_text(encoding="utf-8"))
            self.assertEqual(saved_json["scenario_id"], "salvage_job_01")
            saved_pod = next(c for c in saved_json["contacts"] if c["id"] == "freight_pod_08")
            saved_peak = saved_json["tether"]["peak_tension_n"]

            # Phase B: Cold reload from disk mid-tow -> verify tether, spool, peak load & contract preserved
            reloaded = Simulation.from_checkpoint(mid_save, solo_mode=True)
            reloaded.sector_save_path = done_save
            rsnap = reloaded.snapshot()
            self.assertEqual(rsnap["active_contract_id"], "salvage_ice_core_01")
            self.assertEqual(rsnap["tether_state"], "ATTACHED")
            self.assertEqual(rsnap["tether_target"], "freight_pod_08")
            self.assertEqual(rsnap["tether_spool"], "REEL")
            self.assertAlmostEqual(rsnap["tether_peak_n"], round(saved_peak, 2), places=1)
            rpod = reloaded._find_contact("freight_pod_08")
            self.assertEqual(rpod["position_m"], saved_pod["position_m"])

            # Complete delivery on the reloaded instance & save post-receipt checkpoint to disk
            rseq = 1
            _do(reloaded, "pilot_2", rseq, "claim", seat="helm"); rseq += 1
            dest = reloaded._find_contact("tycho_south_collar")
            reloaded.primary_ship.motion.position = (dest["position_m"][0] + 20.0, dest["position_m"][1], 0.0)
            reloaded.primary_ship.motion.velocity = (0.0, 0.0, 0.0)
            rpod["position_m"] = [dest["position_m"][0] + 30.0, dest["position_m"][1], 0.0]
            rpod["velocity_mps"] = [0.0, 0.0, 0.0]
            _, events = reloaded.step()
            self.assertTrue(any(e["reason"] == "cargo_received" for e in events))
            receipt_before = dict(reloaded.snapshot()["salvage_receipt"])
            self.assertEqual(reloaded.snapshot()["credits"], 650)

            _do(reloaded, "pilot_2", rseq, "sector_save"); rseq += 1
            self.assertTrue(done_save.exists())

            # Phase C: Cold reload AFTER delivery -> verify receipt, credits & strict NO duplicate payout!
            post = Simulation.from_checkpoint(done_save, solo_mode=True)
            psnap = post.snapshot()
            self.assertEqual(psnap["credits"], 650)
            self.assertIsNone(psnap["active_contract_id"])
            self.assertEqual(psnap["completed_contracts"], ["salvage_ice_core_01"])
            self.assertEqual(psnap["contracts"]["salvage_ice_core_01"]["status"], "COMPLETED")
            self.assertEqual(psnap["salvage_receipt"], receipt_before)

            pseq = 1
            _do(post, "pilot_3", pseq, "claim", seat="helm"); pseq += 1
            _do(post, "pilot_3", pseq, "claim", seat="ops"); pseq += 1
            # Re-accept must be denied
            acks, events = _do(post, "pilot_3", pseq, "contract", contract_id="salvage_ice_core_01"); pseq += 1
            self.assertEqual(acks[-1]["status"], "denied")
            self.assertIn("contract_already_completed", acks[-1]["reason"])
            self.assertEqual(post.snapshot()["credits"], 650)

            # Re-deliver must be denied
            acks, events = _do(post, "pilot_3", pseq, "ops", action="deliver_salvage", params={}); pseq += 1
            self.assertEqual(acks[-1]["status"], "denied")
            self.assertEqual(acks[-1]["reason"], "no_active_salvage_contract")
            self.assertEqual(post.snapshot()["credits"], 650)

            # Stepping 60 ticks inside receiving collar emits zero duplicate receipts or payouts
            for _ in range(60):
                _, evs = post.step()
                self.assertFalse(any(e["reason"] in ("cargo_received", "contract_completed") for e in evs))
            self.assertEqual(post.snapshot()["credits"], 650)
            self.assertEqual(post.snapshot()["salvage_receipt"], receipt_before)


if __name__ == "__main__":
    unittest.main()
