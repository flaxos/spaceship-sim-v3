# Sprint 3 · The crew improves it (Two Seats, Engineering & Last Berth)

Status: **PROPOSED PLAN (not authorized for implementation until Sprint 2 exits and ADR-006 is ratified).**

## 1. Entry prerequisites
- Sprint 2 signed off with coupled mass/power/thermal physics, deterministic flight assist, manual takeover, and ShipOS parity in [TEST_EVIDENCE.md](TEST_EVIDENCE.md).
- `ADR-006` approved: multi-seat network boundary (`--bind` + local join token) and second client form factor (`Engineering` Godot station scene first; browser evaluation deferred unless hardware playtest friction demands it).

## 2. Player-visible outcome
Two players on two devices (`Helm` and `Engineering`) crew one shared ship in the *Last Berth* pressure scenario (`last_berth_01`):
- The ship approaches a berth with one degraded drive/radiator bank and tight propellant/coolant margins.
- **Engineering** manages reactor power split, radiator coolant loop routing, drive-bank isolation, and temporary overdrive budgets — directly changing how much thrust and thermal headroom **Helm** actually gets.
- **Helm** flies manual or assisted approach, aligns to the docking collar, and triggers **hard docking latch** (or calls an **abort hold** to a safe standoff beacon if margins turn red).
- On hard latch, thrust and fuel consumption immediately drop to zero (`0 N`, `0 kg/s`). A concise debrief summarizes fuel left, peak temperature, outcome (`DOCKED | ABORTED_SAFE | FAULT`), and what each crewmate changed.
- A **solo player** can still finish *Last Berth* by switching seats or enabling a bounded Engineering computer policy.

**Out of scope for Sprint 3:** third tactical seat (`Sprint 5`), combat/weapons (`Sprint 5`), full 3D exterior/cockpit mesh art (`Horizon`), or cloud/public server hosting.

## 3. Architecture & build order

### Step 1 · Multi-seat ownership & shared-truth projection (`flight_lab/stations.py`, `flight_lab/pilot.py`)
Salvage exclusive claim/handoff semantics from V2 `server/stations/station_manager.py` and `tests/test_trustworthy_shared_ship.py`, rebuilding execution order cleanly:

1. **Seat table & scoped commands:**
   - Seats: `"helm"` and `"engineering"`. Each connected session may hold `0..N` seats (default `observer`, claiming `"helm"` or `"engineering"` if unoccupied; solo mode permits holding/toggling both via explicit `"switch_seat"` or separate claims).
   - Strict server enforcement: `"helm"` commands (`input`, `arm`, `cut`, `assist`, `dock_latch`, `undock`) are denied (`"wrong_seat"`) from `"engineering"`-only sessions; `"engineering"` commands (`reactor_cap`, `bus_split`, `radiator_mode`, `bank_toggle`, `breaker_reset`, `overdrive_toggle`) are denied from `"helm"`-only sessions.
   - Explicit seat transfer: `release`, `claim`, `handoff_offer(to_session)` / `handoff_accept` (invalidated cleanly on disconnect or epoch reset).
2. **Public vs private snapshot invariant (`#393`, `#417`):**
   - Every connected peer receives the **identical** public ship state (`position_m`, `velocity_mps`, `q`, `fuel`, `power`, `thermal`, `bank_states`, `dock_state`, `seat_owners`, `alerts`, `revision`) on the same tick.
   - Only `session`, `held_seats`, and per-session `acks` differ per peer. Reconnect always restores observer status with zero stale poll loops.

### Step 2 · Engineering systems & real cross-seat coupling (`flight_lab/engineering.py`)
Create decisions worth sharing — never duplicate clicks:

1. **Dual drive banks (`bank_a`, `bank_b`) & coolant loop:**
   - Each bank produces up to 50% of rated thrust (`500 N` each) and tracks its own health/fault flag (`NOMINAL | DEGRADED | TRIPPED | ISOLATED`) and temperature.
   - In `last_berth_01`, `bank_b` starts degraded (higher heat generation per Newton, tripped breaker risk above `75%` continuous load unless Engineering routes extra coolant or authorizes bounded overdrive).
2. **Power & thermal controls:**
   - Reactor ceiling slider (`0–100%`), bus allocation priorities (`DRIVE | RCS | COOLANT | AVIONICS`), radiator loop routing (`BALANCED | DRIVE_PRIORITY | COOL_PURGE`), and drive-bank isolate/bypass/breaker reset with real cooldowns.
   - Every Engineering change emits a correlated ship event (`"engineering_change"`) visible on Helm's alert/status strip (`"ENG: BANK B ISOLATED · MAX DRIVE 50%"`, `"ENG: COOL PURGE ACTIVE · AVIONICS LOW"`), so both seats know *what changed, why, and what to do next*.

### Step 3 · Docking collar & hard-latch invariant (`flight_lab/docking.py`)
Close V2 `#419/#426` and Sprint 0's Tycho latch requirement:

1. **Docking envelope & state machine (`FREE -> ALIGNED_CORRIDOR -> SOFT_CAPTURE -> HARD_LATCH`):**
   - Berth defines collar world pose + forward docking normal.
   - Entering corridor requires axial range (`<= 5.0 m`), lateral offset (`<= 0.75 m`), angular nose alignment (`<= 8°`), roll alignment (`<= 15°`), and closing/lateral speed within safe capture limits (`<= 0.35 m/s` closing, `<= 0.15 m/s` lateral).
   - Exceeding safe speed inside `< 2 m` emits a collar impact/bump warning or damage fault rather than silently latching!
2. **Zero-burn latch guarantee:**
   - On `HARD_LATCH` (explicit `dock_latch` command or brief corridor hold completion): server atomically sets `armed = False`, `requested = 0.0`, `delivered = 0.0`, `rcs_delivered_n = [0,0,0]`, zeroes ship velocity relative to berth, and freezes propellant debits.
   - Any motion packet while `HARD_LATCH` returns `"docked_latched"` until explicit `undock` + fresh neutral re-arm.

### Step 4 · Engineering station scene & two-device networking (`cockpit/engineering_panel.gd`, `flight_lab/server.py`)
1. **Reusable LCARS Engineering panel (`Control` scene):**
   - Launchable standalone (`make station ROLE=engineering HOST=<ip> TOKEN=<secret>`) or docked inside the cockpit sidebar for solo testing.
   - Shows power bus bars, reactor output, per-bank drive temp/status, coolant valve routing, active faults/breakers, Helm's requested vs delivered thrust, and keyboard shortcuts (full keyboard accessibility starts here, completed in S4).
2. **Authenticated local/LAN listener (`ADR-006`):**
   - Default remains `127.0.0.1:0` (private loopback).
   - Optional `--bind <ip>` requires `--join-token <secret>` (or generates an ephemeral random local token printed on host terminal); `hello`/first handshake validates token before permitting seat claims. Stalled-reader drop and `MAX_PEERS` protect the server from one bad wireless client stalling the other seat.

### Step 5 · Authored scenario `last_berth_01` & debrief (`flight_lab/scenarios/last_berth.py`)
- Starting state: `1,800 m` out on approach vector with initial closing speed, `bank_b` degraded, tight propellant + coolant margins, primary `berth_alpha` docking collar and secondary `abort_buoy` safe standoff zone.
- Timed thermal/coolant pinch mid-approach forces Helm + Engineering to coordinate (e.g., trim thrust vs radiator purge vs bank isolation, or call `ABORT_HOLD` at `abort_buoy` instead of overheating inside final braking).
- Debrief summary returned on `DOCKED`, `ABORTED_SAFE`, or mission fail (`OUT_OF_FUEL`, `HARD_IMPACT`, `OVERHEAT_LOCKOUT`).

## 4. Proposed entrypoints & exit gates

- **Planned entrypoints:**
  - `make flight-test`: includes `test_stations.py`, `test_docking.py`, `test_engineering.py`, `test_last_berth.py`.
  - `make crew-smoke`: launches one loopback server + two separate headless Godot processes (`helm` and `engineering`) running scripted contention, cross-seat denial, reconnect, handoff, Engineering cap change -> Helm `available` drop, and `HARD_LATCH` zero-burn verification.
  - `make cockpit SCENARIO=last_berth_01` + `make station ROLE=engineering PORT=<port>` (or `--bind <lan-ip> --join-token <secret>`).

| Gate | Required verification |
|---|---|
| Authority & shared truth | Cross-seat commands denied; second claim on occupied seat denied; reconnect never inherits old seat; Helm and Engineering snapshots match identically on every shared field across claim, handoff, disconnect, and restart. |
| Hard-latch zero-burn | Scripted and manual `HARD_LATCH` immediately sets `delivered=0`, `rcs=[0,0,0]`, and halts fuel debits across subsequent ticks; residual commands denied until `undock`. |
| Two-client scripted smoke | `make crew-smoke` passes with two independent processes, fresh session IDs, 30/120 FPS replay parity, and correlated Engineering->Helm thrust limit changes. |
| Solo completion UAT | One solo human completes `last_berth_01` using seat switching or bounded Engineering policy. |
| Two-human completion UAT | **Two humans on two separate physical devices** complete `last_berth_01` on the exact same recorded SHA; post-flight log records what each player changed and why it mattered (`GDD.md` exit gate). |
