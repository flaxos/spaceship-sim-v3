# Sprint 43 · Decoupled Ship API Gateway (`api_gateway.py`), Token/PIN Pairing & OpenAPI/AsyncAPI Contracts (`ADR-047`)

Status: **IMPLEMENTED LOCALLY (`f9c843b`) & VERIFIED ON `6e0f25e` (Human UAT & independent Astra review pending).**

## 1. Outcome & Scope
- **Decoupled Zero-Dependency Loopback Gateway (`flight_lab/api_gateway.py`, `flight_lab/ws_client.py`, `flight_lab/qr_svg.py`):**
  - Pure Python stdlib `asyncio` HTTP/1.1 + RFC-6455 WebSocket gateway connecting to `FlightServer` over loopback Wire `v=3` TCP links: `1` read-only telemetry fan-out link per ship (strict `FlightServer` Fog-of-War isolation) plus on-demand per-`(principal_id, ship_id)` control links for authentic single-owner seat arbitration and `flight_lab.replay` trace parity.
  - Binds `127.0.0.1:8765` by default (`--web-gateway` opt-in on `flight_lab.host`, `flight_lab.dedicated`, and `flight_lab.launch`; explicit `--web-bind` for LAN access per `AGENTS.md`). Enforces strict WebSocket `Origin` CSWSH rejection (`403`), first-message WebSocket auth (`auth` frame, never secrets in WS URL), HTTP security headers (`nosniff`, `CSP`, `X-Frame-Options`, `CORP`), and bounded `MAX_WS_QUEUE` slow-consumer shedding.
- **Capability-Scoped Auth & One-Time QR/PIN Pairing:**
  - Issues tokens bound explicitly to `{ships, scopes, rate_limit_hz}` (`observer`, `shipos:exec`, `seat:<helm|engineering|ops|command>`, `seat:cut`, `hardware`, `admin`), atomic single-use 6-digit pairing PINs with pure-Python scannable SVG QR codes (`POST /api/v1/pair/create`, `POST /api/v1/pair/claim`), and immediate token revocation (`POST /api/v1/tokens/revoke`) vacating seats on `FlightServer`.
- **Versioned REST + Multiplexed WebSocket API (`/api/v1/...`, `/ws/v1/stream`) & Schemas:**
  - Formal OpenAPI 3.1.0 ([docs/openapi_v1.json](docs/openapi_v1.json)) and AsyncAPI 3.0.0 ([docs/asyncapi_v1.json](docs/asyncapi_v1.json)) specifications served at `/api/v1/openapi.json` and `/api/v1/asyncapi.json`, synchronized `/api/v1/theme/tokens.json`, sectioned ship snapshots, typed station actions, ShipOS / `phrase_draft` / `phrase_confirm`, and sparse `diff_dict` WebSocket deltas (`1–30 Hz`).

## 2. Acceptance Matrix
| Gate | Observed Proof (`6e0f25e`) |
|---|---|
| Gateway auth, FoW, CSWSH & slow-WS tests | `tests/test_api_gateway.py` PASS (`3/3` OK): `0` cross-ship FoW leaks on `squadron_2v2_01`, `403` denial on `observer` writes & cross-seat scopes, `403` CSWSH `Origin` rejection, atomic single-use QR/PIN pairing, token revocation seat vacation, `CUT` parity, slow-WS resilience, and schema validation. |
| Sim tick isolation | `FlightServer` stayed `0.9667 ms` avg (`1.1867 ms` active-clock p99 `<= 2.0 ms`, `backlog_ticks: 0`) under 13 concurrent mixed clients in `make web-smoke`. |
