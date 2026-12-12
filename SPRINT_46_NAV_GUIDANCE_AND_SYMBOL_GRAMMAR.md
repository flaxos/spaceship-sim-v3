# Sprint 46 · Authoritative Nav Guidance, Unified Symbol Grammar & Tail-First HUD (`ADR-050`)

Status: **Implemented & locally verified** (Phase 11 Sprint 1 of 6 from approved *Onboarding, Spatial Awareness, CIC & Bridge Architecture Review*; Human cold-start UAT, Physical Dual-VKB HOTAS & independent Astra review remain open).

## Scope & Acceptance Contract

1. **Authoritative Python Navigation Guidance (`flight_lab/nav_guidance.py`, wired into `ShipActor.snapshot_dict` over Wire `v=3`):**
   - Pure read-only projection (`compute_nav_guidance`) derived from live rigid-body state, live `systems.max_acceleration(dt)` (accounting for mass depletion, thermal derating, power bus caps, bank health, and G-LOC), RCS flip authority (`t_flip_s`), and strictly Fog-of-War scoped `tracks` (`cpa_threats`).
   - Emits `flying_aft`, `retro_locked` (`<= 3.0°`), `prograde_err_deg`, `retro_err_deg`, `d_brake_burn_m`, `d_flip_lead_m`, `d_stop_m`, `brake_margin_m`, `t_stop_s`, `t_stop_live_s`, `t_to_flip_s`, `recommended_brake_throttle`, `brake_state`, `stop_point_m`, and `cpa_threats` (`CRITICAL`/`CAUTION` only, zero FoW leaks).
   - Compact idle payload (`STATIONARY`/`DOCKED` with no CPA threats emits only 3 keys) keeping `sector_sandbox_v2` safely below its `15,000`-byte frame gate.

2. **Unified Double-Encoded Symbol Grammar (`cockpit/theme/tokens.json` v2.1 & `cockpit/theme/expanse_tokens.gd`):**
   - Fixes the `b0cef81` color conflict where the HUD drew Retrograde in Lavender (`#b3a1de`) while the Navball drew Retrograde in Coral Red (`#fd826b`).
   - Standardizes Prograde (`circle_fins`, `accent_teal`), Retrograde (`circle_cross_fins`, `danger` Coral Red `#fd826b`), Retrograde Alignment Lock (`lock_ring`, `accent_green` Emerald `#62f5a8`), Target (`diamond_brackets`, `accent_amber`), Normal (`pole_dot`, `accent_lavender`), and CPA Risk (`double_diamond`, `alert_red` `#ff3b30`) across `DEFAULT`, `HIGH_CONTRAST`, and `TRITANOPIA` palettes.
   - Synchronizes palette switching in `cockpit/helm.gd` across both `instruments.gd` and `navball.gd`.

3. **Tail-First Flip-and-Burn HUD & Navball Readability (`cockpit/instruments.gd`, `cockpit/navball.gd`):**
   - Renders Coral Red `⊗` Retrograde with Emerald Alignment Lock Ring (`RETRO LOCK 0.0°` centered cleanly above the lock ring) and matching `RET LOCK` / `TAIL-1ST` Navball rim badge.
   - Renders high-visibility `FLYING AFT · TAIL-FIRST BRAKING` / `FLIP WINDOW OPEN` / `OVERSHOOT` banner above the roll arc and a Vertical HUD Braking-Margin Ladder (`RNG`, `STOP`, `+MRG`, `BRN %` / `FLP s`) cleanly left of the radial throttle arc.
   - Replaces legacy client-side `BEACON APPROACH` stopping estimates with authoritative Python `nav_guidance` values and surfaces `CRITICAL` CPA threats cleanly.

## Verification

- `tests/test_s46_nav_guidance.py`: All 6 hulls braking accuracy `< 2%`, 180° flip/lock/braking/cut/overshoot states, thermal derate & fuel depletion, FoW-strict CPA classification, snapshot purity, Wire `v=3` roundtrip, and `tokens.json` v2.1 contract.
- `cockpit/tests/test_cockpit.gd`: `ExpanseTokens.SYMBOLS`, HUD/Navball palette parity (`DEFAULT`/`HIGH_CONTRAST`/`TRITANOPIA`), live tail-first braking + CPA draw pass, and SI distance formatter.
- Full regression suite: `make flight-test` (`159` OK), all 7 native Godot smoke suites (`flight`, `crew`, `scenario`, `expanse`, `bridge`, `sector`, `fleet`), 13-client `make web-smoke`, and live RTX 3060 `1920×1080` Vulkan Forward+ visual capture audit (`zero overlaps`).
