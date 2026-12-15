"""Trace the original restore semantics through the same server boundary used live."""
import io
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

from flight_lab.operations.recovery import MODULE
from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.simulation import Simulation
from flight_lab.wire import send_frame
from test_tactical_watch import WatchCase


class TacticalReplayTests(WatchCase):
    def _rows(self, trace):
        return [json.loads(row) for row in trace.splitlines()]

    def _trace_and_replay(self, flight, steps=(), *, version=3):
        trace = io.StringIO()
        with FlightServer(flight, trace=trace, wire_version=version) as server:
            with socket.create_connection(server.address, timeout=2) as peer:
                server._poll(.1)
                session, = server.peers
                for seq, (kind, fields) in enumerate(steps, 1):
                    message = dict(v=version, type=kind, epoch=flight.epoch, session=session,
                                   seq=seq, seen_tick=flight.tick, **fields)
                    peer.sendall(send_frame(message))
                    server._poll(.1)
                    server._advance(seq / 60, 0)
                server._advance((len(steps) + 1) / 60, 0)
        rows = self._rows(trace.getvalue())
        with tempfile.TemporaryDirectory() as folder:
            trace_path = Path(folder) / "resume.jsonl"
            trace_path.write_text(trace.getvalue(), encoding="utf-8")
            self.assertEqual(replay(trace_path), len(rows))
            self.assertEqual(replay(trace_path, return_summary=True)["outcome"], flight.outcome)
        return rows

    def test_loaded_pod_can_settle_and_replay_from_original_checkpoint(self):
        self.start("finders_keepers_01")
        self.do("survey", "rescue", "contest", "adjudicate", "approach", "pod")
        checkpoint = self.sim.export_checkpoint(continuous=True)
        with tempfile.TemporaryDirectory() as folder:
            saved = Path(folder) / "pod.json"
            saved.write_text(json.dumps(checkpoint), encoding="utf-8")
            resumed = Simulation.from_checkpoint(saved, solo_mode=False)
        self.assertEqual(resumed.primary_ship.systems.cargo_kg, 80)
        self.assertEqual(resumed._find_contact(MODULE)["mass_kg"], 260)
        serial = resumed.operation.serial
        rows = self._trace_and_replay(resumed, [
            ("claim", {"seat": "tactical"}),
            ("tactical", {"action": "south", "serial": serial}),
            ("tactical", {"action": "settle", "serial": serial + 1}),
        ])
        self.assertEqual(rows[0]["tick"], checkpoint["tick"] + 1)
        self.assertEqual(rows[0]["checkpoint_origin"]["checkpoint"], checkpoint)
        self.assertTrue(all("checkpoint_origin" not in row for row in rows[1:]))
        self.assertEqual(resumed.outcome, "PARTIAL")
        self.assertEqual(resumed.primary_ship.sector.credits, 46)

    def test_pending_decision_is_invalidated_once_and_seat_must_be_reclaimed(self):
        self.start()
        self.do("check_in", "read_kite", "report_12")
        self.act("protect", settle=False)
        checkpoint = self.sim.export_checkpoint(continuous=True)
        checkpoint["operation"]["pending"].update(session="old-operator", seat="tactical", grant=3, seq=5)
        serial = checkpoint["operation"]["serial"]
        resumed = Simulation.from_checkpoint(checkpoint, solo_mode=False)
        self.assertEqual(resumed.operation.serial, serial + 1)
        self.assertFalse(resumed.pilot.held_seats("t"))
        rows = self._trace_and_replay(resumed, [
            ("tactical", {"action": "protect", "serial": serial}),
            ("claim", {"seat": "tactical"}),
            ("tactical", {"action": "protect", "serial": serial}),
        ], version=2)
        self.assertEqual(rows[0]["checkpoint_origin"]["checkpoint"]["operation"]["pending"], {"action": "protect"})
        self.assertEqual(rows[0]["acks"][0]["reason"], "unowned")
        self.assertEqual(rows[2]["acks"][0]["reason"], "stale_decision")
        self.assertEqual(resumed.operation.results["spent"], 0)

    def test_programmatic_arm_restore_uses_recorded_restore_mode(self):
        self.start("flight_lab_02", seat="helm")
        neutral = {"throttle": 0, "translation": [0, 0, 0], "rate": [0, 0, 0]}
        self.send("input", **neutral)
        self.send("arm", **neutral)
        checkpoint = self.sim.export_checkpoint(continuous=True)
        self.assertTrue(checkpoint["pilot"]["armed"])
        for resume_armed in (False, True):
            resumed = Simulation.from_checkpoint(checkpoint, resume_armed=resume_armed)
            rows = self._trace_and_replay(resumed)
            self.assertIs(rows[0]["checkpoint_origin"]["resume_armed"], resume_armed)
            self.assertIs(rows[0]["snapshot"]["armed"], resume_armed)
            self.assertIsNone(rows[0]["snapshot"]["seat_owners"]["helm"])

    def test_auth_requirement_can_replay_without_storing_the_join_credential(self):
        self.start()
        checkpoint = self.sim.export_checkpoint(continuous=True)
        checkpoint["join_token"] = "legacy-unused-credential"
        ship = checkpoint["ships"][self.sim.primary_ship_id]
        ship["seat_owners"] = {"tactical": "old-operator"}
        resumed = Simulation.from_checkpoint(checkpoint, join_token="original-join-secret")
        checkpoint["tick"] += 100  # The loaded origin must be independent of the caller's dict.
        rows = self._trace_and_replay(resumed, [
            ("claim", {"seat": "tactical"}),
            ("auth", {"token": "wrong-credential"}),
        ])
        self.assertEqual(rows[0]["acks"][0]["reason"], "auth_required")
        self.assertEqual(rows[1]["acks"][0]["reason"], "invalid_token")
        origin = rows[0]["checkpoint_origin"]
        self.assertEqual(origin["checkpoint"]["tick"] + 1, rows[0]["tick"])
        self.assertTrue(origin["auth_required"])
        for omitted in ("join_token", "seat_owners", "legacy-unused-credential", "original-join-secret"):
            self.assertNotIn(omitted, json.dumps(origin))

    def test_fresh_trace_keeps_existing_format(self):
        self.start()
        fresh = Simulation(self.sim.fixture)
        rows = self._trace_and_replay(fresh, [("claim", {"seat": "tactical"})])
        self.assertEqual(rows[0]["tick"], 1)
        self.assertNotIn("checkpoint_origin", rows[0])

    def test_fresh_and_resumed_traces_keep_the_selected_primary_hull(self):
        for fixture, hull in (("after_silence_01", "bastion_gunship"), ("drydock_fit_01", "lab_ship")):
            with self.subTest(fixture=fixture, hull=hull):
                fresh = Simulation(fixture, hull_id=hull)
                rows = self._trace_and_replay(fresh, [("claim", {"seat": "tactical"})])
                self.assertEqual(rows[0]["snapshot"]["hull_id"], hull)
                loaded = Simulation.from_checkpoint(fresh.export_checkpoint(continuous=True))
                resumed = self._trace_and_replay(loaded, [("claim", {"seat": "tactical"})])
                self.assertEqual(resumed[0]["snapshot"]["hull_id"], hull)
                if fixture == "after_silence_01":
                    self.assertEqual(loaded.ships["resolute"].systems.hull_id, "heavy_tug")

    def test_load_save_trace_cli_writes_a_self_contained_trace(self):
        self.start()
        self.do("check_in", "read_kite", "report_12")
        self.act("protect", settle=False)
        checkpoint = self.sim.export_checkpoint(continuous=True)
        with tempfile.TemporaryDirectory() as folder:
            saved = Path(folder) / "pending.json"
            trace_path = Path(folder) / "resume.jsonl"
            saved.write_text(json.dumps(checkpoint), encoding="utf-8")
            run = subprocess.run([
                sys.executable, "-m", "flight_lab.server", "--wire-v3", "--crew", "--ticks", "3",
                "--load-save", str(saved), "--trace", str(trace_path),
            ], capture_output=True, text=True, timeout=5)
            self.assertEqual(run.returncode, 0, run.stderr)
            saved.unlink()
            rows = self._rows(trace_path.read_text(encoding="utf-8"))
            self.assertEqual([row["tick"] for row in rows], list(range(checkpoint["tick"] + 1, checkpoint["tick"] + 4)))
            self.assertEqual(replay(trace_path), 3)
