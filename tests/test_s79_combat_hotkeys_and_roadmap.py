"""Sprint 79 (ADR-073) automated Python verification:
- Phase 18 roadmap & ADR-073..ADR-076 presence
- Combat hotkeys & Dual-VKB button wiring in cockpit scripts
- Live Simulation('knife_fight_01') executes the exact hotkey wire sequence in solo mode
  and enforces Ops seat authority in multi-crew mode
- sector_sandbox_v2 idle Wire v=3 snapshot stays <= 15,000 B
"""

import json
import unittest
from pathlib import Path

from flight_lab.simulation import Simulation

ROOT = Path(__file__).resolve().parents[1]


class TestSprint79CombatHotkeysAndRoadmap(unittest.TestCase):
    def test_phase_18_roadmap_and_adrs_recorded(self):
        roadmap = (ROOT / "ROADMAP.md").read_text(encoding="utf-8")
        for s in ("Sprint 79", "Sprint 80", "Sprint 81", "Sprint 82", "Sprint 83"):
            self.assertIn(s, roadmap)
        decisions = (ROOT / "DECISIONS.md").read_text(encoding="utf-8")
        for adr in ("ADR-073", "ADR-074", "ADR-075", "ADR-076"):
            self.assertIn(adr, decisions)
        self.assertTrue((ROOT / "docs" / "SPRINT_79_COMBAT_HOTKEYS_AND_HOTAS.md").is_file())

    def test_combat_hotkeys_and_hotas_wiring_present(self):
        hk_txt = (ROOT / "cockpit" / "combat_hotkeys.gd").read_text(encoding="utf-8")
        for tok in ("KEY_2", "KEY_3", "KEY_4", "KEY_5", "KEY_6", "KEY_7", "KEY_8", "KEY_P", "MOUSE_BUTTON_LEFT", "MOUSE_BUTTON_MIDDLE", "resolve_hotas_button"):
            self.assertIn(tok, hk_txt)
        helm_txt = (ROOT / "cockpit" / "helm.gd").read_text(encoding="utf-8")
        for tok in ("combat_hotkeys.gd", "_is_pointer_over_ui", "_dispatch_combat_action", "poll_button_presses", "hotkey_flash_slot"):
            self.assertIn(tok, helm_txt)
        pilot_txt = (ROOT / "cockpit" / "pilot_input.gd").read_text(encoding="utf-8")
        for tok in ("COMBAT_BUTTONS", "poll_button_presses", "button_states", "_valid_button_binding"):
            self.assertIn(tok, pilot_txt)

    def test_live_knife_fight_solo_hotkey_wire_sequence_and_multicrew_guard(self):
        def _cmd(sim, sess, seq, kind, **fields):
            msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": sess, "seq": seq, "seen_tick": sim.tick}
            msg.update(fields)
            return sess, msg

        # 1. Solo mode: one pilot holds helm + ops and can execute the entire hotkey combat loop
        sim = Simulation("knife_fight_01", seed=79, epoch="s79_solo", solo_mode=True)
        seq = 0

        def send(req_type, **payload):
            nonlocal seq
            seq += 1
            return sim.step([_cmd(sim, "pilot_1", seq, req_type, **payload)])

        # Claim helm & arm (with neutral controls), then verify same-tick solo auto-claim ops + KEY_7 subsystem aim
        send("claim", seat="helm")
        send("arm", throttle=0.0, translation=[0.0, 0.0, 0.0], rate=[0.0, 0.0, 0.0])
        seq += 2
        acks, _ = sim.step([
            _cmd(sim, "pilot_1", seq - 1, "claim", seat="ops"),
            _cmd(sim, "pilot_1", seq, "ops", action="target_subsystem", params={"subsystem": "drive_a"}),
        ])
        self.assertEqual([a.get("status") for a in acks], ["accepted", "accepted"], acks)
        self.assertEqual(sim.ships["vanguard"].target_subsystem, "drive_a")
        # KEY_2: designate lock on corsair_raider
        acks, _ = send("ops", action="designate", params={"target_id": "corsair_raider"})
        self.assertTrue(any(a.get("status") == "accepted" for a in acks), acks)
        # Step until solid lock achieved
        for _ in range(260):
            sim.step()
            fc = (sim.snapshot().get("fire_control") or {})
            if fc.get("state") == "LOCKED":
                break
        self.assertEqual((sim.snapshot().get("fire_control") or {}).get("state"), "LOCKED")
        # KEY_3: launch_salvo ripple x2
        ord_before = sim.ships["vanguard"].systems.ordnance_ammo
        acks, _ = send("ops", action="launch_salvo", params={"count": 2, "target_id": "corsair_raider"})
        self.assertTrue(any(a.get("status") == "accepted" for a in acks), acks)
        for _ in range(45):
            sim.step()
        self.assertLess(sim.ships["vanguard"].systems.ordnance_ammo, ord_before)
        # KEY_5: manual PDC burst
        acks, _ = send("ops", action="pdc_burst", params={})
        self.assertTrue(any(a.get("status") == "accepted" for a in acks), acks)
        # KEY_6: countermeasure
        cm_before = sim.ships["vanguard"].systems.cm_ammo
        acks, _ = send("ops", action="launch_countermeasure", params={})
        self.assertTrue(any(a.get("status") == "accepted" for a in acks), acks)
        self.assertEqual(sim.ships["vanguard"].systems.cm_ammo, cm_before - 1)
        # Shift+2: clear lock via designate empty target_id
        acks, _ = send("ops", action="designate", params={"target_id": ""})
        self.assertTrue(any(a.get("status") == "accepted" for a in acks), acks)
        self.assertEqual((sim.snapshot().get("fire_control") or {}).get("state", "IDLE"), "IDLE")

        # 2. Multi-crew mode: helm pilot WITHOUT ops seat is rejected on ops combat actions
        sim_mc = Simulation("knife_fight_01", seed=79, epoch="s79_mc", solo_mode=False)
        sim_mc.step([
            _cmd(sim_mc, "helm_1", 1, "claim", seat="helm"),
            _cmd(sim_mc, "ops_2", 1, "claim", seat="ops"),
        ])
        acks_mc, _ = sim_mc.step([
            _cmd(sim_mc, "helm_1", 2, "ops", action="designate", params={"target_id": "corsair_raider"}),
        ])
        self.assertTrue(any(a.get("status") == "denied" and a.get("reason") == "wrong_seat" for a in acks_mc), acks_mc)

    def test_sector_sandbox_v2_wire_budget(self):
        sim = Simulation("sector_sandbox_v2")
        payload = json.dumps(sim.snapshot(), separators=(",", ":")).encode("utf-8")
        self.assertLessEqual(len(payload), 15000, f"Wire snapshot exceeded 15,000 B: {len(payload)} B")


if __name__ == "__main__":
    unittest.main()
