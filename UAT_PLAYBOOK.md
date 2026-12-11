# Spaceship Sim V3 · Hardware, Solo & Multi-Crew UAT Playbook (`ADR-039`)

Status: **READY FOR HUMAN / HARDWARE EXECUTION — ALL PHYSICAL & HUMAN ROWS REMAIN UNEXECUTED / PENDING (`TEST_EVIDENCE.md`).**

Use this playbook to sign off the non-automated human flight-feel, USB Dual-VKB HOTAS hardware, and multi-crewed LAN gates before removing `-rc1` and tagging `v1.0.0`.

---

## 1. Zero-CLI Title & Drydock Check (Solo Desktop)
1. Launch cleanly without CLI flags:
   ```bash
   godot --path cockpit --single-window --rendering-driver vulkan
   ```
2. Verify **Main Title** appears cleanly at desktop resolution with **CAMPAIGN**, **LIVING SANDBOX**, **SKIRMISH & DRILLS**, **MULTIPLAYER**, **DRYDOCK HANGAR**, **HOTAS WIZARD**, and **SETTINGS**.
3. Open **DRYDOCK HANGAR**, inspect all 6 `.glb` hulls rotating in 3D, check PDC turret fire arcs, confirm incompatible loadouts are blocked (`heavy_rail` on `heavy_tug`), then click **CONFIRM OUTFIT & RETURN TO LAUNCH**.
4. Open **SETTINGS**, test `HIGH_CONTRAST` / `TRITANOPIA` palettes, `1.2x` UI scale, and all 5 audio bus faders.

## 2. Physical Dual-VKB Stick + Angled Omni-Throttle Verification (`js*`)
1. Plug in **right VKB Gladiator NXT** (flight stick: pitch/yaw/roll twist) and **left angled VKB Omni-Throttle** (throttle lever + lateral/vertical RCS axes). Confirm `/dev/input/js*` exists.
2. Open **HOTAS WIZARD** from Main Menu (or press **`F8`** in-flight).
3. Verify axes inside the live schematic:
   - Right stick deflects Attitude crosshair + Twist bar.
   - Left angled omni-throttle sweeps Thrust bar + RCS translation circle.
4. Click **DUAL-VKB PRESET** -> **CONFIRM ROLES** -> **SAVE PROFILE JSON**.
5. Unplug one USB cable while flying `tutorial_01`, verify clean safe hold / keyboard fallback (`F8` prompt if duplicate GUIDs reconnect), reconnect, and confirm roles restore deterministically.

## 3. Solo Onboarding & Campaign Vertical Slice UAT
1. Launch onboarding drill:
   ```bash
   make cockpit ARGS="--scenario tutorial_01 --wire-v3 --difficulty spacer"
   ```
   Complete: claim & arm (`ENTER`), burn, coast (`SPACE` cut), flip-and-brake (`N` / `B`), manual takeover, ShipOS recovery, and beacon dwell (`25 m`, `< 0.5 m/s`, `180` ticks).
2. Play Campaign **M2 (*Blackout at Tycho Dock*)**, **M5 (*Ash on Pallas*)**, and **sector_sandbox_v2**: verify live `CommsPanel` (`F2`), timed hail replies `[1]..[3]`, G-Juice injection (`JCE`), and 5-archetype Belt contract board payouts.

## 4. Multi-Crewed Co-op & `2v2` LAN Squadron UAT
1. Start LAN Host with explicit join token:
   ```bash
   python3 -m flight_lab.host --bind 0.0.0.0 --port 46000 --join-token belt42 --scenario campaign_m08 --crew --wire-v3
   ```
   *(Or use `python3 -m flight_lab.dedicated --bind 0.0.0.0 --port 46000 --join-token belt42 --scenario squadron_2v2_01 --crew --wire-v3`.)*
2. Join from 2–4 clients via Main Menu **MULTIPLAYER** tab (`host:46000`, `token: belt42`, seats `helm`, `engineering`, `ops`, `command`) or CLI `--lobby 1`.
3. Verify Fog-of-War isolation, Command `FleetMap3D` (`F12`) C2 waypoints `[ACCEPT]`/`[OVERRIDE]`, umbilical fuel transfer, and zero stale desyncs.

## 5. Sign-Off Ledger (Human / Hardware Results Only)

| Gate | Tester / Hardware | Result (`PASS`/`FAIL`/`PENDING`) | Observed `saw / felt / blocked` Notes |
|---|---|---|---|
| Title -> Drydock -> Launch -> Exit (Desktop) | — | **PENDING** | — |
| Physical Dual-VKB Right + Omni-Throttle + Reconnect (`js*`) | — | **PENDING** | — |
| Solo `tutorial_01` + Campaign M2/M5 + `sector_sandbox_v2` | — | **PENDING** | — |
| Uninterrupted graphical `make flight-smoke ARGS="--approach --graphical"` | — | **PENDING** | — |
| Multi-Crew Co-op / `2v2` LAN Squadron UAT | — | **PENDING** | — |
| Live Antigravity SDK / Ollama `--nl-endpoint` UAT | — | **PENDING** | — |
