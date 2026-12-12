# Sprint 45 · Custom MFD Wallboard Composer (`/studio`), Hardware Bridge & 12-Client Stress Gate (`ADR-049`)

Status: **IMPLEMENTED LOCALLY & VERIFIED ON `6e0f25e` (Human UAT, physical hardware & independent Astra review pending).**

## 1. Outcome & Scope
- **Custom MFD / Telemetry Wallboard Composer (`/studio` · `web_cockpit/studio.html`, `web_cockpit/js/pages/studio.js`):**
  - Drag-and-drop 12-column responsive composer hosting 8 reusable live widgets (*Attitude Navball*, *Propellant & Thermal Gauges + Sparklines*, *6-Deck Schematic*, *Live Track Radar*, *ShipOS Mini-Term*, *Master Annunciator Matrix*, *Event Ticker*, *Customizable Guarded Pushbutton Row*), 3 built-in presets (*Rocinante Combat Wall*, *Engineering Tablet*, *Streamer Telemetry Strip*), column span resizing (`4/6/8/12`), Edit/Lock (Run) mode, `localStorage` persistence, and native `<dialog>` portable JSON Export/Import.
- **Hardware / Pit-Builder Daemon (`tools/hw_panel_bridge.py`, `docs/hw_panel_profile_example.json`):**
  - Zero-dependency Python stdlib bridge translating stdin/serial/device switch events or `--simulate-script` arrays into authenticated `/ws/v1/stream` RPC commands (`BTN_CUT`, `BTN_RAD_RETRACT`/`DEPLOY`, `BTN_PING`, `BTN_JUICE`, `BTN_BUS_COMBAT`, `BTN_COND_RED`) under strict capability scope enforcement while emitting live LED annunciator JSON frames.
- **13-Client Multi-Ship Stress & Anti-Regression Gate (`tools/web_smoke.py`, `make web-smoke`):**
  - Sustained multi-ship `squadron_2v2_01` run mixing `2` headless Godot Helm clients (`rocinante`, `opfor_lead`), `8` WebSocket clients (including a slow non-reading consumer), `1` `HardwarePanelBridge`, and `2` REST pollers (`13 >= 12` concurrent clients) verifying `0` FoW leaks, `0` observer write leaks, `12/12` critical acks, `4/4` HW acks, `cut_verified: true`, `0` backlog ticks, and `100%` bit-exact `flight_lab.replay`.

## 2. Acceptance Matrix
| Gate | Observed Proof (`6e0f25e`) |
|---|---|
| 12+ client mixed Web + Godot + HW stress smoke | `make web-smoke` (`build/web-smoke-20261212-141449-708675/summary.json`) PASS (`clean_worktree: true`): `13` concurrent clients, `0` FoW leaks, `12/12` critical acks, `4/4` HW acks, `cut_verified: true`, `0.9667 ms` avg step (`1.1867 ms` active-clock p99 `<= 2.0 ms`, `4.5152 ms` wall p99 on Linux `powersave`, `0` backlog), Wire `v=3` `86.86%` saved, and `662/662` bit-exact `flight_lab.replay`. |
| Full v2.0 regression & RTX 3060 FPS gate | `test_cockpit.gd` PASS, `make flight-test` (`154` OK), all `7` native integration smokes PASS (`clean_worktree: true`), and RTX 3060 `1920×1080 HIGH` GPU bench reached **`181.1 FPS`** (`4.411 ms` GPU, `>= 120 FPS`). |
