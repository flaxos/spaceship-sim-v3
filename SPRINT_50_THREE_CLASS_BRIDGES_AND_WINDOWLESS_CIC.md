# Sprint 50 — Three-Class Cockpit & Bridge Architecture, Battle-Short Shutters & Windowless Armored Internal CIC (`ADR-054`)

**Phase:** 11 (Mission 0 Onboarding, Contextual HUD, 3D CIC & Ship-Class Bridges)  
**Contract:** `ADR-054` in [DECISIONS.md](DECISIONS.md) · Design Direction: `MISSION_0_UX_CIC_BRIDGE_MASTER_DESIGN.md` (§5, §8, `UAT-BRG-05`, `UAT-PERF-08`)  
**Status:** Implemented and verified locally (Python `172/172`, `test_cockpit.gd`, all 7 native Godot smoke suites, 13-client `web-smoke`, RTX 3060 `HIGH` & `ULTRA` GPU benchmarks, and 4-frame live Vulkan 3-class visual audit); Human UAT (`UAT-BRG-05`), Physical Dual-VKB HOTAS, and independent Astra review remain `NOT RUN / PENDING`.

---

## 1. Goal & Scope

Replace the one-size-fits-all cockpit assumption with three hard-sci-fi bridge architectures differentiated by ship class—Small Direct Canopy (`SMALL_CANOPY`), Medium Multi-Position Flight Deck (`MEDIUM_DECK`), and Large **100% Windowless Armored Internal CIC** (`LARGE_CIC`)—backed by authoritative Python optical-array health (`optics_cam`), Battle-Short armor shutters, panoramic synthetic camera wall modes (`FWD_OPTICAL`, `AFT_RETRO`, `DOCK_CAM`, `SYNTHETIC_WIRE`), and credible damage fallback that keeps large warships 100% flyable and dockable even with zero windows and offline exterior cameras.

## 2. Architecture & Deliverables

### 2.1 Authoritative Python Bridge Class, `optics_cam` Subsystem, Shutters & Wall State (`flight_lab/`)
- **Canonical Hull-to-Bridge Mapping (`flight_lab/systems.py`, `flight_lab/wire.py`):**
  - `SMALL_CANOPY`: `kestrel_recon`
  - `MEDIUM_DECK`: `corvette_escort`, `morrigan_patrol`, `lab_courier`, `lab_ship`
  - `LARGE_CIC`: `bastion_gunship`, `heavy_tug`
  - Added `"bridge_class"` to `V3_STATIC_SHIP_KEYS` so Wire `v=3` sends it once in `static_meta` at zero per-tick overhead, while trimming redundant compartment `"neighbors"` and rounding `range_m`/`uncertainty_m` so `sector_sandbox_v2` stays cleanly below the `15,000 B` wire ceiling (`14,093 B` at tick 0; `14,938 B` at tick 30 with active hail + alerts).
- **Physical `optics_cam` Subsystem (`flight_lab/subsystems.py`, `flight_lab/compartments.py`, `flight_lab/fleet.py`, `flight_lab/sector.py`):**
  - Added `optics_cam` (mapped to the `bridge` compartment) to `SUBSYSTEM_KEYS` while preserving deterministic `VITAL_PRIORITY` and `exposure` combat hit order unchanged.
  - Supports targeted hits (`targetsub optics_cam`), secondary optical wear on severe `sensors` hits, Engineering `breaker optics <trip|reset>`, underway `field_patch` (`patch optics_cam`), and full docked `service repair`.
  - Losing `optics_cam` (`OFFLINE` / `DESTROYED`) never triggers `mission_kill()`; instead Python authoritatively resolves `cam_wall_mode -> "SYNTHETIC_WIRE"`.
- **Class-Scoped Controls via Wire `v=2/3` & ShipOS (`flight_lab/shipos.py`, `flight_lab/stations.py`):**
  - `shutter <open|close|toggle>` (`bridge_shutter`): Accepted on `MEDIUM_DECK` by any seated crew member; cleanly denied on `SMALL_CANOPY` (`no_bridge_shutters`) and `LARGE_CIC` (`bridge_already_windowless`).
  - `camwall <fwd|aft|dock|synth>` (`cam_wall_mode`): Accepted on `LARGE_CIC` and `MEDIUM_DECK`; denied on `SMALL_CANOPY` (`no_synthetic_wall`).
  - Full persistence across continuous checkpoints (`export_state` / `restore_state`) and deterministic replay.

### 2.2 Three-Class 3D Bridge Rig Factory (`cockpit/bridge_rig_factory.gd`)
- **`SMALL_CANOPY` (`kestrel_recon`):** Steeply raked armored canopy A-pillars, overhead skylight arch bow, close-in side console rails, forward holographic HUD combiner frame, and subtle canopy glass frost/wear tied to `optics_cam` health.
- **`MEDIUM_DECK` (`corvette_escort`, `morrigan_patrol`, `lab_courier`):** Multi-position stepped flight deck viewport mullions + **animated sliding matte battleship Titanium Battle-Short Armor Shutters** (`_shutter_top_plate`, `_shutter_left_plate`, `_shutter_right_plate`) with muted amber lockdown LED strips; closing shutters hides exterior canopy glass and engages the synthetic OLED overlay.
- **`LARGE_CIC` (`bastion_gunship`, `heavy_tug`):** **100% Windowless Armored Internal CIC (`0%` external glass)** — hides all exterior canopy glass wings, wraps the cockpit in sealed ribbed battleship-steel overhead bulkheads with acoustic baffles, solid flank console walls, a curved 5-panel panoramic synthetic camera wall bezel with live optics-sync corner LEDs, red/amber physical guarded switchbanks, and recessed central holotable deck-well trim.
- All cockpit interior meshes disable shadow casting (`SHADOW_CASTING_SETTING_OFF`) and share PBR materials for minimal draw-call overhead.

### 2.3 Panoramic Synthetic Camera Wall, `24 Hz` `AFT RETRO-CAM` & Wireframe Vision (`cockpit/synthetic_cam_wall.gd`, `cockpit/shaders/synthetic_wall.gdshader`)
- **Zero-Duplicate Primary Wall Pass:** Mounted behind `Instruments` (`CanvasLayer 0`, `_shader_rect.show_behind_parent = true`) so the main panoramic screen reuses the primary 3D scene camera framed behind a lightweight screen-space OLED bezel/degradation shader (`~0.1 ms` GPU on `LARGE_CIC` / shuttered `MEDIUM_DECK`; `visible = false` = `0.00 ms` on `SMALL_CANOPY` and open `MEDIUM_DECK`).
- **Lazy `512×288` `24 Hz` `AFT RETRO-CAM` / `DOCK CAM` Inset:** Shares the main `World3D` (`own_world_3d = false`, `MSAA_DISABLED`, `positional_shadow_atlas_size = 0`, `UPDATE_ONCE` throttled to `>= 41,667 us` = `24 Hz`, `UPDATE_DISABLED` when hidden). Mounts an unobstructed stern camera behind the cockpit rig looking straight aft (`-nose`) when `AFT_RETRO` is active or auto-surfaced during `LARGE_CIC` tail-first braking (`flying_aft == true`), or a `44°` forward collar camera for `DOCK_CAM`, positioned cleanly in the lower-port bay with zero HUD/wing overlap.
- **Credible Optical Degradation & Synthetic Wireframe Vision:** `DEGRADED` injects scanline roll and edge static blocks; `OFFLINE`/`DESTROYED`/`SYNTHETIC_WIRE` replaces exterior visuals cleanly behind the HUD with a deep slate-indigo tactical radar/lidar grid projecting live 3D wireframe horizon/elevation rings, 4-ring emerald docking berth corridor tunnels, and wireframe contact diamonds (`Coral Red` hostile / `Emerald` berth / `Cyan` nav) plus `[F6]` / `patch optics_cam` recovery guidance.

### 2.4 Cockpit Controls & Station Integration (`cockpit/flight_view.gd`, `cockpit/helm.gd`, `cockpit/instruments.gd`, `cockpit/engineering_panel.gd`)
- Added conflict-free hotkeys **`Alt + B`** (Battle-Short Armor Shutters on `MEDIUM_DECK`) and **`Alt + C`** (cycle `FWD_OPTICAL -> AFT_RETRO -> DOCK_CAM -> SYNTHETIC_WIRE` on `LARGE_CIC` / `MEDIUM_DECK`), keeping bare `B` (`FLIP_RETROGRADE`) and bare `C` (camera cycle) 100% untouched.
- Added context-aware **`[SHTR]`** (`MEDIUM_DECK`) and **`[WALL]`** (`LARGE_CIC` / shuttered `MEDIUM_DECK`) pills on `_cic_dock` (auto-hidden on `SMALL_CANOPY`), added **`OP`** chip to the 8-node HUD subsystem status strip, and added the clickable **`OPTICS`** field-patch button to `[F6]` `EngineeringPanel`.

## 3. Verification Summary

Detailed exact-commit proof is logged in [TEST_EVIDENCE.md](TEST_EVIDENCE.md):
- **Automated Python (`make flight-test`):** `172/172` passing, including `tests/test_s50_three_class_bridges.py` (6-hull class mapping, `V3_STATIC_SHIP_KEYS`, class-scoped shutter/wall acceptance & denial, `optics_cam` combat damage/breaker/field-patch/synthetic fallback, blind `LARGE_CIC` flip-and-burn + hard-latch docking under `OPTICS OFFLINE`, checkpoint/replay parity, and `sector_sandbox_v2 <= 15,000 B`).
- **Godot Headless (`test_cockpit.gd`):** All native reference checks passed, verifying `BridgeRigFactory` class switching, `0%` glass on `LARGE_CIC`, `MEDIUM_DECK` shutter closure, `SyntheticCamWall` `0.00 ms` idle disable on `SMALL_CANOPY`, lazy `512×288` `MSAA_DISABLED` `positional_shadow_atlas_size=0` `24 Hz` `AFT RETRO-CAM` pacing, `SYNTHETIC_WIRE` fallback, and `EngineeringPanel` `optics_cam` patch node.
- **Native Godot Smokes, 13-Client Web Smoke, GPU Benchmark & Visual Audit:** All 7 native smoke suites + 13-client `web-smoke` verified, RTX 3060 `HIGH`/`ULTRA` GPU benchmark recorded, and 4 live `1920×1080` Vulkan Forward+ captures visually audited (`kestrel_recon` Small Canopy, `corvette_escort` Medium Deck + Battle-Short Shutters, `bastion_gunship` Windowless CIC + `24 Hz` `AFT RETRO-CAM`, and `bastion_gunship` `OPTICS OFFLINE` Synthetic Wireframe Vision).
- **Open / Pending:** Human playtest (`UAT-BRG-05`), physical Dual-VKB HOTAS verification, and independent Astra review (`NOT RUN / PENDING`).
