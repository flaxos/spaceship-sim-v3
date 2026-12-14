# Sprint 78 — OpenAPI/AsyncAPI v1.2 Contract Sync, Web Post-Sortie Debrief, Live Campaign Briefings & Lobby/HOTAS Polish

**Status:** Complete (Automated, 14/14 Godot, Live RTX 3060 + Chrome Proof & 3 Regression Smokes Passed; Human UAT & Physical HOTAS Open)  
**Branch:** `antigravity/sprint-78-debrief-openapi-lobby-briefings` (branched from `main` @ `ab3ab21`)  
**Scope Guard:** Single checkout `~/games/spaceship-sim-v3`. Preserve all 23 pre-existing Astra dirty entries completely untouched. Keep all Wire v=3 protocol keys, scenario IDs, ship/hull IDs, faction IDs, and save files 100% compatible. Keep `sector_sandbox_v2` idle Wire snapshot `<= 15,000 B`.

---

## Problem Statement

1. **OpenAPI 3.1 / AsyncAPI 3.0 Spec Drift (`docs/openapi_v1.json`, `docs/asyncapi_v1.json`, `flight_lab/api_gateway.py`):**
   - `docs/openapi_v1.json` and `docs/asyncapi_v1.json` remained at `v1.1.0` and did not yet document Sprint 73–75's live `FireControlLock`, `IncomingThreat`, `PdcTurretStatus`, `SalvageJob`, `SalvageReceipt`, `MissionDebrief` schemas, or Ops actions (`designate`, `launch_salvo`, `pdc_burst`, `pdc_priority`, `grapple`, `winch_mode`, `release_tether`).
   - `api_gateway.py` `"summary"` section omitted `"debrief"`, `"salvage_receipt"`, `"policy_shots"`, `"policy_intercepts"`, `"main_fuel_kg"`, `"drive_temp_k"` — preventing shared web chrome from displaying rich post-sortie debrief summaries across all 7 web stations.

2. **Missing Post-Sortie Mission Debrief Across Web Cockpit Stations (`web_cockpit/js/shell.js`, `web_cockpit/css/expanse.css`):**
   - When a sortie ended (`s.finished === true`), only `/ops` reacted; `/helm`, `/engineering`, `/command`, `/studio`, `/term`, and `/` showed no mission completion banner, outcome classification, duration, fuel/thermal state, PDC intercepts, or salvage payout.
   - `shell.js` topbar ship selector still displayed raw uppercase `s.ship_id.toUpperCase()` (`ROCINANTE (alpha)`) instead of `contactLabel(s.ship_id)`.

3. **Empty Campaign Briefings in `MainMenu` (`cockpit/menu/main_menu.gd`):**
   - Selecting any of the 14 *"Iron in the Dust"* missions (`campaign_m01..m14`) on the `CAMPAIGN` tab displayed only the title line with no briefing text, even though all 14 campaign manifests already contain polished `narrative.briefing` copy from Sprint 76.

4. **Squadron Lobby Raw Slugs & Stale HOTAS Keybind Reference (`cockpit/lobby_panel.gd`, `cockpit/menu/hotas_wizard.gd`):**
   - `LobbyPanel` displayed raw uppercase ship IDs (`SHIP ROCINANTE`, `MULE_TUG`) and truncated raw hull slugs (`CORVETTE_E`, `MORRIGAN_P`) instead of `ReadoutLabels` display names.
   - `HotasWizard` still carried the `"HOTAS WIZARD 2.0"` version badge and omitted Sprint 69–77 controls (`LOCK TGT`, `SALVO x1..x4`, `PDC BURST`, `[L]` Docking Latch, `[T]` Salvage Grapple, `[F9]` Save) from its searchable keybind reference.

---

## Sprint 78 Deliverables

### Pillar 1 — OpenAPI 3.1 / AsyncAPI 3.0 `v1.2.0` Sync & Gateway `summary` Debrief Projection (`docs/openapi_v1.json`, `docs/asyncapi_v1.json`, `flight_lab/api_gateway.py`)
- Bump `docs/openapi_v1.json` and `docs/asyncapi_v1.json` to **`1.2.0`**, adding explicit schemas for `FireControlLock`, `IncomingThreat`, `PdcTurretStatus`, `SalvageJob`, `SalvageReceipt`, and `MissionDebrief`, plus documenting Sprint 73–75 Ops actions and combat/salvage WebSocket events.
- Include `"debrief"`, `"salvage_job"`, `"salvage_receipt"`, `"policy_shots"`, `"policy_intercepts"`, `"main_fuel_kg"`, `"drive_temp_k"` in `api_gateway.py` `SECTION_KEYS["summary"]` (additive, zero Wire v=3 size impact).

### Pillar 2 — Shared Post-Sortie Mission Debrief Banner & Topbar Ship Labels (`web_cockpit/js/shell.js`, `web_cockpit/css/expanse.css`)
- Add a non-blocking, dismissible **Post-Sortie Mission Debrief Banner** (`#mission-debrief-banner`, `role="status"`, `aria-live="polite"`) in `mountShell()` shown automatically across all 7 Web Cockpit pages whenever `s.finished === true` (and reset automatically when a new epoch starts or `finished` returns to `false`):
  - Color-coded outcome pill (`VICTORY` / `DOCKED` / `RESCUED` emerald; `DEFEAT` / `FAILED` crimson; `ABORTED` / `WITHDRAWN` amber) using `outcomeLabel(s.outcome)`.
  - Concise summary metrics: mission duration (`MM:SS`), remaining fuel (`kg`), final drive temp (`K`), PDC intercepts (`policy_intercepts`), and salvage receipt payout (`+650 cr`) or credits balance when applicable.
  - Dismiss button (`DISMISS`) per Modern Web Guidance content-first noise reduction.
- Use `contactLabel(s.ship_id)` in the shared topbar ship selector (`UCS Meridian (alpha)` / `UCS Vanguard (alpha)`).

### Pillar 3 — Live Campaign Briefings in `MainMenu` (`cockpit/menu/main_menu.gd`)
- Add cached `_load_manifest_briefing(scenario_id)` reading live `flight_lab/scenarios/manifests/<scenario_id>.json` (`narrative.briefing`) so selecting any of the 14 *"Iron in the Dust"* campaign missions (and any authored scenario with `narrative.briefing`) displays its full polished hard-sci-fi mission brief directly on the launch card.

### Pillar 4 — Squadron Lobby & HOTAS Keybind Suite Polish (`cockpit/lobby_panel.gd`, `cockpit/menu/hotas_wizard.gd`)
- Use `ReadoutLabels.contact_name()` and `ReadoutLabels.text()` in `LobbyPanel` for ship buttons, ready bar, and hull labels (eliminating `CORVETTE_E` truncation) while keeping exact wire `ship_id` signal payloads intact.
- Update `HotasWizard` header (`DUAL-VKB HOTAS & BRIDGE KEYBIND SUITE`) and expand `KEYBIND_ROWS` with Sprint 69–77 combat/docking/salvage bindings (`LOCK TGT`, `SALVO`, `PDC BURST`, `[L]` Dock Latch, `[T]` Salvage Grapple, `[F9]` Save) while preserving `filter_bindings("railgun") == 1`.

---

## Exit Gate

- [x] Full Python suite (`python3 -m unittest discover -s tests`) passes 100% (`273/273` OK in `141.634 s`, incl. `tests/test_s78_debrief_openapi_lobby_briefings.py`).
- [x] All 14 headless Godot suites pass 100% (incl. `cockpit/tests/test_s78_campaign_lobby_hotas.gd`).
- [x] Live RTX 3060 + Chrome proof (`tools/debrief_lobby_campaign_proof.py`) passes and all 9 captured PNGs (`1280×760` & `1920×1080`, `100%` & `135%`) visually inspected with zero overflow/clipping and zero console errors.
- [x] Regression smokes (`make web-smoke`, `make tactical-browser-smoke`, `make scenario-smoke`) pass (`3/3`).
- [x] Exact 23 Astra dirty entries remain 100% untouched.
- [x] `TEST_EVIDENCE.md` and `ROADMAP.md` updated honestly (Human UAT & Physical Dual-VKB HOTAS remain explicitly open).
