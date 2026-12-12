# Sprint 41 · Modernized Flight HUD v2, Switchbank CIC Consoles & Flex Dock Rails (`ADR-045`)

Status: **IMPLEMENTED LOCALLY (`24c08d2`, layout polish `2bec346`) & VERIFIED ON `2bec346` (Human UAT & independent Astra review pending).**

## 1. Outcome & Scope
- **Flight HUD v2 (`cockpit/instruments.gd`):**
  - Upgraded the central HUD with an anti-aliased vector pitch/yaw ladder, roll bank arc, prograde/retrograde/target chevrons, flanking curved radial throttle (`THR`) & thermal (`K`) arcs, crisp L-shaped target lock brackets + off-screen edge chevrons, stacked biometric high-G `BIO / STRESS` pulse cue, and `FULL` / `TACTICAL` (compact ribbon) / `MINIMAL` declutter modes.
- **Tactile Switchbank CIC Controls & Animated Drawers (`cockpit/theme/tactile_widgets.gd`, `cockpit/engineering_panel.gd`, `cockpit/ops_panel.gd`, `cockpit/helm.gd`):**
  - Added 2-step `GuardedSwitch` safety cover flips (`CUT` on CIC Dock, `VENT ALL` on `EngineeringPanel`, `TORP` launch on `OpsPanel`), `120`-sample rolling `SparklineStrip` (`TEMP`, `REAC`, `PDC`, `G-LD`), clickable 6-deck cross-section `DeckCutaway` (live `kPa`/`VAC`/`FIRE!`/`BREACH`/`[DC]` click-to-dispatch), and `140 ms` cubic-out `Tween` slide/fade drawer transitions.
- **Responsive Flex Dock-Rail Layout (`cockpit/theme/layout_rails.gd`, `cockpit/helm.gd`):**
  - Implemented pure `LayoutRails.compute_layout(...)` with `has_any_overlap(...)` and `center_occlusion_ratio(...)` across `1280×760`, `1920×1080`, `2560×1440`, and `3840×2160` viewports, with clean `16 px` dashboard-to-footer clearance and zero drawer collisions.

## 2. Acceptance Matrix
| Gate | Observed Proof (`2bec346`) |
|---|---|
| Zero-overlap responsive layout & tactile widget test | `test_cockpit.gd` PASS verifying `0` bounding-box overlaps and `<= 40%` center viewport occlusion across `760p`, `1080p`, `1440p`, and `4K`, plus `GuardedSwitch`, `SparklineStrip` (`120`-sample cap), and `DeckCutaway` click signals. Visually confirmed in `s41_hud_v2_tactile_cic_1080p.png` and `s41_cic_decks_cutaway_760p.png`. |
| All 7 smokes & RTX 3060 frame budget | `make flight-test` (`145` OK), all 7 native smoke suites PASS (`clean_worktree: true`), and `1920×1080 Vulkan Forward+ HIGH` GPU bench reached **`177.1 FPS`** (`>= 120 FPS`). |
