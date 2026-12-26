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

---

## 12. Living Sol, Freight Economy, Moons & Hard Flip-and-Burn UAT (`LS-01..LS-03`, `FB-01`)

1. **`UAT-LS01-01` (Readable Bridge, Scaling & Workspace Modes):** Test `M` Orbital in Godot and `/universe` at both `1920x1080@1.0x` and `1280x760@1.45x` (`HIGH_CONTRAST`). Toggle `SPLIT BRIDGE`, `FULL ROUTE PLANNER`, and `FULL MARKET & FREIGHT`; verify Pilot Situation header (`NEXT BURN`, `REQUIRED BERTH`, `CARGO DEADLINE`), explicit `[ACTUAL]` vs `[EST.]` tags, and 6-row Contract Cards with zero clipped text.
2. **`UAT-LS02-01` (Freight Economy, Return Loads & Standing Contracts):** Confirm freight jobs show zero-outlay provided cargo vs Spot Market speculation risk, itemized pay breakdowns, 1-click **`SELECT RETURN LOAD`**, and stock-backed recurring Standing Contracts (`/api/v2/standing-contracts`).
3. **`UAT-LS03-01` (Moving Sol Moon Catalogue & Saturn Loop):** Switch the Sol map to `SYSTEM` view, toggle `MAJOR` / `NAMED` / `ALL` moon filters (`293` natural moons / `307` total bodies), inspect provenance tags, and confirm planets/moons advance cleanly on the shared clock across time acceleration and reconnect (Saturn `Enceladus -> Titan -> Rhea` loop).
4. **`UAT-FB01-01` (Hard Flip & Burn — "On My Mark!"):** During a transit or combat approach, test **`Shift+B`** (immediate `HARD_FLIP_BURN`) and **`Alt+Shift+B` / `ARM 3s`** (crew-brace countdown, early "Mark!" snap). Verify zero main thrust during the high-rate flip slew, automatic 100% braking ignition inside `<= 10°` retrograde lock, G-Juice/thermal limit compliance, crisp `RCS_TRIM` stop, and instant takeover on manual input or `Space`.

| Living Sol / FB-01 UAT ID | Tester / Hardware | Result (`PASS`/`FAIL`/`PENDING`) | Observed `saw / felt / blocked` Notes |
|---|---|---|---|
| `UAT-LS01-01`: Readable Bridge, `1280x760@1.45x` Scaling & Workspace Modes | — | **PENDING** | — |
| `UAT-LS02-01`: Zero-Outlay Freight, Return Loads & Standing Contracts | — | **PENDING** | — |
| `UAT-LS03-01`: Moving Sol Moon Catalogue (`MAJOR`/`NAMED`/`ALL`) & Saturn Loop | — | **PENDING** | — |
| `UAT-FB01-01`: Hard Flip & Burn (`Shift+B` / `Alt+Shift+B` Brace) & Instant Takeover | — | **PENDING** | — |

---

## 13. Persistent Universe Combat, Crew Stations, Recon, Tow & Industrial Career UAT (`PU-21..PU-37`)

1. **`UAT-PU21..22` (Live Combat, Salvage, Bounties & Replacement Hull):** Take a pirate bounty contract (`/api/v2/bounties`), fire an active LIDAR ping (`1.0 MJ`), engage with railgun/torpedoes/PDC/chaff, verify automatic `1x` clock step-down, salvage a resulting wreck (`<= 120 m`, `<= 2.0 m/s`), and test docked **`REARM`** / **`REPAIR`** and **`COMMISSION MK2`** replacement flow (if destroyed).
2. **`UAT-PU23..26` (`F6` Engineering, `F7` Ops, `~` PU ShipOS, `F12` Command & Umbilical):** In live PU 3D Bridge, test radiator deploy/retract, `field_patch`, 6-deck venting/DC teams, EW jammer & subsystem aim (`F6`/`F7`); verify `~` PU ShipOS & `breaker hud reset` recovery after `hud_emp_blackout`; toggle `battle_stations` (`GREEN`/`YELLOW`/`RED`) & drop-in AI Watch-Officers yielding on human seat claim (`F12`); and run a cooperative ship-to-ship umbilical transfer (`<= 150 m`, `<= 2.5 m/s`).
3. **`UAT-PU27..32` (Recon Probes, CIC Pins/C2, Tow Tether, Drydock 3.0, Comms & Lobby):** Launch/pulse a cold-gas Recon Probe behind occlusion (`PU-27`), share CIC pins & `TOT_SALVO` C2 orders (`PU-28`), attach/winch a physical tow tether and deliver a wreck or friendly rescue (`PU-29`), check faction standing discounts & loadout/hull drydock purchases (`PU-30`), answer an interactive radio hail + decode a black box in `F2` (`PU-31`), and run an atomic seat handoff in `Shift+F10` Squadron Lobby (`PU-32`).
4. **`UAT-PU33..37` (Belt Mining, Hangar/Refinery, Fleet Charters, Remote ZT Rendezvous & Crises):** Prospect & laser-extract a belt asteroid (`PU-33`), deposit/pump/refine in Station Hangar (`PU-34`), verify Career Logbook, crew credit transfer & autonomous `HANGAR_SHUTTLE`/`SPOT_TRADE`/`BELT_MINING` charters yielding on human Helm claim (`PU-35`), test browser orbital `RENDEZVOUS` / `SKIP TO RENDEZVOUS` + ambient events (`PU-36`), and inspect/contribute to a Sector Crisis & Sol Arbitrage ticker (`PU-37`).

| PU-21..37 UAT ID | Tester / Hardware | Result (`PASS`/`FAIL`/`PENDING`) | Observed `saw / felt / blocked` Notes |
|---|---|---|---|
| `UAT-PU21..22`: PU Combat, PDCs, Salvage, Bounties & Rearm/Repair | — | **PENDING** | — |
| `UAT-PU23..26`: `F6` Eng/DC, `F7` Ops/EW, `~` ShipOS, `F12` Cmd & Umbilical | — | **PENDING** | — |
| `UAT-PU27..32`: Recon Probes, CIC Pins/C2, Tow, Drydock 3.0, `F2` Comms & Lobby | — | **PENDING** | — |
| `UAT-PU33..37`: Belt Mining, Hangar/Refinery, Charters, Rendezvous & Sector Crises | — | **PENDING** | — |

---

## 14. Modern UX, Native Godot Parity, Creation Suite & Combat/Co-op Polish UAT (`Tracks A–D`: `PU-38..PU-51`, `CS-01..CS-12`, `LS-04`, `CB-01..CB-04`)

1. **`UAT-UX-01` (Simple vs Advanced Mode, Plain-English Copy & Active Mission Card · `PU-39..41`, `PU-50`):** Toggle `SIMPLE` vs `ADVANCED` on both Web `/universe` and Native Godot `M` Orbital (`1280x760@1.45x` & `390x844` mobile). Confirm default Simple Mode hides raw telemetry clutter, Local-First Job Board filters local jobs cleanly, and the pinned **Active Mission Card** shows plain-English Freight steps (`$0` cargo badge) or active **Story Arc** fallback (`OPEN STORY ARCS` / `CLAIM CHAPTER REWARD`).
2. **`UAT-UX-02` (Burn Timeline, Bridge Audio, Mobile Tab Bar & My Fleet Overview · `PU-42..43`, `PU-47..48`):** During a Ceres transfer, cargo transfer, or refinery job, verify the 3-stage Burn Timeline (`ACCEL -> FLIP -> BRAKE`), live progress bars, rate-scaled wall ETA, procedural PU bridge audio cues + `SOUND: ON/OFF` mute toggle, phone bottom tab bar (`390x844`), and collapsible **My Fleet Overview** cards with 1-click **`TAKE BRIDGE`** / **`CHARTER`** switching on both Web and Native Godot.
3. **`UAT-UX-03` (Visual Shipyard, Range Calculator & Interactive Faction Story Arcs · `PU-44..45`, `PU-49..50`):** Open **Shipyard, Upgrades & Range Calculator** on Web and Native Godot; compare drive profiles (`Epstein Torch` vs `Courier NTR`), confirm `REACHABLE`/`MULTI-HOP` chips update live, check locked vs eligible hull cards, then open **Faction Story Arcs** (`3` arcs), start an arc, pick a branch choice, confirm incomplete chapter claim is blocked (`OBJECTIVE INCOMPLETE`), and claim Chapter 1 once docked at Ceres Low Depot.
4. **`UAT-CS-01` (Creation Suite & Native Godot Parity · `CS-01..12`, `LS-04`):** Open `/creator` (and Native Godot Creation Suite workspace) across all 8 tools; test the plain-English **Quick-Start Custom Ship & Mission Wizards** (`CS-09..10`), install/inspect the `outer_frontier_pack` **Starter Content Pack** (`CS-11`), verify token-safe `/creator` -> `/universe` launch links and plain-English `.ssv3pack` quarantine messages (`CS-12`), and confirm non-admin Live Director requests return `403`.
5. **`UAT-CB-01` (HOTAS Polish, `fire_solution`, Tow/Blockade & Lobby Callouts · `CB-01..04`, `PU-50`):** In `F8` HOTAS Wizard check live curve preview, `QUICK SWAP L <-> R`, and `RESET CURVE` (`CB-01`; physical stick test tracked separately). In combat against a visible hostile (and under incoming torpedo fire), verify FoW-safe `fire_solution` lock/advice & incoming TTI alerts across Web `/universe`, Godot `OrbitalTransferPanel`, `OpsPanel`, and HUD strip (`CB-02`, `PU-50`). Check 3-step Tow Tether guidance + Sector Blockade quick actions (`CB-03`) and clear `OFFER HANDOFF` / `ACCEPT HANDOFF` / `CANCEL HANDOFF` Lobby callouts (`CB-04`).

| Tracks A–D UAT ID | Tester / Hardware | Result (`PASS`/`FAIL`/`PENDING`) | Observed `saw / felt / blocked` Notes |
|---|---|---|---|
| `UAT-UX-01`: Simple/Advanced Mode, Plain-English Copy & Pinned Mission Card | — | **PENDING** | — |
| `UAT-UX-02`: Burn Timeline, Progress Meters, Bridge Audio, Mobile Tabs & My Fleet Cards | — | **PENDING** | — |
| `UAT-UX-03`: Visual Shipyard, Range Calc & Interactive Faction Story Arcs (Web + Godot) | — | **PENDING** | — |
| `UAT-CS-01`: Creation Suite Wizards, `outer_frontier_pack`, Bridge & `.ssv3pack` Errors | — | **PENDING** | — |
| `UAT-CB-01`: HOTAS Curve/Swap, `fire_solution` HUD, Tow/Blockade & Lobby Handoff Polish | — | **PENDING** | — |

---

## 15. Remote ZeroTier Web & Android 3D PU Companion UAT (`Track H`: `G-01..G-03`, `ADR-160..ADR-162`)

1. **`UAT-G01-01` (Remote Web Alerts & Manual 6-DOF / Tow Trim):** Open `http://192.168.193.11:8770/universe` over ZeroTier, enable **ALERTS: ON** inside Settings, verify incoming hails/crises/charter transitions pop the dismissible alert banner with `OPEN` drawer links, then open **6-DOF & Tow Trim** (`FINE`/`STANDARD`/`COARSE` + `TOW PACE 10%/25%` + `ZERO THRUST`).
2. **`UAT-G02-01` (Unified Remote Station Views on `:8770`):** From Settings -> **BRIDGE STATIONS** (or `http://192.168.193.11:8770/hub`), open `/helm`, `/ops`, `/engineering`, `/tactical`, `/command`, `/studio`, and `/term` on the same port with shared bearer auth; confirm all show `LIVE` on `HESPER_01` and navigate back cleanly via `PU`.
3. **`UAT-G03-01` (Android ARM64 3D PU Companion APK over ZeroTier):**
   - Build locally if needed: `make android-apk` -> `build/release/spaceship-sim-v3-1.0.0-android-arm64.apk`.
   - Connect your Android ARM64 phone/tablet to the ZeroTier network, sideload/install the APK, launch in landscape, enter `http://192.168.193.11:8770`, your captain bearer token, and `hesper_01`, then tap **`CONNECT PU`**.
   - Verify notch safe-area margins, 1-finger orbit drag, 2-finger pinch zoom, double-tap target lock, left/right 2×4 thumb clusters (`ARM`, `UNDOCK`, `KILL VEL`, `HARD FLIP`, `ALIGN TGT`, `DOCK ALIGN`, `LATCH`, `CAM`, `HARD CUT`, `FIRE`, `TORP`, `PDC`, `SALVAGE`, `THR 0%/25%/100%`), and all 5 drawers (`ORBITAL`, `TRADE`, `MINING`, `CRISES`, `CONNECT`).

| Track H UAT ID | Tester / Hardware | Result (`PASS`/`FAIL`/`PENDING`) | Observed `saw / felt / blocked` Notes |
|---|---|---|---|
| `UAT-G01-01`: ZeroTier Web Alerts & Manual 6-DOF / Tow Trim (`/universe`) | — | **PENDING** | — |
| `UAT-G02-01`: Unified `:8770` Bridge Station Views (`/hub`, `/helm`, `/ops`, `/eng`, `/tac`, `/cmd`, `/studio`, `/term`) | — | **PENDING** | — |
| `UAT-G03-01`: Physical Android ARM64 3D PU Companion APK over ZeroTier | — | **NOT RUN** | No physical Android device attached to `adb`; pending human UAT. |
