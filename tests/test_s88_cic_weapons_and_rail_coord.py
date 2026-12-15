"""Sprint 88: Full CIC Tactical Weapons Deck & authentic CIC-Helm Railgun Coordination."""
import math
import unittest

from flight_lab.simulation import Simulation


def _quat_z(deg: float):
    h = math.radians(deg) * 0.5
    return (math.cos(h), 0.0, 0.0, math.sin(h))


def _cmd(sim: Simulation, session: str, seq: int, kind: str, **extra):
    payload = {
        "v": 2,
        "type": kind,
        "session": session,
        "seq": seq,
        "epoch": sim.epoch,
        "seen_tick": sim.tick,
    }
    payload.update(extra)
    return (session, payload)


class TestSprint88CicWeaponsAndRailCoord(unittest.TestCase):
    def test_solo_align_and_fire_rail_slews_on_rcs_and_fires_on_boresight(self) -> None:
        sim = Simulation("knife_fight_01")
        sess = "solo_pilot"
        ship = sim.ships["vanguard"]
        # Rotate ship 45 deg off-axis from Corsair Raider so boresight starts misaligned
        ship.motion.q = _quat_z(45.0)
        ship.motion.omega_body = (0.0, 0.0, 0.0)
        sim._refresh_all_tracks()

        ammo_before = ship.systems.railgun_ammo
        acks, evs = sim.step([
            _cmd(sim, sess, 1, "claim", seat="helm"),
            _cmd(sim, sess, 2, "claim", seat="ops"),
            _cmd(sim, sess, 3, "ops", action="request_rail_align", params={
                "target_id": "corsair_raider",
                "subsystem": "drive_a",
                "auto_fire": True,
            }),
        ])
        self.assertEqual(acks[2]["status"], "accepted")
        self.assertTrue(any(e.get("reason") == "rail_align_requested" for e in evs))
        snap0 = sim.snapshot_for("vanguard")
        rar = snap0.get("rail_align_request")
        self.assertIsNotNone(rar)
        self.assertEqual(rar["mode"], "AUTO_SLEW")
        self.assertTrue(rar["auto_fire"])
        self.assertEqual(rar["subsystem"], "drive_a")
        self.assertEqual(ship.assist.mode, "ALIGN_TARGET")

        # Step up to 360 ticks (6 s) -> RCS slews onto lead boresight and fires automatically!
        fired_ev = None
        for _ in range(360):
            _a, step_evs = sim.step([])
            for e in step_evs:
                if e.get("reason") == "railgun_fired" and e.get("ship_id") == "vanguard":
                    fired_ev = e
                    break
            if fired_ev is not None:
                break

        self.assertIsNotNone(fired_ev, "Expected Align & Fire Rail to finish slewing and fire spinal railgun")
        self.assertEqual(ship.systems.railgun_ammo, ammo_before - 1)
        self.assertIsNone(ship.rail_align_request, "rail_align_request clears cleanly after firing")
        self.assertEqual(ship.assist.mode, "MANUAL", "ALIGN_TARGET releases cleanly after firing")

    def test_multicrew_rail_align_request_sends_helm_cue_without_stealing_controls(self) -> None:
        sim = Simulation("knife_fight_01", solo_mode=False)
        ship = sim.ships["vanguard"]
        ship.motion.q = _quat_z(30.0)
        sim._refresh_all_tracks()

        acks, evs = sim.step([
            _cmd(sim, "helm_p1", 1, "claim", seat="helm"),
            _cmd(sim, "ops_p2", 1, "claim", seat="ops"),
            _cmd(sim, "ops_p2", 2, "ops", action="request_rail_align", params={
                "target_id": "corsair_raider",
                "subsystem": "reactor",
                "auto_fire": True,  # Backend MUST refuse auto_fire when another human holds Helm!
            }),
        ])
        self.assertEqual(acks[2]["status"], "accepted")
        snap = sim.snapshot_for("vanguard")
        rar = snap.get("rail_align_request")
        self.assertIsNotNone(rar)
        self.assertEqual(rar["mode"], "HELM_CUE")
        self.assertFalse(rar["auto_fire"], "Multi-crew rail align must NEVER auto-slew or hijack human Helm")
        self.assertEqual(ship.assist.mode, "MANUAL", "Human Helm assist mode must remain untouched")
        self.assertEqual(rar["target_id"], "corsair_raider")
        self.assertEqual(rar["subsystem"], "reactor")

        # Checkpoint round-trip preserves active rail_align_request
        ckpt = sim.export_checkpoint()
        restored = Simulation.from_checkpoint(ckpt)
        self.assertIsNotNone(restored.ships["vanguard"].rail_align_request)
        self.assertEqual(restored.ships["vanguard"].rail_align_request["mode"], "HELM_CUE")

        # Cancel clears cleanly
        acks2, evs2 = sim.step([_cmd(sim, "ops_p2", 3, "ops", action="cancel_rail_align", params={})])
        self.assertEqual(acks2[0]["status"], "accepted")
        self.assertIsNone(sim.snapshot_for("vanguard").get("rail_align_request"))
        self.assertTrue(any(e.get("reason") == "rail_align_cleared" for e in evs2))

    def test_full_cic_weapons_deck_commands_and_automated_helm_align_fire(self) -> None:
        sim = Simulation("knife_fight_01")
        sess = "cic_tac"
        ship = sim.ships["vanguard"]
        # Vacant Helm (automated / solo CIC) still allows Align & Fire Rail + full weapons deck!
        acks, _ = sim.step([
            _cmd(sim, sess, 1, "claim", seat="ops"),
            _cmd(sim, sess, 2, "ops", action="target_subsystem", params={"subsystem": "reactor"}),
            _cmd(sim, sess, 3, "ops", action="designate", params={"target_id": "corsair_raider"}),
            _cmd(sim, sess, 4, "ops", action="set_pdc_mode", params={"mode": "BOTH"}),
            _cmd(sim, sess, 5, "ops", action="set_jammer", params={"enabled": True}),
        ])
        for i, a in enumerate(acks):
            self.assertEqual(a["status"], "accepted", f"cmd {i} denied: {a}")
        self.assertEqual(ship.target_subsystem, "reactor")
        self.assertEqual(ship.pdc.mode, "BOTH")
        self.assertTrue(ship.systems.jammer_enabled)

        # Wait for solid fire-control lock, then fire a 2x missile ripple salvo + heavy torpedo!
        for _ in range(200):
            sim.step([])
            if ship.fc_state == "LOCKED":
                break
        self.assertEqual(ship.fc_state, "LOCKED")
        acks2, evs2 = sim.step([
            _cmd(sim, sess, 6, "ops", action="launch_salvo", params={"count": 2, "target_id": "corsair_raider"}),
            _cmd(sim, sess, 7, "ops", action="launch_torpedo", params={"target_id": "corsair_raider"}),
        ])
        self.assertEqual(acks2[0]["status"], "accepted")
        self.assertEqual(acks2[1]["status"], "accepted")
        self.assertTrue(any(e.get("reason") == "salvo_ripple_queued" for e in evs2))
        self.assertTrue(any(e.get("reason") == "torpedo_launched" for e in evs2))


if __name__ == "__main__":
    unittest.main()
