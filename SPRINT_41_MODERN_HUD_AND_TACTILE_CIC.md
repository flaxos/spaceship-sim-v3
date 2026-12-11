# Sprint 41 · Modernized Flight HUD v2, Switchbank CIC Consoles & Flex Dock Rails (`ADR-045`)

Status: **APPROVED V2.0 PLAN — NOT YET IMPLEMENTED (`ADR-045`; modernizes `instruments.gd` vector reticle/arcs, upgrades CIC panels with guarded flip switches, 120-sample sparklines, interactive SVG 6-deck cutaway & `140 ms` `Tween` drawers, and replaces hardcoded `Vector2` positions with responsive flex dock rails).**

## 1. Outcome & Scope
- **Flight HUD v2 (`cockpit/instruments.gd`):**
  - Smooth anti-aliased vector pitch/yaw ladder, roll arc, prograde/retrograde/target chevrons, curved radial throttle & thermal/heat arcs flanking the sightline, crisp target lock brackets + edge off-screen pointers, biometric high-G `CREW STRESS` pulse cue, and clean `FULL` / `TACTICAL` / `MINIMAL` declutter modes.
- **Tactile Switchbank CIC Controls & Animated Drawers (`cockpit/*_panel.gd`):**
  - Add 2-step guarded safety flip switches (for `ORDNANCE`, `CUT`, `VENT`), segmented bus allocation bars, 120-sample live rolling sparklines (drive temp, reactor MW, capacitor, G-load), clickable SVG/vector 6-deck damage cutaway (seal hatches / dispatch DC teams / `field_patch`), and `140 ms` cubic-out `Tween` drawer transitions.
- **Responsive Flex Dock-Rail Layout (`cockpit/helm.gd`):**
  - Compute non-overlapping HUD/CIC/Replay safe zones dynamically across `1280×760`, `1920×1080`, `2560×1440`, and `3840×2160` so drawers never collide.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| Zero-overlap responsive layout test | `test_cockpit.gd` verifies `0` bounding-box overlaps across `760p`, `1080p`, and `1440p` viewports and `<= 40%` center viewport occlusion in `FULL` flight. |
| All 7 smokes intact | `make flight-test` and all 7 native smoke suites pass cleanly without broken UI control paths. |
