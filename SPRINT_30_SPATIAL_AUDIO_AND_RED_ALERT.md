# Sprint 30 · Vacuum-Authentic Spatial Audio & Battle-Stations Atmosphere (`ADR-034`)

Status: **APPROVED V1.0 PLAN — NOT YET IMPLEMENTED (`ADR-034`; adds hull-conducted vibration & vacuum decompression audio filtering, layered drive/PDC/railgun/G-stress SFX, dynamic tension stems, and Battle-Stations red-alert interior lighting).**

## 1. Outcome & Scope
Build the unmistakable sensory signature of hard-sci-fi vacuum flight and pressurized bridge life:

- **Vacuum-Accurate Audio Architecture (`cockpit/sound_engine.gd`, `cockpit/assets/audio/`):**
  1. Dedicated Godot `AudioServer` buses (`Master`, `HullVibration`, `CockpitAlerts`, `SuitAndRadio`, `MusicStems`) fed deterministically by snapshot state (`delivered_n`, `rcs_delivered_n`, `compartment.pressure_kpa`, `crew_stress`, weapon/dock/breach events).
  2. When the bridge vents to combat vacuum (`pressure_kpa < 20`), live low-pass filtering sweeps ambient deck sounds into tense quiet — leaving **hull-conducted drive bass rumble**, **40mm PDC rotary thrum through bulkhead steel**, **railgun capacitor charge + electromagnetic crack**, **muffled helmet breathing + G-strain heartbeat**, **mag-collar clanks**, and **ShipOS UI chimes / intercom static squelch**.
- **Battle-Stations Red-Alert Lighting (`cockpit/flight_view.gd`, `cockpit/helm.gd`):**
  - When `ENGAGE_AUTHORIZED`, incoming torpedo salvos, or active hull breach occurs, bridge interior lights cross-fade smoothly to low-glare tactical crimson/amber strobes so CIC gauges pop cleanly.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| Audio bus routing, vacuum LPF curve & headless safety | `test_cockpit.gd` exercises sound triggers across pressurized vs vacuum bridges and headless runs emit `0` audio errors. |
| Visual Battle-Stations capture | Desktop Vulkan capture verifies red-alert bridge lighting transition without obscuring `Navball`, `SpatialPlot3D`, or center sightlines. |
