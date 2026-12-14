# Sprint 76 — Display Mode & Resolution Settings, Live-Manifest Drydock, Flagship Title Menu & Complete Original Lore Polish

**Status:** Verified & Ready for PR/Merge  
**Branch:** `antigravity/sprint-76-display-drydock-and-lore` (branched from `main` @ `ddd7e39`)  
**Scope Guard:** Single checkout `~/games/spaceship-sim-v3`. Preserve all 23 pre-existing Astra dirty entries completely untouched. Keep all Wire v=3 protocol keys, scenario IDs, ship/hull IDs, faction IDs, hail/choice IDs, and save files 100% compatible. Keep `sector_sandbox_v2` idle Wire snapshot `<= 15,000 B`.

---

## Problem Statement

After closing the Sprint 70–75 bridge readability, multi-client handoff, and tactical weapons/PDC/lock-on slices, two remaining player-reported gaps from the UAT feedback and `b852b3e` audits remained in clean files outside Astra's active runway:

1. **Resolution & Display Controls Missing in Settings (`cockpit/menu/settings_panel.gd`, `play.sh`):**
   - `project.godot` opens at `1280×760`, and `SettingsPanel` exposed rendering tier, palette, font scale (`0.9x..1.4x`), and audio buses, **but zero Display Mode (`WINDOWED` / `BORDERLESS` / `FULLSCREEN`) or Window Resolution (`1280x760`, `1600x900`, `1920x1080`, `2560x1440`) controls**.
   - Players launching `./play.sh` on 1080p/1440p/4K monitors were stuck in a small `1280×760` window unless they manually resized or passed Godot CLI flags.
   - `SettingsPanel` UI font scale capped at `1.4x` rather than the verified `1.45x` accessibility ceiling.

2. **Drydock Spec Drift & Missing Flagship Sortie in Title Menu (`cockpit/menu/drydock_hangar.gd`, `cockpit/menu/main_menu.gd`):**
   - `drydock_hangar.gd` hard-coded `HULL_SPECS` and `LOADOUT_SPECS` values that drifted from the authoritative Python hull manifests (`bastion_gunship` showed `360 kg` fuel vs `520 kg`; `heavy_tug` showed `340 kg` vs `450 kg`; `kestrel_recon` showed `140 kg` vs `170 kg`; `heavy_rail` showed `+95 kg` dry mass vs `+260 kg`; `torp_salvo_rack` showed `+110 kg` vs `+210 kg`).
   - `main_menu.gd` `SKIRMISH_LIST` exposed `shakedown_00`, `encounter_01`, and `salvage_job_01`, but did **not** yet expose Sprint 75's flagship `knife_fight_01` (*Valkyrie Pass · Missile Duel & PDC Knife-Fight*).
   - `campaign_m02` title disagreed between `main_menu.gd` (`"Blackout at Foundry Dock"`) and `flight_lab/campaigns/iron_in_the_dust.py` (`"Blackout at Tycho Dock"`).

3. **Remaining Off-Lore & Raw-ID Copy in Hull Manifests & 14-Mission Campaign (`flight_lab/hulls/manifests/*.json`, `flight_lab/scenarios/manifests/campaign_m01..m14.json`, `cockpit/readout_labels.gd`, `web_cockpit/js/labels.js`):**
   - Hull titles still contained third-party IP leaks (`"Tachi-Class Belt Escort"`, `"Morrigan Fast Patrol Interceptor"`) and prototype wording (`"Flight Lab Courier"`).
   - Several campaign mission briefings, hails, and black-box logs leaked third-party IP (`Rocinante`, `Morrigan-A`, `UNN COALITION MONITOR`, `Belter!`), contradicted the canonical faction name (`Ceres Union` instead of `Ceres Combine`), exposed raw `snake_case` entity IDs (`prospect_barge_01`, `syndicate_enforcer_01 drive_a`, `gunship_hulk_04`, `ceres_ring_station`, etc.), or used shouty `!` punctuation instead of grounded, disciplined hard-sci-fi radio voice.
   - `ReadoutLabels` / `web_cockpit/js/labels.js` lacked clean display names for campaign ships and stations (`rocinante` → `"UCS Meridian"`, `morrigan_a` → `"Vanguard Alpha"`, `iron_crown` → `"Iron Crown"`, etc.).

---

## Sprint 76 Deliverables

### Pillar 1 — Display Mode, Resolution & `1.45×` Scale Settings (`cockpit/menu/settings_panel.gd`, `play.sh`)
- Add `DISPLAY_MODES := ["WINDOWED", "BORDERLESS", "FULLSCREEN"]` and `RESOLUTIONS := ["1280x760", "1600x900", "1920x1080", "2560x1440"]`, plus upgrade `SCALES` to `[0.9, 1.0, 1.2, 1.45]`.
- Persist `display_mode` and `window_resolution` in `user://ui_settings.json` with safe `apply_display_settings(force := false)`:
  - No-op in headless mode (`DisplayServer.get_name() == "headless"`).
  - Respects explicit CLI overrides (`--resolution`, `--fullscreen`, `--windowed`, `--maximized`) on startup so automated GPU captures at `1280×760` and `1920×1080` stay exact.
  - On interactive `./play.sh` launch (`--menu`), automatically sizes cleanly to the saved resolution (default `1920×1080`, clamped and centered within `DisplayServer.screen_get_usable_rect()`).
  - Clicking Display Mode or Resolution inside Settings applies immediately live.
- Update `play.sh` to forward optional `RESOLUTION=<WxH>` env override cleanly.

### Pillar 2 — Manifest-Synced Drydock & Flagship Title Menu (`cockpit/menu/drydock_hangar.gd`, `cockpit/menu/main_menu.gd`)
- Sync `drydock_hangar.gd` directly against live `flight_lab/hulls/manifests/*.json` on load (tracking `manifest_sync_count` and falling back to 1:1 synced `HULL_SPECS`), align `LOADOUT_SPECS` dry mass/fuel deltas with `flight_lab/hulls/loadouts.py`, and use per-hull `main_ve` in `_StatBars` Δv math.
- Add `knife_fight_01` (*"Valkyrie Pass · Missile Duel & PDC Knife-Fight"*) to `MainMenu.SKIRMISH_LIST`, `SCENARIO_DEFAULT_HULL`, and `_briefing()`, plus display scenario-specific default fit note (`Guided Interceptor Missile Rack (scenario fit)`).
- Unify `campaign_m02` title to `"Act I · M2 · Blackout at Tycho Dock"`.

### Pillar 3 — Complete Original Lore & Hard-Sci-Fi Copy Pass
- Rename hull manifest display titles while preserving exact `hull_id` values:
  - `corvette_escort.json`: `"Meridian-Class Belt Escort"`
  - `morrigan_patrol.json`: `"Vanguard Fast Patrol Interceptor"`
  - `lab_courier.json`: `"Hesper-Class Training Courier"`
- Rewrite off-lore strings, faction contradictions, raw `snake_case` IDs, and exclamation-heavy prose across all 14 `flight_lab/scenarios/manifests/campaign_m01.json` .. `campaign_m14.json` manifests (preserving 100% of IDs, flags, objectives, and reputation deltas).
- Populate `cockpit/readout_labels.gd` and `web_cockpit/js/labels.js` with clean display names for all campaign/skirmish ships and stations (`rocinante` → `"UCS Meridian"`, `morrigan_a` → `"Vanguard Alpha"`, etc.).

### Pillar 4 — Automated Tests & Live RTX 3060 Visual Proof
- `tests/test_s76_display_drydock_and_lore.py`: Python unit & invariant suite covering lore cleanliness across manifests/menus/HTML, zero raw `snake_case` IDs in campaign briefings/hails, 1:1 Drydock ↔ Python hull/loadout manifest parity, `knife_fight_01` menu wiring, and `sector_sandbox_v2` idle Wire snapshot budget (`<= 15,000 B`).
- `cockpit/tests/test_s76_menu_settings_drydock.gd`: Headless Godot test suite covering `SettingsPanel` display modes/resolutions/`1.45×` scale/persistence/bounds fit at `1280×760` & `1920×1080`, `DrydockHangar` live 6-manifest sync & title verification, `MainMenu` `knife_fight_01` selection & launch config, and `ReadoutLabels` campaign display names.
- `tools/menu_settings_drydock_proof.py`: Live RTX 3060 `Vulkan Forward+` visual proof capturing matched `1280×760` and `1920×1080` renders of `MainMenu` (`knife_fight_01`), `SettingsPanel` (Display Mode + Resolution + `1.45×` + Audio Mixer), `DrydockHangar` (manifest-synced `Meridian-Class Belt Escort` + `Guided Interceptor Missile Rack`), and live `campaign_m14` in-bridge Comms (`F2`) — every PNG visually inspected.

---

## Exit Gate

- [x] Full Python suite (`python3 -m unittest discover -s tests`) passes 100% (`261/261` OK, including `test_s76_display_drydock_and_lore.py`).
- [x] All 12 headless Godot suites pass 100% (including `test_s76_menu_settings_drydock.gd`: `28/28` checks).
- [x] Live RTX 3060 `tools/menu_settings_drydock_proof.py` passes and every captured PNG (`7/7` across true `1280×760` and `1920×1080`) is visually inspected with zero clipping or text overlap.
- [x] Regression smokes (`make web-smoke`, `make tactical-browser-smoke`, `make scenario-smoke`) pass (`3/3`).
- [x] Exact 23 Astra dirty entries remain 100% untouched.
- [x] `TEST_EVIDENCE.md` and `ROADMAP.md` updated with exact commit, commands, and honest separation of automated/GPU/inspected vs open Human UAT.
- [ ] Clean commit pushed, PR opened & merged into `main`, local checkout returned to `main`.
