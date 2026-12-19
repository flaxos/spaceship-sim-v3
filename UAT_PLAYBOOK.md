# Spaceship Sim V3 · Hardware, Cold-Start Onboarding & Multi-Crew UAT Playbook (`ADR-039` / `ADR-055`)

Status: **READY FOR HUMAN / HARDWARE EXECUTION — ALL PHYSICAL & HUMAN ROWS REMAIN UNEXECUTED / PENDING (`TEST_EVIDENCE.md`).**

Use this playbook to sign off the non-automated human flight-feel, cold-start Mission 0 *Ship Shakedown* comprehension, three-class bridge / windowless CIC usability, mixed Godot + Web CIC pinning, USB Dual-VKB HOTAS hardware, and multi-crewed LAN gates before removing `-rc1` and tagging `v1.0.0`.

---

## 1. Zero-CLI Title & Drydock Check (Solo Desktop)
1. Launch cleanly without CLI flags:
   ```bash
   godot --path cockpit --single-window --rendering-driver vulkan
   ```
2. Verify **Main Title** appears cleanly at desktop resolution with **MISSION 0: SHAKEDOWN**, **CAMPAIGN**, **LIVING SANDBOX**, **SKIRMISH & DRILLS**, **MULTIPLAYER**, **DRYDOCK HANGAR**, **HOTAS WIZARD**, and **SETTINGS**.
3. Open **DRYDOCK HANGAR**, inspect all 6 `.glb` hulls rotating in 3D, check PDC turret fire arcs, confirm incompatible loadouts are blocked (`heavy_rail` on `heavy_tug`), then click **CONFIRM OUTFIT & RETURN TO LAUNCH**.
4. Open **SETTINGS**, test `HIGH_CONTRAST` / `TRITANOPIA` palettes, `1.2x` UI scale, and all 5 audio bus faders.

## 2. Cold-Start Mission 0 (*Ship Shakedown*) & Flip-and-Burn Explain-Back (`UAT-SHK-01` .. `UAT-FAB-04`)
1. Launch Mission 0 (*Ship Shakedown*) without coaching from Main Menu (**MISSION 0: SHAKEDOWN**) or via:
   ```bash
   make cockpit ARGS="--scenario mission_00_shakedown --wire-v3"
   ```
2. Observe progressive HUD tier unlocking (`Tier 1` Cold Dark -> `Tier 2` Attitude/RCS -> `Tier 3` Main Drive/Vectors -> `Tier 4` Braking Ladder/Holotable -> `Tier 5` Full CIC + Fault Recovery) across all 10 commissioning gates (`G01`..`G10`), plus the Inspector Drawer (**`F1`**) and ShipOS (`hud reset`, `shakedown skip`, `shakedown replay`, `shakedown mode experienced`).
3. **180° Flip-and-Burn Comprehension Check (`UAT-FAB-01`..`04`):** During `G05`/`G06`, pause the tester mid-flip and ask them to point to:
   - Ship nose boresight vs. Cyan Prograde `○` (actual travel direction) vs. Coral-Red Retrograde `⊗` (required braking heading).
   - The **TAIL-FIRST** warning banner, **Emerald Lock Ring** (`< 3°` error), and **Braking-Margin Ladder** (`d_stop` vs. `range` & `t_flip`).
   - Why firing main drive while pointed at the beacon *accelerates* toward it instead of braking, and when to hit `SPACE` (`MASTER CUT`).
   - Tester must explain accurately in plain words before clearing `G06` without overshooting or relying on `B` auto-brake!
4. Verify **`G10` Fault Injection & Recovery:** HUD bus breaker trip triggers degraded HUD + ShipOS recovery prompt (`hud reset`), restoring full HUD cleanly to earn `COMMISSIONING CERTIFIED`.

## 3. Three-Class Bridge, Shutters & Windowless CIC Blind-Docking (`UAT-BRG-01` .. `UAT-BRG-05`)
1. Compare all three ship classes in flight (`F5` toggles cockpit/exterior, `Alt+B` toggles battle-short armor shutters on `MEDIUM_DECK`, `Alt+C` / `F9` cycles panoramic synthetic camera wall feeds `FWD_OPTICAL` -> `AFT_RETRO` -> `DOCK_CAM` -> `SYNTHETIC_WIRE`):
   - **Small Canopy (`kestrel_recon`):** `make cockpit ARGS="--scenario mission_00_shakedown --hull kestrel_recon --wire-v3"` — framed transparent glass canopy + direct exterior visibility; `Alt+B` reports no shutters.
   - **Medium Flight Deck (`corvette_escort`):** default `mission_00_shakedown` / `tutorial_01` — armored glass bridge deck; press `Alt+B` to slam Battle-Short Armor Shutters closed onto OLED Synthetic Wall, then press `Alt+C` to switch to `AFT_RETRO` during a flip-and-burn!
   - **Large Windowless CIC (`bastion_gunship`):** `make cockpit ARGS="--scenario tutorial_01 --hull bastion_gunship --wire-v3"` — zero exterior glass; verify continuous Panoramic Synthetic Wall + `AFT_RETRO` flip visibility + blind rendezvous/docking.
2. **Optics Degradation Drill (`UAT-BRG-04`):** In ShipOS run `breaker optics trip` (or click `OPTICS TRIP` on Web `/engineering`). Verify the Panoramic Wall drops smoothly to **Synthetic Wireframe Vision** (`SYNTHETIC_WIRE`) without disabling Helm, then restore via `breaker optics reset`!

## 4. Mixed Godot + Web Cockpit Parity, `[?]` Tooltips & Shared CIC Pinning (`UAT-WEB-01` .. `UAT-WEB-04`)
1. Launch FlightServer + Web API Gateway together:
   ```bash
   make web-cockpit ARGS="--scenario campaign_m02 --crew --wire-v3"
   ```
   and connect a Godot desktop client plus one or more browser/tablet tabs (`/`, `/helm`, `/ops`, `/engineering`, `/command`, `/term`, `/studio`).
2. Verify **Phase 11 Web Parity** at desktop & tablet widths:
   - Click `[?]` contextual toggletips on `/helm`, `/ops`, `/engineering`, `/command`, `/studio` — verify `WHAT / MEASURES / WHY NOW / ACTION / PHYSICS` popovers open cleanly, update `aria-expanded`, and dismiss on Escape or outside click without clipping.
   - On `/studio`, load preset **Large CIC Command Wall** (`cic_command_wall`) and verify `<expanse-braking-bar>`, Prograde/Retrograde `<expanse-navball>`, `BRIDGE SHUTTERS & CAM WALL`, and `SHARED CIC TACTICAL PINS` update live.
3. **Cross-Client Shared CIC Pinning Drill:**
   - Shift+Click a contact or open space on Web `/ops` (or drop a pin on `/command` or via ShipOS `pin threat raider_1 KILLZONE`).
   - Confirm the glowing 3D pin diamond + `[KILLZONE · OPS]` callout appears immediately on Godot's 3D `TacticalHolotable3D` (`\`) and Web `/helm` pin bar!
   - Click `[PIN TGT]` or `[CLR PINS]` in Godot Fullscreen CIC Holotable (`\`) and verify Web `/ops`, `/helm`, and `/studio` sync within 1 tick.

## 5. Physical Dual-VKB Stick + Angled Omni-Throttle Verification (`js*`)
1. Plug in **right VKB Gladiator NXT** (flight stick: pitch/yaw/roll twist) and **left angled VKB Omni-Throttle** (throttle lever + lateral/vertical RCS axes). Confirm `/dev/input/js*` exists.
2. Open **HOTAS WIZARD** from Main Menu (or press **`F8`** in-flight).
3. Verify axes inside the live schematic:
   - Right stick deflects Attitude crosshair + Twist bar.
   - Left angled omni-throttle sweeps Thrust bar + RCS translation circle.
4. Click **DUAL-VKB PRESET** -> **CONFIRM ROLES** -> **SAVE PROFILE JSON**.
5. Unplug one USB cable while flying `tutorial_01`, verify clean safe hold / keyboard fallback (`F8` prompt if duplicate GUIDs reconnect), reconnect, and confirm roles restore deterministically.

## 6. Solo Campaign & Multi-Crewed Co-op / `2v2` LAN Squadron UAT
1. Play Campaign **M2 (*Blackout at Tycho Dock*)**, **M5 (*Ash on Pallas*)**, and **sector_sandbox_v2**: verify live `CommsPanel` (`F2`), timed hail replies `[1]..[3]`, G-Juice injection (`JCE`), and 5-archetype Belt contract board payouts.
2. Start LAN Host with explicit join token:
   ```bash
   python3 -m flight_lab.host --bind 0.0.0.0 --port 46000 --join-token belt42 --scenario campaign_m08 --crew --wire-v3
   ```
   *(Or use `python3 -m flight_lab.dedicated --bind 0.0.0.0 --port 46000 --join-token belt42 --scenario squadron_2v2_01 --crew --wire-v3`.)*
3. Join from 2–4 clients via Main Menu **MULTIPLAYER** tab (`host:46000`, `token: belt42`, seats `helm`, `engineering`, `ops`, `command`) or CLI `--lobby 1`.
4. Verify Fog-of-War isolation, Command `FleetMap3D` (`F12`) C2 waypoints `[ACCEPT]`/`[OVERRIDE]`, shared CIC pins across stations, umbilical fuel transfer, and zero stale desyncs.

## 7. Sign-Off Ledger (Human / Hardware Results Only — Phase 11 §9 Rubric Included)

| Gate / UAT ID | Tester / Hardware | Result (`PASS`/`FAIL`/`PENDING`) | Observed `saw / felt / blocked` Notes |
|---|---|---|---|
| `UAT-SHK-01..04`: Cold-Start Mission 0 *Ship Shakedown* (`G01`..`G10`) + Progressive HUD Tiers + `F1` Inspector | — | **PENDING** | — |
| `UAT-FAB-01..04`: 180° Flip-and-Burn Comprehension & Plain-English Explain-Back (Prograde/Retrograde/Braking Ladder) | — | **PENDING** | — |
| `UAT-CIC-01..05`: Fullscreen 3D CIC Holotable (`\`) Frames (`SHIP-REL`/`TGT-REL`/`INERTIAL`), Z-Elevation Stems & CPA Risk | — | **PENDING** | — |
| `UAT-BRG-01..05`: 3-Class Bridges (`kestrel_recon`/`corvette_escort`/`bastion_gunship`), Shutters (`Alt+B`), `AFT_RETRO` & Optics Wireframe Blind-Dock | — | **PENDING** | — |
| `UAT-WEB-01..04`: Mixed Godot + Web `/helm`/`/ops`/`/studio` Shared CIC Pinning + `[?]` Accessible Toggletips (1080p/1440p/4K/Tablet) | — | **PENDING** | — |
| Title -> Drydock -> Launch -> Exit (Solo Desktop) | — | **PENDING** | — |
| Physical Dual-VKB Right + Omni-Throttle + Reconnect (`js*`) | — | **PENDING** | — |
| Solo `tutorial_01` + Campaign M2/M5 + `sector_sandbox_v2` | — | **PENDING** | — |
| Uninterrupted graphical `make flight-smoke ARGS="--approach --graphical"` | — | **PENDING** | — |
| Multi-Crew Co-op / `2v2` LAN Squadron UAT | — | **PENDING** | — |
| Live Antigravity SDK / Ollama `--nl-endpoint` UAT | — | **PENDING** | — |

---

## 8. Persistent Universe Desktop, Mobile & Outage Recovery Co-op UAT (`PU-12 · Gate G6–G7`)

Reference runbook: [docs/persistent/PU_OPERATIONS_RUNBOOK.md](docs/persistent/PU_OPERATIONS_RUNBOOK.md).

1. **Initialize & Launch Sol Universe Server (`A32`):**
   ```bash
   make universe ARGS="--catalogue sol --port 8770"
   ```
   Verify `GET /health` returns `200`, `GET /ready` returns `200`, and `~/.local/share/spaceship-sim-v3/pu/ceres_tokens.json` has `0600` permissions.
2. **Godot Desktop + Compact (`A27`, `A28`, `A32`):**
   - Launch Godot (`./play.sh` -> **MULTIPLAYER / PERSISTENT UNIVERSE** -> enter `http://127.0.0.1:8770` + `acc_captain` token from `ceres_tokens.json`).
   - Confirm **Return-After-Absence** headline summarizes elapsed downtime, active plan state, control ownership, and alerts at both `1920x1080` (`1.0x`) and `1280x760` (`1.45x`) without UI overlap.
   - Accept a Sol freight contract (`CARGO`/`RESUPPLY`/`SALVAGE`), load cargo (`SHIP` mass increases visibly in deltas & Δv), compute transfer candidates (`DOCK`), approve `BALANCED`, verify live telemetry updates, test **`HARD CUT`** emergency cutoff, re-plan/complete delivery, and buy propellant at destination.
3. **Second Co-op Browser Desktop & Mobile Viewport (`390x844` touch · `G6`):**
   - Open `http://127.0.0.1:8770/universe#token=<crew_token>&ship=hesper_01` on a desktop browser (`1440x960`) and mobile viewport (`390x844`): confirm zero horizontal scrolling, touch buttons responsive, real-time WS stream indicator (`WS LIVE`), light-delayed `/comms` hail showing 1-way `c` delay, and Captain granting/revoking Crew `HELM` role (`DELETE /grants/{id}` immediately blocks Crew helm writes while preserving Captain's control).
4. **Crash (`SIGKILL`) -> Outage Preview/Commit -> Token Rotation -> Resume (`A13`, `A31`, `G7`):**
   - Kill server mid-flight (`kill -9 <pid>`), verify `/ready` on restart stays `503 RECOVERY_REQUIRED`, preview & commit `ADVANCE` (`60s` or elapsed outage), rotate Crew token via `universe_cli rotate-token --url http://127.0.0.1:8770 --admin-token <adm> --account acc_crew`, confirm old Crew session terminates cleanly (`4401` / `401`) and reconnects with rotated token onto the uninterrupted Sol career.

| PU-12 Gate / UAT ID | Tester / Hardware | Result (`PASS`/`FAIL`/`PENDING`) | Observed `saw / felt / blocked` Notes |
|---|---|---|---|
| `UAT-PU12-01`: Godot Desktop `1920x1080` + Compact `1280x760@1.45x` Persistent Sol Career | — | **PENDING** | — |
| `UAT-PU12-02`: Mobile Web `/universe` (`390x844` touch) Co-op + Grant/Revoke + `/comms` | — | **PENDING** | — |
| `UAT-PU12-03`: Outage Crash Recovery (`FREEZE`/`ADVANCE`), Backup Verify & Token Rotation | — | **PENDING** | — |

---

## 9. Mission Clarity, Camera Direction & PU Controllable Ship Picker UAT (`PU-18 · ADR-092`)

1. **`UAT-PU18-01` (MainMenu Win/Loss & Mission Situation HUD):** Open Main Menu, inspect `WIN:` / `LOSS:` / `CREW:` briefings across `campaign_m01`, `campaign_m04`, `campaign_m12`, `flight_lab_01`, `expanse_transit_01`, and `sector_01`. Launch `campaign_m12`, verify top-left Mission Strip (`Refuel at Refuel Cache Alpha`, `T-90:00`, `LOW FUEL`) and press `[Alt+M]` (or click `MSN`) to toggle the full Mission & Ship Situation card with zero HUD overlap at `1920x1080` and `1280x760@1.45x`.
2. **`UAT-PU18-02` (Camera View & Rear-Facing `AFT` Clarity):** Press `[C]` repeatedly through `BRIDGE · FORWARD`, `CONSOLE LOOK`, `EXTERIOR ORBIT`, and `TARGET TRACK CAM`; verify the 2.5 s switch banner and live `CAM: ...` topbar label. In `EXTERIOR ORBIT`, right-drag around the bow until looking backward (`>= 105°` off nose) — or switch to `AFT_RETRO` on a `LARGE_CIC` hull — and confirm the persistent coral-amber `AFT VIEW · LOOKING BACKWARD` warning banner + corner viewfinder brackets make rear-facing camera unmistakable.
3. **`UAT-PU18-03` (PU Controllable Ship Dropdowns):** Open Persistent Universe in Godot (`MainMenu -> Persistent Universe`, `M` Orbital header) and Web `/universe`, verify the Ship Dropdown populates from live `GET /api/v2/ships?controllable=true` (clean names + hull + status, hiding observer-only/inaccessible ships) and switches active ship smoothly when multiple controllable ships are granted.

| PU-18 UAT ID | Tester / Hardware | Result (`PASS`/`FAIL`/`PENDING`) | Observed `saw / felt / blocked` Notes |
|---|---|---|---|
| `UAT-PU18-01`: 50-Scenario Briefings, Mission Strip & `[Alt+M]` Ship Situation Card | — | **PENDING** | — |
| `UAT-PU18-02`: Camera Switch Toast, Live `CAM:` Label & Rear-Facing `AFT` Warning | — | **PENDING** | — |
| `UAT-PU18-03`: PU Controllable Ship Dropdowns (MainMenu, `M` Orbital & `/universe`) | — | **PENDING** | — |

---

## 10. Epstein Torch, Brachistochrone Flip-and-Burn & Fast-Transit UAT (`PU-19 · ADR-093`)

1. **`UAT-PU19-01` (Ceres Local Flip-and-Burn + Live 3D Bridge):** Start fresh Sol PU (`make universe ARGS="--catalogue sol --port 8770"` — defaults to `epstein_torch`). In Godot `M` Orbital (and Web `/universe`), compute a route `Ceres Low Depot -> Ceres High Depot`, verify `[1.0G FLIP]`, `[0.3G FLIP]`, `[0.1G FLIP]` + `LOW_SIG` candidates and the color-coded cyan/amber trajectory + `◆ FLIP` diamond marker. Approve `BALANCED (0.3G)`, press `[F1]` to watch the live `EPSTEIN 0.3G ACCEL · FLIP IN MM:SS` countdown on the 3D Bridge HUD, let it cross the midpoint flip (confirm `flip_burn_started` event and automatic braking into dock), and optionally test `HARD CUT` mid-burn followed by manual helm takeover.
2. **`UAT-PU19-02` (Interplanetary Flip-and-Burn, `64x`/`256x` & Safe Milestone Advance):** From Ceres, plot an interplanetary route to **Earth LEO Gateway** (`~2 AU`) or **Mars Ares Hub**. Verify `0.3G` ETA displays in realistic days (`~8–15 d` sim), test `64x` and `256x` shared clock rates, click `SKIP TO FLIP` and `SKIP TO APPROACH`, confirm the shared universe advances deterministically (NPCs and clock advance cleanly; clock steps back to `1x` at the flip/approach), and verify **Pluto Styx Relay** single-tank Brachistochrone rejects with `INSUFFICIENT_RESOURCES` (requiring an outer-Sol refuelling stop).
3. **`UAT-PU19-03` (Drydock Drive Refit & Boss-Mode Wipe Drive Selection):** While docked, switch the Drydock `Drive Refit` selector between `Epstein Torch (180kN · 300k s)` and `Courier NTR (45kN · 920 s)` (`250 Cr`), confirm credits debit accurately without phantom fuel creation and planner candidates immediately switch between Brachistochrone and Hohmann/Lambert profiles. In Admin Web `/universe`, open Boss-Mode Wipe and confirm selecting `Drive Profile = Epstein Torch` resets cleanly docked with a full `2,800 kg` tank.

| PU-19 UAT ID | Tester / Hardware | Result (`PASS`/`FAIL`/`PENDING`) | Observed `saw / felt / blocked` Notes |
|---|---|---|---|
| `UAT-PU19-01`: Ceres Local Flip-and-Burn, `◆ FLIP` Marker & 3D Bridge Countdown | — | **PENDING** | — |
| `UAT-PU19-02`: Interplanetary Earth/Mars Flip-and-Burn, `64x`/`256x` & `SKIP TO FLIP`/`APPROACH` | — | **PENDING** | — |
| `UAT-PU19-03`: Docked Drive Refit (`250 Cr` zero-sum) & Boss-Mode Wipe Drive Picker | — | **PENDING** | — |

---

## 11. Realistic 1:1 Tether, Full-Tank Refuel, Stale-Server Warnings & Multi-Ship Co-Op UAT (`PU-20 · ADR-094`)

1. **`UAT-PU20-01` (Mission 1 Realistic 1:1 Magnetic Tether):** Launch **Mission 1 (`campaign_m01`)** in Godot. Approach `prospect_barge_01` (now compact `42 m` wreck geometry) to `60–80 m` exterior standoff and relative drift `<= 0.85 m/s`. Confirm target card shows `GRAPPLE READY · PRESS [T]`, press `[T]`, verify clean exterior magnetic winch attachment with zero hull clipping, tow back to `Ceres Berth`, and complete the mission.
2. **`UAT-PU20-02` (Ceres High Depot Drive Refit, 1-Click `FILL TANK (FULL)` & `16x`/`64x`/`256x` Clock):** Restart your PU server on the PU-20 build (`make universe-serve` or fresh `make universe`). Dock at **Ceres High Depot**, refit to **Epstein Torch** (if on Dawn NTR), click **`FILL TANK (FULL)`** to top up to `2,800 kg` in one click (confirming finite station stock decreases accordingly), plot a route to **Earth LEO Gateway**, and verify `16x`, `64x`, and `256x` shared clock switches work cleanly while disarmed (and show a clear disarm hint if manual helm is armed).
3. **`UAT-PU20-03` (Multi-Ship Fleet, `PILOT2` & Boss-Mode Live Ship Spawn):** Start a fresh 3-ship Sol PU (`make universe ARGS="--catalogue sol --port 8770"`) OR upgrade an existing DB without wiping via `make universe-spawn ARGS="--db <path>/ceres_pu.db --tokens <path>/ceres_tokens.json --ensure-starter-fleet"`. Connect two or more Godot/Web clients simultaneously as `CAPTAIN` (`hesper_01`), `CREW` (`meridian_02`), and `PILOT2` (`kestrel_03`). In Admin Web `/universe`, use Boss-Mode **`SPAWN PLAYER SHIP`** to add a 4th ship live without wiping and confirm it appears immediately in connected clients' Ship Dropdowns.

| PU-20 UAT ID | Tester / Hardware | Result (`PASS`/`FAIL`/`PENDING`) | Observed `saw / felt / blocked` Notes |
|---|---|---|---|
| `UAT-PU20-01`: Mission 1 (`campaign_m01`) `~86.5 m` Exterior Tether Grapple & Tow | — | **PENDING** | — |
| `UAT-PU20-02`: Ceres High Depot Refit, `FILL TANK (FULL)` -> Earth LEO & `16x`/`64x`/`256x` | — | **PENDING** | — |
| `UAT-PU20-03`: 3-Ship Multi-Client Co-Op (`CAPTAIN`/`CREW`/`PILOT2`) & Live Admin Ship Spawn | — | **PENDING** | — |
