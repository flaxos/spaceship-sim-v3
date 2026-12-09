# Sprint 16 · Opt-In Google Antigravity SDK Advisory Bridge & External TCP AI Crewmate Sidecar

Status: **IMPLEMENTED LOCALLY — PENDING CLEAN-COMMIT SMOKE VERIFICATION (`Horizon Stage 8`; opt-in lazy-imported Google Antigravity SDK backend for `nl_bridge` structured `draft_plan` proposals alongside a standalone `Engineering`/`Ops` TCP crewmate agent connected exclusively via `ShipOSClient`, keeping core Python/Godot dependencies at zero per [DECISIONS.md](DECISIONS.md) `ADR-020` & [HORIZON_ARCHITECTURE.md](HORIZON_ARCHITECTURE.md)).**

## 1. Outcome & Scope
Integrate the Google Antigravity (`google-antigravity`) Python SDK cleanly at the external advisory & crewmate boundary without introducing mandatory runtime dependencies, mutating simulation ticks, bypassing seat authority, or breaking Wire `v=1`/`v=2`/`v=3` and deterministic offline replay:

- **Opt-In Antigravity SDK `nl_bridge` Backend (`flight_lab/agy_bridge.py`, `flight_lab/nl_bridge.py`, `server.py`, `simulation.py`, `host.py`, `launch.py`):**
  1. Lazy-imports `google.antigravity`, `google.antigravity.types`, `google.antigravity.hooks.policy`, and `pydantic` only when invoked; missing SDK raises an actionable setup error pointing to `pip install google-antigravity`, Gemini API keys (`https://aistudio.google.com/app/api-keys`), or local Ollama/LM Studio endpoints (`--nl-backend local_openai`).
  2. Supports all three SDK config modes: hosted Gemini (`LocalAgentConfig`, leaving `model` unset unless requested), local OpenAI-compatible servers (`LocalOpenAIAgentConfig(...).lightweight()` with strict loopback guard unless `--allow-remote-nl`), and on-device LiteRT (`LiteRTAgentConfig` with `~` expansion; note 16.8 GB checkpoint size for Gemma 4 26B vs current disk budget).
  3. Runs strictly off-tick in `FlightServer._nl_executor`, locks tools with `policies=[policy.deny_all()]`, `enable_subagents=False`, and `BudgetConfig`, enforces structured output + `validate_translator_actions()`, records `nl_result` (`advisor: "antigravity_sdk"`) in traces, never executes without human `phrase_confirm`, and replays 100% deterministically offline via `flight_lab.replay`.
- **Standalone TCP AI Crewmate Sidecar (`tools/agy_crew_agent.py`, `flight_lab/shipos_cli.py`):**
  1. External Python process connecting over standard Wire `v=2`/`v=3` TCP via `ShipOSClient` (`--host`, `--port`, `--token`, `--ship`), restricted strictly to `--seat engineering` or `--seat ops` (`helm` explicitly forbidden).
  2. Wraps `ShipOSClient` in five custom tools (`get_bridge_telemetry`, `run_crew_command`, `send_bridge_chat`, `ack_bridge_alerts`, `yield_seat_to_human`) with `policies=[policy.deny_all(), policy.allow(...)]`, blocking all built-in shell/filesystem/web tools.
  3. Validates every outgoing command against seat-scoped `SEAT_ALLOWED_VERBS` before TCP transmission, observes only fogged ship snapshots (`summarize_bridge_context`), and immediately releases its seat when another session claims the seat or posts a human stand-down chat message.
  4. Ships a deterministic `--mode mock` runner alongside live SDK mode for full offline TCP + Wire `v=3` + replay testing.
- **Cockpit Advisor Transparency (`cockpit/shipos_panel.gd`, `cockpit/tests/test_cockpit.gd`):**
  1. Surfaces non-default `draft.advisor` tags (such as `[ANTIGRAVITY_SDK]`) directly in `ShipOSPanel`'s confirmation banner before crew approval.

## 2. Optional Setup (When Running Live SDK Modes)
Core gameplay, unit tests, and `--mode mock` require no third-party installs. To run live LLM translation or SDK crewmate mode:
1. Install optional package: `pip install google-antigravity`
2. Choose a backend:
   - **Hosted Gemini (`gemini`, default):** Set `GEMINI_API_KEY` from Google AI Studio (`https://aistudio.google.com/app/api-keys`).
   - **Local OpenAI-compatible server (`local_openai`):** Start Ollama (`http://127.0.0.1:11434/v1`) or LM Studio and pass `--nl-backend local_openai`.
   - **LiteRT (`litert`):** Verify disk headroom first (16.8 GB required for Gemma 4 26B `.litertlm`) and pass `--nl-backend litert --nl-litert-model /abs/path/model.litertlm`.

## 3. Acceptance Matrix

| Gate | Required Proof (`make flight-test` + `test_cockpit.gd` + full smoke suite) |
|---|---|
| Zero-dependency & SDK config guard | `tests/test_agy_sdk_bridge.py` proves missing-SDK error gives setup URL/install command, all imports work cleanly with `google-antigravity` absent, and fake-SDK `build_antigravity_config` / `build_crew_agent_config` enforce `deny_all()`, explicit allowlists, `BudgetConfig`, loopback guard, and default-unset Gemini `model`. |
| Off-tick SDK `nl_bridge` & replay | `tests/test_agy_sdk_bridge.py` proves `AntigravityTranslator` + `FlightServer` (`--wire-v3`) emits `advisor == "antigravity_sdk"` drafts without premature state mutation, confirms cleanly via `confirm`, rejects unsafe proposals, maintains `backlog_ticks == 0`, and replays identically offline via `flight_lab.replay`. |
| TCP AI crewmate sidecar & yield | `tests/test_agy_sdk_bridge.py` proves `--seat helm` and disallowed cross-seat/shell commands fail locally before TCP send, `Engineering` and `Ops` mock crewmates operate over real Wire `v=3` TCP (`patch`, `policy`, `wingman`, chat, alert ack), auto-yield cleanly on human chat stand-down, and replay identically tick-for-tick. |
| Cockpit badge & regression | `cockpit/tests/test_cockpit.gd` verifies `[ANTIGRAVITY_SDK]` banner rendering in `ShipOSPanel`; all S1–S16 unit tests (`make flight-test`) and all 7 native smoke suites pass cleanly on committed `main`. |
