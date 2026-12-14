# Sprint 70 — Readable bridge: CIC, holotable, holo HUDs & copy pass

**Status:** Automated implementation, headless integration, matched GPU Vulkan Forward+ (`HIGH`, RTX 3060) before/after captures, matched headless Chrome before/after captures, and full screen-by-screen copy inventory completed across PR #3 (`af94fbf` / `24749c1`) and PR #4. **Human normal-seat readability check in the busy scene remains OPEN / PENDING** (screenshots and automated layout checks do not substitute for a live human normal-seat pass). Sprint 71 onwards remains queued.

## 1. Matched before/after captures (`build/s70/before/` & `build/s70/after/`)

All native captures ran against live `FlightServer --wire-v3` (`seed 0`, `graphics_tier: high`) in Godot 4.4.1 `Vulkan Forward+` (RTX 3060, `DISPLAY=:0.0`) at exact `1280×760` and `1920×1080` viewports (`24` matched `before` PNGs and `24` matched `after` PNGs, SHA-256 indexed in `build/s70/{before,after}/inventory.json`):

- **Quiet & training views (`1.0×` and `1.45×`, `before` & `after`):**
  - `tutorial_{1280x760,1920x1080}_{1x,1.45x}.png` — First Flight (`tutorial_01`), active legacy tutorial key pill (`STEP 3/5 [G]`) + top-right status badge (`Helm is yours · Drive armed`) + compact ribbon + footer.
  - `shakedown_{1280x760,1920x1080}_{1x,1.45x}.png` — Ship Shakedown (`shakedown_00`, `M0.2`), active Sprint 69 lesson strip + `_shakedown_bar` + Spotlight card + status badge.
- **Busy Helm / CIC / Stations (`encounter_01` with `corsair_01` + `safe_nav`, active `GOTO_TARGET` assist, live `incoming_salvo` + `sensor_ping` unread alerts):**
  - `encounter_busy_helm_{1280x760,1920x1080}_{1x,1.45x}.png` (`before` & `after`)
  - `encounter_busy_cic_{1280x760,1920x1080}_1x.png` (`before` & `after` — Fullscreen 3D CIC Holotable + Anchored Contact & Alert Inspector Card)
  - `encounter_busy_eng_{1280x760,1920x1080}_1x.png` (`before` & `after` — Engineering `F6`)
  - `encounter_busy_ops_{1280x760,1920x1080}_1x.png` (`before` & `after` — Ops `F7`)
- **Tactical station (`tactical_escort_01`, `--station tactical`, `before` & `after`):**
  - `tactical_station_{1280x760,1920x1080}_1.0x.png`
- **Browser layout (`encounter_01` via `ShipApiGateway` in headless Google Chrome, `before` & `after`):**
  - `browser_{helm,ops}_{1280x760,1920x1080}_1.0x.png` (`0` horizontal overflow; `0` console errors in `after` after adding SVG favicons across all station HTML pages).

## 2. What was improved across Sprint 70

1. **Scaled HUD text, backing metrics & settings startup wiring (PR #3):**
   - Fixed `cockpit/helm.gd` startup ordering so `settings_panel` and `hotas_wizard` wire after `menu_layer.add_child(_main_menu)` and persist/apply `ui_settings.json` on launch and live changes.
   - Unified effective text measurement, backing sizing, baseline centering, and neighbour clearance across `cockpit/instruments.gd`, verified by `cockpit/tests/test_hud_scaling.gd`.
2. **CIC 3D Holotable & Anchored Inspector Card (PR #4):**
   - **Own ship silhouette & weight (`cockpit/tactical_holotable_3d.gd`):** Higher-opacity core (`0.44`), bold white-cyan dorsal spine & forward bow chevron, slightly larger scale (`0.64`/`0.58`), and a double cyan-white floor anchor ring so own ship separates immediately from contacts and grid rings.
   - **Non-colour track states & selection:** Selected contact renders 3D double-diamond + ring, 2D white/coral corner brackets (`┌ ┐ └ ┘`), and `▶ ` label prefix; `COARSE` tracks render dashed uncertainty rings + `[COARSE]`; `BEARING_ONLY` contacts render dashed bearing rays + `[BRG]` with `Unknown` range (fixing a prior fallback that displayed beacon range on bearing-only selection); `STALE` telemetry raises an explicit `⚠ TELEMETRY STALE` warning on both the 3D table and Inspector Card without faking certainty; `CRITICAL` CPA threats render crimson double-diamonds + `[! CPA]`.
   - **Anchored Inspector Card (`cockpit/cic_holotable_overlay.gd`):** Dark `0.95` backing bounded cleanly above the bottom dashboard inside a scroll container, scaled typography (`15–17 px` header, `12–15 px` rows at `1.0×`), explicit Track State badge, plain-English labels, and an anchored **Latest Alert** card (`⚠ LATEST ALERT · [;] ACK`) so alerts stay visible in CIC without covering the map or shifting orientation.
3. **HUD contrast, reduced glow, responsive type & overlay/drawer clearance (PR #4):**
   - Darkened `PANEL` backing (`0.94` alpha) in `cockpit/instruments.gd` and `glass_alpha` (`0.91`/`0.95`/`0.92`) in `cockpit/theme/expanse_tokens.gd` + `tokens.json`; toned down HDR bloom (`glow_hdr_threshold = 1.26`, `glow_intensity = 0.40`, `glow_bloom = 0.14`) in `cockpit/flight_view.gd`.
   - Stepped up critical HUD type at `1920×1080` (`+2 px` base on status badge, active banners, newest alert, and target CPA card) while fitting cleanly at `1280×760` and `1.45×`.
   - Moved `RAIL 0°` / `TORP` status into a dark-backed pill cleanly below the throttle/thermal arcs, gave radial arc and braking-ladder readouts dark backing pills, and moved `FLIP` cleanly below `MRG` so no center-sightline labels collide.
   - Framed the newest unread alert (`1.5 px` border) and active `ASSIST` banner (`1.4 px` border) to enforce the shared visual hierarchy (**current action/warning first → live state second → diagnostics on demand**).
4. **Full screen-by-screen copy inventory & display-only terminology alignment (PR #4):**
   - Documented every native and browser surface in [SPRINT_70_COPY_INVENTORY.md](SPRINT_70_COPY_INVENTORY.md) with `Old → New`, purpose, parity, and explicit `Changed` / `Checked — clear` / `Deferred` status.
   - Mirrored display-only contact/bridge/camera/subsystem names between `cockpit/readout_labels.gd` and `web_cockpit/js/labels.js` while preserving all wire IDs, protocol fields, commands, saves, thresholds, and bindings.

## 3. What was removed or demoted and why (§70 item 4)

| Element | Action | Reason |
|---|---|---|
| Dense 30° radial spokes, 5° bezel ticks, bright grid rings (`0.44` alpha), and long/bright wake trail (`0.55` alpha) on 3D CIC Holotable | **Demoted** to 45° quiet spokes (`0.09` alpha), 10° subtle ticks (`0.22`), quiet rings (`0.18`/`0.30`), and 14-sample restrained wake (`0.08–0.34`) | Grid and trail lines competed directly with own ship, contacts, velocity vectors, and CPA corridors in busy scenes. |
| Simultaneous `NOSE`, secondary contact, and `0m` altitude labels on docked & busy 3D Holotable | **Removed / Demoted** (docked labels only selected contact, CRITICAL CPA, and CIC pins; fullscreen suppresses redundant `NOSE` text when `VEL`/`STOP PT` are active, caps secondary contact tags to 4, and omits `0m` elevation noise `< 5 m`) | Eliminated center-cluster label pileups around own ship and `000°` contacts while preserving full details in the anchored Inspector Card. |
| Bright Ops IR sphere opacity (`0.13` alpha) | **Demoted** to `0.075` alpha | Prevented the Ops thermal envelope from washing out own ship and close contacts inside Ops `F7`. |
| Two separate nominal status rows (`DA DB RC RD SN PD CS OP` + `ATMO PRESSURIZED · JCE 3`) at compact `1280×760` | **Demoted** into one compact `SYS NOMINAL · ATMO OK · JCE 3` pill when every subsystem and deck is nominal (auto-expands immediately on any degraded/offline/fire/vacuum/stim fault and stays expanded at `1920×1080`) | Freed vertical space at `1280×760` without shrinking critical text or hiding any abnormal condition. |
| Background reticle, world markers, braking ladder, CPA/subsystems boxes, and top `ASSIST` banner behind Fullscreen CIC Holotable & standalone companion panels | **Removed while overlay is active** (`fullscreen_holo_open` / `companion_panel_rect`) | Eliminated distracting ghost HUD lines bleeding through translucent overlays; CIC Inspector now carries target + Latest Alert directly. |
| Background CPA/subsystems/center sightline behind right-hand station drawers (`F6`/`F7`/`F12`), plus verbose `ETA` inside narrow `1280×760` drawer-mode `ASSIST` pill | **Demoted / Clamped** (CPA/sightline suppressed where covered by drawer; alerts & `ASSIST` clamped strictly left of `right_drawer_rect`; compact `ASSIST` omits `ETA` below `300 px` width) | Stopped active prompts and unread alerts from getting sliced in half behind Engineering and Ops drawers at `1280×760`. |
| Full `186 px` Helm bottom dashboard under standalone `--station tactical` at compact `1280×760` | **Demoted** to the `74 px` compact `TACTICAL HUD` telemetry ribbon whenever the standalone companion panel needs the central corridor (`1920×1080` retains the full `200 px` dashboard) | Eliminated the Tactical card overlapping `MAIN DRIVE` / `BEACON APPROACH` / `MANUAL INPUT` at `1280×760` while keeping live drive/range/speed telemetry visible below the card. |
| Verbose 6-line CIC Symbol Key in Inspector Card | **Demoted** to 3 compact scannable rows inside a scroll-bounded Inspector container | Kept the full CIC overlay cleanly above the bottom dashboard at both `1280×760` and `1920×1080` across `1.0×` and `1.45×`. |
| Third-party IP & runtime/protocol jargon (`MCRN`, `Tycho`, `Tachi`, `Morrigan`, `Rocinante`, `Epstein`, `PYTHON AUTHORITATIVE`, `WIRE V3 FAN-OUT`, `GODOT`, `local LLM`, `FLIGHT PAUSED`, raw `T00144` ticks) | **Removed** from player-facing display copy (preserving all wire IDs/commands) | Established original in-universe bridge terminology and truthful state reporting across native and browser stations. |

## 4. Human normal-seat check (OPEN / PENDING)

To close the Sprint 70 human normal-seat readability gate, run from `~/games/spaceship-sim-v3` at both `1280×760` and `1920×1080`:

```sh
cd /home/flax/games/spaceship-sim-v3 && make cockpit ARGS="--scenario encounter_01"
```

Verify from a normal seated viewing distance:
1. On Helm (`1.0×` and `1.45×`) and inside Fullscreen CIC (`\`), can you immediately identify **own ship**, **selected contact**, and the **newest unread alert** without leaning in or opening a second panel?
2. Open Engineering (`F6`) and Ops (`F7`) at `1280×760`: are the active prompt, unread alerts, and drawer controls cleanly legible without overlap?
3. Test `--station tactical --scenario tactical_escort_01` at `1280×760` and `1920×1080` and confirm all controls and telemetry read cleanly.
