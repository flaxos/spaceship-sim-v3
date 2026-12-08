import contextlib
import io
import json
import tempfile
from pathlib import Path
import unittest

from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.shipos import parse_phrase
from flight_lab.simulation import Simulation


class PhraseAndChatTests(unittest.TestCase):
    def _cmd(self, sim, session, seq, kind, **fields):
        msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": session, "seq": seq, "seen_tick": sim.tick}
        if kind in ("input", "arm"):
            msg = {"throttle": 0.0, "translation": [0.0, 0.0, 0.0], "rate": [0.0, 0.0, 0.0], **msg}
        msg.update(fields)
        return session, msg

    def test_chat_sync_and_phrase_parser(self):
        actions = parse_phrase("cap power 60 and purge cooling")
        self.assertEqual(len(actions), 2)
        self.assertEqual(actions[0]["action"], "reactor_cap")
        self.assertEqual(actions[1]["action"], "radiator_mode")

        nav_actions = parse_phrase("flip retrograde; align corsair_01; fire railgun")
        self.assertEqual([a["kind"] for a in nav_actions], ["assist", "assist", "fire"])

        with self.assertRaises(ValueError):
            parse_phrase("make coffee for helm")

        sim = Simulation("encounter_01", epoch="chat1", solo_mode=False)
        sim.step([
            self._cmd(sim, "h", 1, "claim", seat="helm"),
            self._cmd(sim, "e", 1, "claim", seat="engineering"),
        ])
        sim.step([
            self._cmd(sim, "h", 2, "chat", text="Prepare for high-G flip"),
            self._cmd(sim, "e", 2, "shipos", line="say Purge loops ready"),
        ])
        chat = sim.snapshot()["chat_log"]
        self.assertEqual([(c["seat"], c["text"]) for c in chat], [
            ("helm", "Prepare for high-G flip"),
            ("engineering", "Purge loops ready"),
        ])

    def test_draft_non_mutation_atomic_seat_denial_and_replay_parity(self):
        trace = io.StringIO()
        sim = Simulation("encounter_01", epoch="phr1", solo_mode=False)
        with contextlib.ExitStack() as stack:
            server = stack.enter_context(FlightServer(sim, trace=trace))
            import socket
            s_helm = stack.enter_context(socket.create_connection(server.address, timeout=2))
            s_eng = stack.enter_context(socket.create_connection(server.address, timeout=2))
            server._poll(0.1)
            peers = list(server.peers)
            h_id, e_id = peers[0], peers[1]
            seqs = {h_id: 0, e_id: 0}

            def send(sock, sid, kind, **fields):
                seqs[sid] += 1
                msg = {"v": 2, "type": kind, "epoch": sim.epoch, "session": sid, "seq": seqs[sid], "seen_tick": sim.tick}
                msg.update(fields)
                sock.sendall((json.dumps(msg) + "\n").encode())
                server._poll(0.05)
                server._advance(seqs[sid] / 60.0, 0.0)
                last = json.loads(trace.getvalue().splitlines()[-1])
                return last["acks"], last["events"]

            send(s_helm, h_id, "claim", seat="helm")
            send(s_eng, e_id, "claim", seat="engineering")

            # Draft multi-seat command from Engineering including Ops action while Ops unheld
            send(s_eng, e_id, "phrase_draft", line="cap power 60 and go silent")
            snap = sim.snapshot()
            draft = snap["draft_plans"][e_id]
            self.assertEqual(draft["blocked_seats"], ["ops"])
            self.assertAlmostEqual(snap["reactor_cap"], 1.0)
            self.assertEqual(snap["policy"], "TRACK_ONLY")

            # Atomic confirmation fails WITHOUT partial reactor mutation!
            acks, _ = send(s_eng, e_id, "phrase_confirm", draft_id=draft["draft_id"], accept=True)
            self.assertEqual(acks[0]["status"], "denied")
            self.assertEqual(acks[0]["reason"], "wrong_seat")
            self.assertAlmostEqual(sim.snapshot()["reactor_cap"], 1.0)

            # Cancel draft cleanly
            acks_c, _ = send(s_eng, e_id, "phrase_confirm", draft_id=draft["draft_id"], accept=False)
            self.assertEqual(acks_c[0]["status"], "accepted")
            self.assertNotIn(e_id, sim.snapshot()["draft_plans"])

            # Engineering-only draft confirms and executes identically in replay
            send(s_eng, e_id, "phrase_draft", line="cap power 60 and purge cooling")
            did = sim.snapshot()["draft_plans"][e_id]["draft_id"]
            acks_ok, _ = send(s_eng, e_id, "phrase_confirm", draft_id=did, accept=True)
            self.assertEqual(acks_ok[0]["status"], "accepted")
            self.assertAlmostEqual(sim.snapshot()["reactor_cap"], 0.60)
            self.assertEqual(sim.snapshot()["radiator_mode"], "COOL_PURGE")

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "phrase.jsonl"
            p.write_text(trace.getvalue(), encoding="utf-8")
            summary = replay(p, return_summary=True)
            self.assertGreater(summary["ticks"], 0)
