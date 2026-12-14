# Sprint 77 — Captain's Pad, Custom MFD Studio, ShipOS Terminal & 3D Replay Combat Parity

**Status:** Verified & Ready for PR/Merge  
**Branch:** `antigravity/sprint-77-command-studio-replay-parity` (branched from `main` @ `64170d3`)  
**Scope Guard:** Single checkout `~/games/spaceship-sim-v3`. Preserve all 23 pre-existing Astra dirty entries completely untouched. Keep all Wire v=3 protocol keys, scenario IDs, ship/hull IDs, faction IDs, and save files 100% compatible. Keep `sector_sandbox_v2` idle Wire snapshot `<= 15,000 B`.

---

## Problem Statement

Following Sprints 74–76 (multi-client handoff, tactical fire-control lock/ripple salvo/saturation PDCs, and display/lore polish), five secondary player consoles still lagged behind the upgraded combat telemetry and display-label conventions:

1. **Captain's Pad (`cockpit/command_panel.gd` & `web_cockpit/js/pages/command.js`):**
   - Web `/command` showed generic `CMD: OCCUPIED` instead of Sprint 74's `CMD: YOUR STATION` / `CMD: HELD BY OTHER` / `CMD: OPEN`, displayed raw uppercase slugs (`ROCINANTE`, `MORRIGAN_A`, `TYCHO_UNION`, `DRIVE_BAY`), and subscribed only to `["summary", "command", "alerts", "tactical"]` — leaving the Captain blind to live Fire-Control Lock state, incoming torpedo/missile TTI threats, PDC magazine/capacitor state, and drive thermal state.
   - Native `CommandPanel` similarly displayed raw `ALLY:ROCINA` / `DC DRIVE_BAY` and omitted a compact live combat-telemetry strip (fire-control lock + incoming threat TTI) needed to make Battle Stations and DC Priority decisions.

2. **Custom MFD Studio & Station Hub (`web_cockpit/js/pages/studio.js`, `web_cockpit/js/pages/hub.js`):**
   - `/studio` had 11 widgets and 4 presets, but **no Fire-Control & Incoming Threats widget**, no combat guarded-switch bindings (`LOCK TGT`, `RIPPLE ×2`, `PDC BURST`, `PDC AUTO`), and its Event Ticker still printed raw `T${tick}` instead of `MM:SS` (`formatMissionClock`).
   - `/` Hub displayed raw uppercase ship IDs (`ROCINANTE`) instead of `contactLabel(s.ship_id)` (`UCS Meridian`, `UCS Vanguard`), lacked a live Threat/Lock summary metric, and showed stale `11 widgets` copy.

3. **ShipOS Terminal & One-Command Launcher (`web_cockpit/js/pages/term.js`, `cockpit/shipos_panel.gd`, `flight_lab/launch.py`):**
   - Web `/term` Tab-completion (`SHIPOS_VERBS`) lacked Sprint 75–76 verbs (`lock`, `designate`, `unlock`, `salvo`, `pdcburst`, `flak`, `pdcprio`, `rocket`, `missile`, `ordnance`, `handoff`) and had no combat quick-action chips.
   - Native `ShipOSPanel` lacked quick `LOCK` / `PDC BURST` backup shortcuts for HUD-out combat emergencies.
   - `flight_lab/launch.py` had one-command `--crew-shakedown`, `--salvage-job`, and `--knife-fight` modes, but no `--campaign` (`--campaign-mission 1..14`) or `--sandbox` one-command bridge launch with Web Cockpit URLs.

4. **3D Flight Replay Studio (`cockpit/replay_theatre.gd`):**
   - `_extract_bookmarks()` did not index Sprint 75 combat events (`lock_acquired`, `lock_broken`, `salvo_ripple_queued`, `pdc_burst_ordered`, `pd_intercept`, `hull_impact`) across both `reasons` and `events`.
   - Status bar still printed raw `SHIP: ROCINANTE`, `T120/300 · FOW`, and `REPLAY STUDIO 2.0` instead of `ReadoutLabels.contact_name()`, `MM:SS`, `SENSOR` / `OMNISCIENT`, and `FLIGHT REPLAY STUDIO`.

---

## Sprint 77 Deliverables

### Pillar 1 — Captain's Pad Combat Telemetry & Readability (`cockpit/command_panel.gd`, `web_cockpit/js/pages/command.js`, `web_cockpit/js/labels.js`)
- Add `factionLabel()` helper in `web_cockpit/js/labels.js` (`Tycho Union`, `Ceres Combine`, `Pallas Syndicate`, `Coalition Navy`).
- Upgrade Web `/command`:
  - Subscribe to `["summary", "command", "alerts", "tactical", "weapons", "thermal", "compartments"]`.
  - Seat badge distinguishes `CMD: YOUR STATION`, `CMD: HELD BY OTHER`, and `CMD: OPEN`.
  - Add live **Bridge Combat Status Strip** (`LOCK`, `INCOMING THREATS` with shortest TTI and `role="status"` / `aria-live="polite"`, `PDC / CAP`, `THERMAL / ATMO`).
  - Use `contactLabel()`, `deckLabel()`, and `factionLabel()` across C2 ally dropdown, C2 orders log, and reputation bar.
- Upgrade Native `CommandPanel`:
  - Add compact `_combat_lbl` live strip showing Fire-Control Lock state + Incoming Threat count & shortest TTI + PDC readiness inside the existing `720×424` glass drawer.
  - Format `_c2_ally_btn` and `_alert_lbl` DC priority using `ReadoutLabels` while preserving all existing signal payloads (`target_ship`, `deck`, etc.) and `test_cockpit.gd` assertions.

### Pillar 2 — Custom MFD Studio Fire-Control Widget & Hub Parity (`web_cockpit/js/pages/studio.js`, `web_cockpit/js/pages/hub.js`, `web_cockpit/js/tooltips.js`)
- Add 12th widget **`fire_control`** (`FIRE CONTROL & INCOMING THREATS`) to `/studio` with accessible `<progress class="fc-progress">` (`aria-label`, `max="100"`), target display name, incoming threat priority chips (`data-threat-priority`), `LOCK TGT`, `PDC BURST`, and guarded `RIPPLE ×2` (`expanse-guarded-switch`).
- Add Sprint 75 `ACTION_BINDINGS` (`designate`, `salvo_2`, `pdc_burst`, `pdc_both`) and new **`valkyrie_combat_wall`** (`Valkyrie Knife-Fight Wall`) preset; switch `ticker` widget from `T${tick}` to `formatMissionClock()`.
- Update Station Hub (`/`) to use `contactLabel()` across hero metric and vessel roster, show live `COMBAT / LOCK` status card, and reflect 12 Studio widgets + Sprint 75 Ops capabilities.

### Pillar 3 — ShipOS Terminal Combat Verbs & Launcher Campaign/Sandbox Modes (`web_cockpit/js/pages/term.js`, `cockpit/shipos_panel.gd`, `flight_lab/launch.py`)
- Add Sprint 75 verbs (`lock`, `designate`, `unlock`, `salvo`, `pdcburst`, `flak`, `pdcprio`, `rocket`, `missile`, `ordnance`, `handoff`) and compact combat quick-chips (`lock`, `salvo 2`, `pdcburst`) to Web `/term`.
- Add `LOCK` and `PDC BURST` backup quick-buttons to Native `ShipOSPanel` (keeping width compact and all existing buttons intact).
- Add `--campaign` (default `campaign_m01`, optional `--campaign-mission 1..14`) and `--sandbox` (`sector_sandbox_v2` with auto checkpoint path) one-command bridge launch modes to `flight_lab/launch.py` printing clickable `/command`, `/ops`, `/engineering`, `/studio`, and `/term` URLs.

### Pillar 4 — 3D Flight Replay Studio Combat Bookmarks & Clean Labels (`cockpit/replay_theatre.gd`)
- Index Sprint 75 combat events (`lock_acquired` → `LOCK`, `lock_broken` → `JAM`, `salvo_ripple_queued` → `SALVO`, `pdc_burst_ordered` → `PDC`, `pd_intercept` → `INTCPT`, `hull_impact` → `IMPACT`) across both `reasons` and `events`.
- Use `ReadoutLabels.contact_name(subject_ship_id)` on `_ship_btn`, `MM:SS` + `SENSOR`/`OMNISCIENT` in `_status_lbl`, and `FLIGHT REPLAY STUDIO` in `mapping`.

---

## Exit Gate

- [x] Full Python suite (`python3 -m unittest discover -s tests`) passes 100% (`267/267` OK, including `tests/test_s77_command_studio_replay_parity.py`).
- [x] All 13 headless Godot suites pass 100% (including `cockpit/tests/test_s77_command_replay_shipos.gd`: `20/20` checks).
- [x] Live multi-process RTX 3060 + Chrome proof (`tools/command_studio_replay_proof.py`) passes (`9/9` captures across `/studio`, `/command`, `/`, `/term`, Native `F12` `CommandPanel`, and Native `F1` `ShipOSPanel`) with zero horizontal overflow, zero console errors, and visual inspection of every PNG.
- [x] Regression smokes (`make web-smoke`, `make tactical-browser-smoke`, `make scenario-smoke`) pass (`3/3`).
- [x] Exact 23 Astra dirty entries remain 100% untouched.
- [x] `TEST_EVIDENCE.md` and `ROADMAP.md` updated honestly; commit pushed, PR opened & merged into `main`, local checkout returned to `main`.
