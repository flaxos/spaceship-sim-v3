# Sprint 43 · Decoupled Ship API Gateway (`api_gateway.py`), Token/PIN Pairing & OpenAPI/AsyncAPI Contracts (`ADR-047`)

Status: **APPROVED V2.0 PLAN — NOT YET IMPLEMENTED (`ADR-047`; adds a zero-external-dependency Python stdlib `asyncio` HTTP/REST + RFC-6455 WebSocket gateway connecting to `FlightServer` over loopback Wire `v=3` with capability-scoped token/PIN pairing and strict per-ship Fog-of-War isolation).**

## 1. Outcome & Scope
- **Decoupled Loopback Gateway (`flight_lab/api_gateway.py`):**
  - Connects as a standard Wire `v=3` TCP subscriber pool against `FlightServer` (never running HTTP/WS parsing inside the 60 Hz sim loop). Binds `127.0.0.1:8765` by default with explicit opt-in `--web-bind` for LAN access per `AGENTS.md`. Sheds slow WebSocket consumers independently so `FlightServer` maintains `<= 2.0 ms` p99.
- **Capability-Scoped Auth & LAN QR/PIN Pairing:**
  - Issue tokens bound explicitly to `{ships, scopes, rate_limit_hz}` (`observer`, `shipos:exec`, `seat:<helm|engineering|ops|command>`, `seat:cut`, `hardware`, `admin`), enforcing single-owner seat claim/yield arbitration identically to Godot desktop clients.
- **Versioned REST + Multiplexed WebSocket API (`/api/v1/...`, `/ws/v1/stream`) & Schemas:**
  - Endpoints for health/schemas (`docs/openapi_v1.json`, `docs/asyncapi_v1.json`), authorized ship list, sectioned snapshots (`propulsion`, `power`, `thermal`, `compartments`, `tracks`, `subsystems`, `alerts`, `shipos`), `claim`/`release`, typed station `actions`, `shipos` / `phrase_confirm`, and multiplexed WS topics (`5/15/30 Hz` sparse deltas + `cmd_id`/`seq`/`ack` RPC).

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| Gateway auth, FoW & stress unit tests | Automated `tests/test_api_gateway.py` proves `0` cross-ship FoW leaks, `403` denial on `observer` write attempts, `CUT` safety parity, slow-WS drop resilience, and valid `openapi_v1.json` / `asyncapi_v1.json`. |
| Sim tick isolation | `FlightServer` stays `<= 2.0 ms` p99 with active REST/WS traffic across `squadron_2v2_01`. |
