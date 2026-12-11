# Sprint 45 · Custom MFD Wallboard Composer (`/studio`), Hardware Bridge & 12-Client Stress Gate (`ADR-049`)

Status: **APPROVED V2.0 PLAN — NOT YET IMPLEMENTED (`ADR-049`; adds drag-and-drop custom MFD/wallboard layout builder `/studio`, USB/HID/Serial/MIDI pit-builder bridge `tools/hw_panel_bridge.py`, and 12+ client multi-ship web+Godot stress & replay verification).**

## 1. Outcome & Scope
- **Custom MFD / Telemetry Wallboard Composer (`/studio`):**
  - Drag-and-drop grid builder hosting reusable ship widgets (*Navball*, *Propellant & Thermal Gauges*, *6-Deck Schematic*, *Live Track Radar*, *ShipOS Mini-Term*, *Annunciator Matrix*, *Event Ticker*, *Guarded Pushbutton Row*), customizable action bindings via `/api/v1`, and portable JSON layout export/import for sim-pit tablets, wall monitors, or streamer overlays.
- **Hardware / Pit-Builder Daemon (`tools/hw_panel_bridge.py`):**
  - Clean reference bridge connecting USB macro/StreamDecks, serial Arduino/ESP32 switch panels, or OSC/MIDI faders into `/api/v1` + `/ws/v1` (`MASTER CUT`, `RADIATOR`, `PING`, `BUS SPLIT`, `G-JUICE`) under identical `seq`/capability rules.
- **12+ Client Multi-Ship Stress & Anti-Regression Gate (`tools/web_smoke.py`):**
  - Sustained multi-ship battle soak (`squadron_2v2_01`) mixing headless Godot clients, REST pollers, multiple `/ws/v1/stream` subscribers, and `hw_panel_bridge` actions — proving `0` dropped `cut`/`ack`s, `0` FoW leaks, `p99 <= 2.0 ms`, and full `flight_lab.replay` determinism.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| 12-client mixed Web + Godot stress smoke | `tools/web_smoke.py` passes `>= 12` concurrent WebSocket/REST + Godot clients on `squadron_2v2_01` with `FlightServer p99 <= 2.0 ms` and `100%` `flight_lab.replay` match. |
| Full v2.0 regression & RTX 3060 FPS gate | `make flight-test`, `test_cockpit.gd`, all `7` native smokes, and `tools.soak_benchmark --gpu-bench` (`>= 120 FPS` `HIGH`) pass cleanly on the final `v2.0` commit. |
