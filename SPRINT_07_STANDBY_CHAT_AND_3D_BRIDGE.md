# Sprint 7 · Engineering Standby, ShipOS Chat/Phrasing & 3D Enclosed Bridge

Status: **IMPLEMENTED LOCALLY — Python unit, `test_cockpit.gd` & headless `bridge-smoke` pass; human & physical HOTAS UAT pending (see [TEST_EVIDENCE.md](TEST_EVIDENCE.md)).**

## 1. Outcome & Scope
Close the solo-delegation, crew-communication, tactical visualization, and 3D cockpit immersion gaps identified in the GDD/V2 alignment audit:
- **Solo Engineering Standby Policies:** A lone `Helm` pilot can delegate thermal/power/radiator management to deterministic Python standby modes rather than tabbing to `F6` mid-2G maneuver.
- **ShipOS Crew Chat & Forgiving Phrase Preview:** Crewmates exchange synced bridge messages (`say ...`) inside `ShipOS`, and pilots can type natural operational phrases (*"coolant purge and cap drive 60%"*) that compile locally into an inspectable **preview plan (`[ENTER]` confirm)** before touching ship state.
- **3D Tactical Sensor Map (`Ops`):** Replace HUD-only contact diamonds with a spatial 3D holomap displaying honest track uncertainty spheres/ellipsoids, extrapolated velocity vectors, stealth radiator/plume IR rings, and salvo intercept arcs.
- **Enclosed 3D Cockpit Canopy & Physical `SubViewport` Panels:** Mount the exact Godot `Control` panels (`engineering_panel.gd`, `ops_panel.gd`, `shipos_panel.gd`) onto 3D cockpit console screens inside an actual canopy shell + exterior hull silhouette (with articulated radiators, plume, RCS puffs, fixed nose railgun barrel, and projectile tracers) while preserving hotkeys (`B` RCS flip retrograde, `N` RCS align target, `P` fixed forward 0°-gimbal railgun) and LAN station clients.

## 2. Architecture & Build Order

### Step 1 · Deterministic Engineering Standby Policies (`flight_lab/standby.py`, `flight_lab/simulation.py`)
1. **Standby modes (`ENG_POLICIES`):**
   - `MANUAL` (default when a human holds `"engineering"` — standby stays dormant so Python never fights an active human Engineer!).
   - `THERMAL_SAFE` — automatically shifts `radiator_mode -> COOL_PURGE` above `t_warn_k - 60 K`, throttles `reactor_cap` smoothly to keep `drive_temp_k < t_trip_k - 30 K`, deploys radiators if safe thermal headroom runs out, and auto-resets `TRIPPED` breakers once cooled below `t_reset_k`.
   - `COMBAT_POWER` — guarantees `sensors >= 0.12` and `pd >= 0.22` bus allocation whenever `pd_capacitor_mj < max`, shifting leftover margin to `drive` and `coolant`.
   - `SILENT_SOAK` — retracts radiators, drops `sensors` / idle `reactor_cap` to minimum avionics/RCS draw until `heatsink_temp_k` nears limit (`> 85%`), then emits an explicit `ALERT` warning before venting.
   - `SAFE_LIMP` — isolates degraded banks automatically when heat multiplier spikes above threshold, preserving 50% reliable emergency thrust.
2. **Ownership safety:** Only `"helm"` (in solo/captain authority) or `"engineering"` can select `eng_policy`. Claiming `"engineering"` as a human automatically logs `eng_standby_yielded` unless `"engineering"` explicitly leaves a standby guard active. Every standby adjustment records a throttled event/reason (`"AUTO ENG: COOL PURGE @ 595 K"`).

### Step 2 · ShipOS Crew Chat & Deterministic Phrase-to-Plan Preview (`flight_lab/shipos.py`, `cockpit/shipos_panel.gd`)
1. **Synced Crew Chat (`say <message>`):**
   - Bounded ASCII/UTF-8 chat (`<= 160 chars`, ring buffer of `24` entries in snapshots) stamped with `tick`, `session`, `seat`, and `text`. Any un-prefixed text or `say ...` from `helm` / `engineering` / `ops` reaches every connected client over the existing wire cleanly (fallback alongside external voice comms).
2. **Forgiving Phrase Parser & Plan Preview (`parse_phrase` -> `draft_plan`):**
   - Deterministic synonym/clause matcher turns plain operational phrasing (*"go silent and retract radiators"*, *"cap drive 50 purge cooling goto ceres_depot"*) into a structured `draft_plan`:
     ```json
     {
       "draft_id": 4,
       "source_line": "cap drive 50 purge cooling",
       "actions": [{"kind": "engineering", ...}, ...],
       "required_seats": ["engineering"],
       "denied_reasons": [],
       "summary": "1) Reactor cap 50%  2) Coolant -> COOL_PURGE"
     }
     ```
   - Preview is rendered inside `shipos_panel.gd` and CLI with explicit **[ENTER] EXECUTE** / **[ESC] CANCEL** confirmation — **zero unconfirmed execution** and zero permission bypass (if seat is held by another crewmate, preview clearly shows `"Requires engineering seat — forward via chat"`).
   - Remains 100% local & deterministic (`0` network/LLM runtime dependencies), providing the exact confirmation surface that Horizon's optional `nl_bridge` later feeds into.

### Step 3 · 3D Tactical Sensor Map (`cockpit/ops_map_3d.gd`)
1. Subclass/embed a read-only `SubViewport` / 3D holomap inside `ops_panel.gd` (or centered tactical overlay):
   - Renders own ship nose/velocity vector at origin, range shells (`5 km`, `25 km`, `100 km`), predicted flip-and-burn stopping distance arc (`d_stop`), contact **uncertainty spheres** scaled by authoritative `tracks[*].uncertainty_m` (never peaking raw hidden coordinates!), IR emission halos showing own vs enemy thermal signature, and incoming salvo / tether geometry.
   - Completely mouse-optional: cycle map zoom (`Z`) and target selection (`Tab` / arrow selector) from keyboard/HOTAS hat.

### Step 4 · Enclosed 3D Cockpit & Physical Console Mounts (`cockpit/flight_view.gd`, `cockpit/bridge_cockpit.tscn`)
1. **Physical cockpit frame & animated controls:**
   - Replace open camera-in-void with an original hard-sci-fi cockpit canopy cage (low-poly structural ribs keeping `> 75%` clear forward sightline, glare-free instrument coaming, animated physical throttle quadrant and stick yoke synced to live `requested` vs `delivered` & pilot input!).
   - Camera presets (`C`): `HELM_COCKPIT` (seat POV looking through canopy), `CONSOLE_LOOK` (glancing down-left/right cleanly at Engineering/Ops/ShipOS bezels), `ORBIT_EXTERIOR` (showing full exterior hull mesh, dynamic radiator deploy/retraction state + thermal emissive glow, main torch plume scaled by `delivered`, and puffing RCS ports), and `TARGET_TRACK`.
2. **Reusable `SubViewport` screen mounting (`ADR-012`):**
   - Reuse the exact existing `Control` scenes (`engineering_panel.gd`, `ops_panel.gd`, `shipos_panel.gd`) as `SubViewport` textures mapped onto angled in-cockpit 3D monitor quads — while keeping `F1/~`, `F6`, `F7`, and standalone `--station <seat>` flat views intact so friend LAN laptops require zero 3D overhead when acting solely as Engineering/Ops!

## 3. Acceptance & Verification Matrix

| Gate | Required Proof (`make bridge-smoke` + `flight-test`) |
|---|---|
| Engineering Standby parity | Scripted solo run with `THERMAL_SAFE` survives a `thermal_spike` without tripping `850 K`, cleanly yielding when a second `engineering` peer claims the seat. |
| Phrase preview & seat safety | Unconfirmed phrase never alters ship truth; missing seat shows explicit `wrong_seat` denial preview; `[ENTER]` confirm executes deterministically across replay (`replay.py`). |
| Holomap fog-of-war | In `encounter_01`, `ops_map_3d.gd` renders track position + uncertainty radius purely from snapshot `tracks`, hiding truth when `sensors_online == False`. |
| Dual flat + 3D panel parity | Mounted `SubViewport` panels and standalone `--station` flat views reflect identical `revision`, clicks/hotkeys emit identical `v=3` wire packets, and `HUD_BUS` trip blanks HUD reticle while ShipOS physical/flat emergency screen stays live. |
