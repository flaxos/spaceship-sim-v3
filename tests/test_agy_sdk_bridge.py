import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest

from flight_lab.agy_bridge import (
    AI_STUDIO_KEY_URL,
    AntigravityTranslator,
    build_antigravity_config,
    import_antigravity_sdk,
)
from flight_lab.nl_bridge import create_nl_translator, summarize_bridge_context
from flight_lab.replay import replay
from flight_lab.server import FlightServer
from flight_lab.shipos_cli import ShipOSClient
from flight_lab.simulation import Simulation
from flight_lab.wire import VERSION_V3
from tools.agy_crew_agent import (
    AgyCrewSession,
    CREW_TOOL_NAMES,
    build_crew_agent_config,
    detect_human_yield,
    validate_crew_command,
)


class _FakePolicyMod:
    @staticmethod
    def deny_all():
        return ("deny", "*")

    @staticmethod
    def allow(name):
        return ("allow", name)


class _FakeTypesMod:
    class AgentBehavior:
        AUTONOMOUS = "AUTONOMOUS"
        INTERACTIVE = "INTERACTIVE"

    class CapabilitiesConfig:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

    class BudgetConfig:
        def __init__(self, **kwargs):
            self.kwargs = kwargs


class _FakeConfigObj:
    def __init__(self, kind, **kwargs):
        self.kind = kind
        self.kwargs = kwargs
        self.is_lightweight = False

    def lightweight(self):
        self.is_lightweight = True
        return self


def _fake_sdk():
    return SimpleNamespace(
        Agent=object,
        LocalAgentConfig=lambda **kw: _FakeConfigObj("gemini", **kw),
        LocalOpenAIAgentConfig=lambda **kw: _FakeConfigObj("local_openai", **kw),
        LiteRTAgentConfig=lambda **kw: _FakeConfigObj("litert", **kw),
        types=_FakeTypesMod,
        policy=_FakePolicyMod,
    )


class AntigravitySdkBridgeTests(unittest.TestCase):
    def test_sdk_config_builder_policies_budgets_and_missing_sdk_hint(self):
        # Missing optional SDK raises actionable setup message when google-antigravity is absent
        if "google.antigravity" not in sys.modules:
            with self.assertRaises(RuntimeError) as ctx:
                import_antigravity_sdk()
            msg = str(ctx.exception)
            self.assertIn("pip install google-antigravity", msg)
            self.assertIn(AI_STUDIO_KEY_URL, msg)

        fake_sdk = _fake_sdk()

        # Hosted Gemini config: never hardcode model unless explicitly requested; Vertex optional
        cfg_default = build_antigravity_config(backend="gemini", sdk_module=fake_sdk)
        self.assertEqual(cfg_default.kind, "gemini")
        self.assertNotIn("model", cfg_default.kwargs)
        self.assertEqual(cfg_default.kwargs["policies"], [("deny", "*")])
        self.assertFalse(cfg_default.kwargs["capabilities"].kwargs["enable_subagents"])
        self.assertEqual(cfg_default.kwargs["budget_config"].kwargs["max_tool_calls"], 0)

        cfg_vertex = build_antigravity_config(
            backend="gemini",
            model="custom-eval-model",
            vertex=True,
            project="proj-1",
            location="us-central1",
            sdk_module=fake_sdk,
        )
        self.assertEqual(cfg_vertex.kwargs["model"], "custom-eval-model")
        self.assertTrue(cfg_vertex.kwargs["vertex"])
        self.assertEqual(cfg_vertex.kwargs["project"], "proj-1")

        # Local OpenAI config enforces loopback unless allow_remote=True and applies .lightweight()
        with self.assertRaisesRegex(ValueError, "unsafe_nl_bridge_remote_endpoint"):
            build_antigravity_config(
                backend="local_openai",
                base_url="http://remote-host.example:11434/v1",
                sdk_module=fake_sdk,
            )
        cfg_oai = build_antigravity_config(
            backend="local_openai",
            base_url="http://127.0.0.1:11434/v1",
            sdk_module=fake_sdk,
        )
        self.assertEqual(cfg_oai.kind, "local_openai")
        self.assertTrue(cfg_oai.is_lightweight)

        # LiteRT config requires model path and expands ~
        with self.assertRaisesRegex(ValueError, "missing_litert_model_path"):
            build_antigravity_config(backend="litert", sdk_module=fake_sdk)
        cfg_lrt = build_antigravity_config(
            backend="litert",
            litert_model_path="~/models/gemma4.litertlm",
            sdk_module=fake_sdk,
        )
        self.assertEqual(cfg_lrt.kwargs["model_path"], os.path.abspath(os.path.expanduser("~/models/gemma4.litertlm")))

        # Crew agent config applies deny_all + exact 5 crew tool allowlist + subagents disabled
        dummy_client = SimpleNamespace(poll=lambda _t=0.05: {}, latest={}, run_line=lambda _l: ({}, None), session="s", close=lambda: None)
        from tools.agy_crew_agent import CrewToolBridge

        bridge = CrewToolBridge(dummy_client, "engineering")
        crew_cfg = build_crew_agent_config(bridge, backend="gemini", sdk_module=fake_sdk)
        self.assertEqual(
            crew_cfg.kwargs["policies"],
            [("deny", "*")] + [("allow", n) for n in CREW_TOOL_NAMES],
        )
        self.assertFalse(crew_cfg.kwargs["capabilities"].kwargs["enable_subagents"])

        # Factory instantiates AntigravityTranslator only on provider="antigravity"
        tr = create_nl_translator(provider="antigravity", backend="gemini", timeout_s=4.0)
        self.assertIsInstance(tr, AntigravityTranslator)
        self.assertEqual(tr.advisor_name, "antigravity_sdk")

    def test_antigravity_translator_async_server_confirm_rejection_and_replay(self):
        # Context summary excludes occluded/lost tracks while surfacing subsystems & fleet info
        ctx = summarize_bridge_context({
            "ship_id": "vanguard",
            "hull_id": "corvette_escort",
            "subsystems": {"sensors": {"status": "OFFLINE", "health": 0.3}},
            "alerts": [{"id": 1, "severity": "WARNING", "code": "sensors_off", "text": "Sensors offline", "acked": False}],
            "tracks": {
                "hidden": {"kind": "hostile", "lost": True, "range_m": 1200.0},
                "raider": {"kind": "hostile", "hostile": True, "lost": False, "lock_quality": "LOCKED", "range_m": 2000.0},
            },
        })
        self.assertIn("raider", ctx["tracks"])
        self.assertNotIn("hidden", ctx["tracks"])
        self.assertEqual(ctx["subsystems"]["sensors"]["status"], "OFFLINE")
        self.assertEqual(len(ctx["unread_alerts"]), 1)

        mode = {"kind": "valid"}
        seen_payloads = []

        async def _mock_agent_runner(payload, config_spec):
            seen_payloads.append((json.loads(payload), config_spec))
            await asyncio.sleep(0.05) if "asyncio" in globals() else time.sleep(0.05)
            if mode["kind"] == "unsafe":
                return {"actions": [{"kind": "run_command", "params": {"cmd": "rm -rf /"}}]}
            return {
                "actions": [
                    {"kind": "engineering", "action": "field_patch", "params": {"target": "sensors"}, "summary": "Patch sensors"},
                    {"kind": "engineering", "action": "radiator_mode", "params": {"mode": "COOL_PURGE"}, "summary": "Purge cooling"},
                ]
            }

        # Standard sync mock runner avoids extra asyncio import inside test closure; verify coroutine via async helper cleanly
        import asyncio as _aio

        async def _async_runner(payload, config_spec):
            seen_payloads.append((json.loads(payload), config_spec))
            await _aio.sleep(0.04)
            if mode["kind"] == "unsafe":
                return {"actions": [{"kind": "run_command", "params": {"cmd": "rm -rf /"}}]}
            return {
                "actions": [
                    {"kind": "engineering", "action": "field_patch", "params": {"target": "sensors"}, "summary": "Patch sensors"},
                    {"kind": "engineering", "action": "radiator_mode", "params": {"mode": "COOL_PURGE"}, "summary": "Purge cooling"},
                ]
            }

        translator = AntigravityTranslator(backend="gemini", timeout_s=3.0, agent_runner=_async_runner)

        with tempfile.TemporaryDirectory() as tmp:
            trace_path = Path(tmp) / "agy_nl.jsonl"
            stats_path = Path(tmp) / "agy_nl_stats.json"
            sim = Simulation("sector_01", epoch="agynl1", solo_mode=True)
            with (
                trace_path.open("w", encoding="utf-8") as tf,
                stats_path.open("w", encoding="utf-8") as sf,
                FlightServer(sim, port=0, trace=tf, stats=sf, wire_version=VERSION_V3, async_nl_translator=translator) as fsrv,
            ):
                th = threading.Thread(target=fsrv.run, kwargs={"max_ticks": 120}, daemon=True)
                th.start()
                cli = ShipOSClient("127.0.0.1", fsrv.address[1])
                try:
                    cli.run_line("claim helm")
                    cli.run_line("claim engineering")
                    cli.run_line("breaker sensors trip")
                    time.sleep(0.04)
                    ack, pending_rep = cli.run_line("ask patch sensors and purge cooling")
                    self.assertEqual(ack["status"], "accepted")
                    self.assertIn("querying local advisor", pending_rep["text"])

                    # Wait for off-tick async proposal to surface as draft_id=1
                    deadline = time.monotonic() + 2.5
                    while time.monotonic() < deadline:
                        cli.poll(0.02)
                        dp = (cli.latest or {}).get("draft_plan")
                        if isinstance(dp, dict) and dp.get("draft_id") == 1:
                            break
                    dp = (cli.latest or {}).get("draft_plan")
                    self.assertIsInstance(dp, dict)
                    self.assertEqual(dp["advisor"], "antigravity_sdk")
                    self.assertEqual(sim.systems.radiator_mode, "BALANCED")
                    self.assertIsNone(sim.systems.active_patch)

                    # Confirm draft executes both commands atomically on-tick
                    c_ack, c_rep = cli.run_line("confirm")
                    self.assertEqual(c_ack["status"], "accepted")
                    self.assertIn("EXECUTED #1", c_rep["text"])
                    self.assertEqual(sim.systems.radiator_mode, "COOL_PURGE")
                    self.assertIsNotNone(sim.systems.active_patch)
                    self.assertEqual(sim.systems.active_patch["target"], "sensors")

                    # Unsafe translator output rejected cleanly without touching draft_seq
                    mode["kind"] = "unsafe"
                    cli.run_line("ask execute arbitrary shell")
                    deadline = time.monotonic() + 2.5
                    rej = None
                    while time.monotonic() < deadline:
                        cli.poll(0.02)
                        hits = [e for e in cli.events if "unsafe_nl_bridge_action:run_command" in e.get("text", "")]
                        if hits:
                            rej = hits[-1]
                            break
                    self.assertIsNotNone(rej)
                    self.assertEqual(sim.primary_ship.draft_seq, 1)
                finally:
                    cli.close()
                    th.join(timeout=5.0)

            self.assertEqual(len(seen_payloads), 2)
            self.assertEqual(seen_payloads[0][1]["policies"], ["deny_all"])
            stats = json.loads(stats_path.read_text(encoding="utf-8"))
            self.assertEqual(stats["backlog_ticks"], 0)
            self.assertGreater(stats["wire"]["wire_bytes_saved_pct"], 30.0)
            self.assertEqual(replay(trace_path), 120)

    def test_agy_crew_agent_engineering_ops_tcp_v3_security_yield_and_replay(self):
        # Helm is strictly forbidden for AI crewmate agent and cross-seat/multiline verbs blocked before TCP
        with self.assertRaisesRegex(ValueError, "crew_agent_helm_forbidden"):
            validate_crew_command("helm", "arm")
        with self.assertRaisesRegex(ValueError, "disallowed_crew_command:engineering:arm"):
            validate_crew_command("engineering", "arm")
        with self.assertRaisesRegex(ValueError, "disallowed_crew_command:ops:fire"):
            validate_crew_command("ops", "fire")
        with self.assertRaisesRegex(ValueError, "invalid_crew_command_format"):
            validate_crew_command("engineering", "status\npower 50")
        with self.assertRaisesRegex(ValueError, "crew_agent_helm_forbidden"):
            AgyCrewSession("127.0.0.1", 1, seat="helm", mode="mock")

        yield_now, reason, _ = detect_human_yield(
            "engineering",
            {"seat_owners": {"engineering": "ai"}, "chat_log": [{"id": 2, "session": "human", "text": "Please stand down engineering"}]},
            "ai",
            1,
        )
        self.assertTrue(yield_now)
        self.assertEqual(reason, "human_chat_yield")

        with tempfile.TemporaryDirectory() as tmp:
            trace_path = Path(tmp) / "agy_crew.jsonl"
            sim = Simulation("fleet_coop_01", epoch="agycrew1", solo_mode=False)
            with trace_path.open("w", encoding="utf-8") as tf, FlightServer(
                sim, port=0, trace=tf, wire_version=VERSION_V3,
            ) as fsrv:
                th = threading.Thread(target=fsrv.run, kwargs={"max_ticks": None}, daemon=True)
                th.start()
                port = fsrv.address[1]
                human = ShipOSClient("127.0.0.1", port)
                try:
                    # Human holds Helm; temporary Engineering crew trips sensors breaker & vacates Engineering cleanly inside trace
                    human.run_line("claim helm")
                    setup_eng = ShipOSClient("127.0.0.1", port)
                    try:
                        self.assertEqual(setup_eng.run_line("claim engineering")[0]["status"], "accepted")
                        self.assertEqual(setup_eng.run_line("breaker sensors trip")[0]["status"], "accepted")
                        self.assertEqual(setup_eng.run_line("release engineering")[0]["status"], "accepted")
                    finally:
                        setup_eng.close()
                    time.sleep(0.04)

                    # External Engineering & Ops AI crewmates connect over standard Wire v3 TCP
                    with (
                        AgyCrewSession("127.0.0.1", port, seat="engineering", mode="mock") as eng_ai,
                        AgyCrewSession("127.0.0.1", port, seat="ops", mode="mock") as ops_ai,
                    ):
                        eng_ai.claim_seat()
                        ops_ai.claim_seat()

                        res_e = eng_ai.step_once(force=True)
                        self.assertIn("patch sensors", res_e["commands"])
                        time.sleep(0.05)
                        vanguard = sim.ships["vanguard"]
                        self.assertIsNotNone(vanguard.systems.active_patch)
                        self.assertEqual(vanguard.systems.active_patch["target"], "sensors")

                        # Wait for 90-tick underway field patch (~1.5 s at 60 Hz) to bring sensors back NOMINAL
                        # before Ops acquires raider_corvette through Fog-of-War cleanly
                        deadline = time.monotonic() + 3.0
                        while time.monotonic() < deadline and vanguard.systems.active_patch is not None:
                            eng_ai.client.poll(0.01)
                            ops_ai.client.poll(0.01)
                            human.poll(0.01)
                            time.sleep(0.03)
                        self.assertTrue(vanguard.systems.sensors_online)

                        res_o = ops_ai.step_once(force=True)
                        self.assertIn("policy defend_point", res_o["commands"])
                        self.assertIn("wingman mule_tug escort vanguard", res_o["commands"])
                        time.sleep(0.05)
                        self.assertEqual(sim.snapshot_for("vanguard")["policy"], "DEFEND_POINT")
                        self.assertEqual(sim.ships["mule_tug"].fleet_order, "ESCORT")

                        # Human requests stand-down over crew chat -> Engineering AI yields and releases seat cleanly
                        say_ack, _ = human.run_line("say stand down engineering, I got engineering")
                        self.assertEqual(say_ack["status"], "accepted")
                        deadline = time.monotonic() + 1.5
                        yres = {"action": ""}
                        while time.monotonic() < deadline:
                            yres = eng_ai.step_once(force=True)
                            if yres.get("action") == "yielded":
                                break
                            time.sleep(0.03)
                        self.assertEqual(yres["action"], "yielded")
                        self.assertEqual(yres["reason"], "human_chat_yield")
                        self.assertTrue(eng_ai.bridge.yielded)
                        reclaim_cli = ShipOSClient("127.0.0.1", port)
                        try:
                            reclaim_ack, _ = reclaim_cli.run_line("claim engineering")
                            self.assertEqual(reclaim_ack["status"], "accepted")
                        finally:
                            reclaim_cli.close()
                finally:
                    human.close()
                    fsrv.stop()
                    th.join(timeout=3.0)

            ticks_replayed = replay(trace_path)
            self.assertGreater(ticks_replayed, 5)


if __name__ == "__main__":
    unittest.main()
