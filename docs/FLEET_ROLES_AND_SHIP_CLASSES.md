# Spaceship Sim V3 — Expanded Fleet Roles, Combat Lore & Systems Architecture (`ADR-169`)

**Status:** Architectural Blueprint + Live Phase-1 Implementation (`ADR-169`)  
**Applies to:** Standalone Flight Lab, Persistent Universe (Living Sol), Drydock 3.0 / Visual Shipyard, Creation Suite (`CS-01`), Web Cockpit, and Native Godot / Android Companion.

---

## 1. Design Philosophy: Every Ship Class Creates Distinct Physical Tradeoffs

In a Newtonian hard-sci-fi solar system where acceleration, propellant mass ratio, thermal soak, crew fatigue, finite station stocks, and operating expenses are real, **bigger does not mean better**. Every hull class exists because of a physical or economic constraint:

- A **bulk ice hauler** moves fourteen tonnes of Belt water ice in one haul and mines triple the yield per laser cycle, but takes minutes to flip and crawls at `0.45 G`, making it vulnerable without escort.
- A **dedicated stealth frigate** runs cold beneath passive IR thresholds and slips past pickets and customs sweeps, but sacrifices hold volume, armor, and affordable maintenance — and draws severe customs scrutiny if scanned hot.
- A **first-class executive yacht** earns massive VIP fares per berth, yet forces the pilot onto gentle `0.3 G`–`0.6 G` brachistochrone trajectories (never `1.0 G` hard burns) while burning premium provisions and medical stores.
- A **fleet destroyer** or **capital cruiser** commands overwhelming railgun/torpedo firepower and fleet C2 authority, yet requires faction commissioning, heavy multi-crew payroll, huge spares budgets, and company-scale logistics to keep flying.
- A **slingshot racer** hits `4.5 G` on razor-thin fuel tanks and turns on a dime, punishing mistakes with rapid thermal and drive wear.

---

## 2. Complete Sol Fleet Registry (16 Playable Hulls)

> **Lore Naming Standard:** All classes use original *Expanse*-grounded Sol Coalition / Tycho Union / Ceres Combine naval and Belter nomenclature conforming to `docs/LORE_AND_COPY_GUIDE.md` (`make copy-lint`).

### A. Utility, Salvage & Bulk Industrial Mining

| Hull ID | Class Title | Role | Length / Bridge | Dry Mass / Cargo / Fuel | Key Capabilities & Gameplay Niche |
| --- | --- | --- | --- | --- | --- |
| `lab_courier` *(stock)* | Hesper Light Utility Courier | `courier` | `32 m` · `MEDIUM_DECK` | `1,050 kg` / `2,000 kg` / `180 kg` | Starter Sol workhorse; agile, cheap to maintain, versatile drydock refits (`passenger_cabins`, `cargo_pod`). |
| `heavy_tug` *(stock)* | Belt Salvage Tug | `tug` | `58 m` · `LARGE_CIC` | `2,400 kg` / `2,200 kg` / `450 kg` | High-tensile `36 kN` tow winch, `1.5×` industrial mining pulse (`180 kg`), rescue docking & whole-hull wreck custody. |
| **`canton_ice_hauler`** *(new)* | **Canton-Class Bulk Ice & Ore Hauler** | `mining` | `185 m` · `LARGE_CIC` | `9,200 kg` / `14,000 kg` / `1,800 kg` | **"Remember the Ice Hauler" archetype.** Colossal multi-ton ice & ore barge with `3.0×` industrial laser pulse (`360 kg`/pulse), `8` Third-Class crew/bunk berths, `0.45 G` structural burn limit, sluggish flip inertia, unarmed (2 CM racks only). Directly feeds Phase 1 station water/fuel shortages and creates high-value Belt escort demand. |

### B. Dedicated Stealth & Covert Operations

| Hull ID | Class Title | Role | Length / Bridge | Dry Mass / Cargo / Fuel | Key Capabilities & Gameplay Niche |
| --- | --- | --- | --- | --- | --- |
| **`umbra_stealth`** *(new)* | **Umbra-Class Black-Ops Stealth Frigate** | `stealth` | `52 m` · `MEDIUM_DECK` | `1,750 kg` / `350 kg` / `420 kg` | Faceted radar-absorbent composite hull (`signature_multiplier: 0.28`, `0.28×` passive IR detection range), oversized internal cryo-heatsink (`980 K` limit, cold-running up to `1,100 K`), `1` spinal railgun, `2` torpedo tubes, `2` PDCs, `6` probes. Requires `25` standing (`ALLY`). Fragile & costly spares; deadly ambush/recon platform. |

### C. Research, Deep-Sol Survey & Dedicated Scouts

| Hull ID | Class Title | Role | Length / Bridge | Dry Mass / Cargo / Fuel | Key Capabilities & Gameplay Niche |
| --- | --- | --- | --- | --- | --- |
| **`kepler_research`** *(new)* | **Kepler-Class Deep-Sol Research Vessel** | `research` | `64 m` · `LARGE_CIC` | `2,600 kg` / `1,400 kg` / `720 kg` | Long-range multi-spectral sensor mast (`sensor_range_multiplier: 1.85` -> `9,250 m` LIDAR prospecting range), `12`-probe rack, `science_lab_tier: 2`, `1.4×` precision core-sample mining yield, `6` Second-Class science berths, `1.0 G` steady cruise envelope. Unlocks deep-orbit prospecting and science survey loops. |
| `kestrel_recon` *(stock)* | Kestrel Light Picket | `recon` | `28 m` · `SMALL_CANOPY` | `780 kg` / `320 kg` / `190 kg` | Fast short-to-mid-range orbital picket and skirmish interceptor (`6` probes). |
| **`horizon_scout`** *(new)* | **Horizon-Class Deep-Sol Long-Range Scout** | `scout` | `38 m` · `SMALL_CANOPY` | `1,120 kg` / `400 kg` / `640 kg` | High propellant mass fraction (`640 kg` main + `160 kg` RCS) built for outer-Sol Jovian/Saturnian/Kuiper recon legs without tankers. `sensor_range_multiplier: 1.55` (`7,750 m` prospecting), `signature_multiplier: 0.65`, `8` probes, `2.0 G` agile flip envelope, `2` berths. |

### D. Racing & High-G Slingshot Craft

| Hull ID | Class Title | Role | Length / Bridge | Dry Mass / Cargo / Fuel | Key Capabilities & Gameplay Niche |
| --- | --- | --- | --- | --- | --- |
| **`zephyr_racer`** *(new)* | **Zephyr-Class Slingshot Racing Pinnace** | `racing` | `24 m` · `SMALL_CANOPY` | `540 kg` / `60 kg` / `160 kg` | Stripped carbon-frame high-G slingshot racer: `42 kN` main torch on `540 kg` dry mass (`4.5 G` structural envelope), blazing `1,400 N·m` RCS flip authority, `1` solo cockpit berth (`min_crew: 1`), zero weapons, tiny hold. Tests pilot G-Juice discipline and accelerates Phase 2 thermal/drive wear when pushed near redline. |

### E. Human Transport — Three Distinct Cabin Classes

| Hull ID | Class Title | Role / Cabin Tier | Length / Bridge | Berths / Comfort G-Limit | Key Capabilities & Gameplay Niche |
| --- | --- | --- | --- | --- | --- |
| **`belter_ferry`** *(new)* | **Belter-Class Third-Class Shift & Colony Liner** | `transport_third` (`THIRD_CLASS`) | `86 m` · `LARGE_CIC` | **`24` berths** · `1.45 G` limit | High-density bulk bunk racks & rugged life support (`1.0×` basic provisions/pax). Moves full Belt worker shifts & colony rotations (`CERES-STEERAGE-SHIFT`), heavily accelerating Phase 1 station construction commissioning; `1,800 kg` baggage/freight hold. Cannot accept Second- or First-Class VIP charters. |
| **`sol_clipper`** *(new)* | **Clipper-Class Second-Class Interplanetary Liner** | `transport_second` (`SECOND_CLASS`) | `92 m` · `MEDIUM_DECK` | **`16` berths** · `1.10 G` limit | Pressurized mid-deck passenger cabins (`1.25×` provisions/pax) and `1,200 kg` belly freight. Backbone of scheduled Earth–Mars–Ceres commuter and corporate transit (`CERES-STANDARD-LINER`); can also downgrade to carry Third-Class shifts. |
| **`helios_yacht`** *(new)* | **Helios-Class First-Class Executive Yacht** | `transport_first` (`FIRST_CLASS`) | `68 m` · `MEDIUM_DECK` | **`8` suites** · **`0.65 G` limit** | Pressurized low-density executive staterooms (`1.65×` gourmet provisions & medical draw). Unlocks lucrative VIP & diplomatic charters (`CERES-VIP-CHARTER`, `SOL-FIRST-CLASS-EXPRESS`) and high faction standing — **strictly penalizes burns above `0.65 G`**, forcing gentle `0.1 G–0.3 G` cruise planning and attracting pirate attention. |

### F. Combat Ships in Lore — Full Naval Doctrine Spectrum

| Tier | Hull ID | Naval Class & Doctrine | Length / Armament / Crew | Licensing & Operational Role |
| --- | --- | --- | --- | --- |
| **1 · Picket** | `kestrel_recon` *(stock)* | Light Recon Picket (`SMALL_CANOPY`) | `28 m` · `1` PDC, `6` probes · `min_crew: 2` | Screening, probe deployment, forward spotting, fast intercept. |
| **2 · Cutter** | `morrigan_patrol` *(stock)* | System Patrol Cutter (`MEDIUM_DECK`) | `36 m` · `1` Railgun, `2` PDC, `2` Torp · `min_crew: 2` | Customs enforcement, harbor security, fast torpedo strike. |
| **3 · Corvette** | `corvette_escort` *(stock)* | Fast Attack Corvette (`MEDIUM_DECK`) | `46 m` · `1` Railgun, `4` PDC, `2` Torp · `min_crew: 3` | Independent multi-role escort, pirate hunting, fleet skirmisher (`5` standing). |
| **4 · Stealth Frigate** | **`umbra_stealth`** *(new)* | Black-Ops Stealth Frigate (`MEDIUM_DECK`) | `52 m` · `1` Railgun, `2` PDC, `2` Torp, `0.28×` IR · `min_crew: 3` | Deep-space ambush, silent recon, blockade penetration (`25` standing). |
| **5 · Gunship / Assault Frigate** | `bastion_gunship` *(stock)* | Heavy Assault Gunship (`LARGE_CIC`) | `108 m` · `2` Railguns, `4` PDC, `4` Torp · `min_crew: 4` | Heavy convoy defense, station defense, siege breaking (`15` standing). |
| **6 · Destroyer** | **`halberd_destroyer`** *(new)* | **Halberd-Class Fleet Destroyer** (`LARGE_CIC`) | `136 m` · `2` Heavy Railguns, `6` PDC, `6` Torp (`24` ammo) · `min_crew: 6` | Dedicated capital hunter & fleet air-defense screen (`35` standing, `6,800 Cr`). Heavy reactor/thermal budget & spares upkeep. |
| **7 · Cruiser / Flagship** | **`aegis_cruiser`** *(new)* | **Aegis-Class Fleet Cruiser** (`LARGE_CIC`) | `185 m` · `3` Spinal Railguns, `8` PDC, `8` Torp (`36` ammo), `12` probes, `12` berths · `min_crew: 10` | Theater command & C2 datalink flagship (`50` standing `COMMISSIONED`, `14,500 Cr`). Company-scale multi-crew upkeep; never obsoletes nimble couriers or corvettes because of operating cost, signature (`2.1×`), and slow turn inertia. |

---

## 3. Drydock Role & Cabin Modules (`flight_lab/hulls/loadouts.py`)

Ships can specialize further at docked shipyards without needing a separate hull:

- **`steerage_bunks`** *(new, `240 Cr`)*: `+16` berths, certifies hull as `THIRD_CLASS` bulk carrier (`-450 kg` hold, `+220 kg` dry mass).
- **`passenger_cabins`** *(existing, `320 Cr`)*: `+8` berths, certifies hull as `SECOND_CLASS` standard cabins (`-300 kg` hold, `+160 kg` dry mass).
- **`luxury_staterooms`** *(new, `780 Cr`, `10` standing)*: `+4` berths, upgrades hull to `FIRST_CLASS` executive suites (`-350 kg` hold, `+240 kg` dry mass, `+0.10 MW` hotel avionics).
- **`mining_laser_rig`** *(new, `460 Cr`)*: `+1.0×` industrial laser mining pulse multiplier (`+210 kg` dry mass, `+0.35 MW` bus draw).
- **`cryo_stealth_baffles`** *(new, `680 Cr`, `15` standing)*: `0.55×` thermal/IR signature multiplier + `+120 K` internal heatsink soak headroom (`+150 kg` dry mass).
- **`survey_sensor_pod`** *(new, `520 Cr`, `5` standing)*: `1.45×` sensor & LIDAR prospecting range, `+4` probes, `+1` science lab tier (`+120 kg` dry mass).

---

## 4. New Systems Mapped & How They Affect Current Gameplay

### Implemented Now (`ADR-169` — Phase A Live in Code)

1. **Three-Class Cabin Certification & Comfort Physics (`passengers.py`, `crew_ops.py`, `trade.py`):**
   - **Rule:** Every ship has a certified `cabin_class` (`THIRD_CLASS` < `SECOND_CLASS` < `FIRST_CLASS`) from its hull + fitted cabin loadout. Higher-class cabins may carry lower-class passengers on downgrade, never the reverse (`409 insufficient_cabin_class`).
   - **Flight Dynamics Impact:** Boarding First-Class VIPs drops the comfort threshold to **`0.65 G`** (vs `1.10 G` Second Class, `1.45 G` Third Class). Plotting a `1.0 G` brachistochrone burn with VIPs aboard triggers real high-G comfort fare penalties (`15%` for First Class, `10%` Second, `5%` Third), rewarding pilots who choose `0.1 G–0.3 G` gentle transfers!
   - **Logistics Impact:** Provisions consumption scales by cabin tier (`1.0×` / `1.25×` / `1.65×` passenger equivalent in `crew_ops.py`), so First-Class liners require more frequent water/ration/medical restocking at hubs.
2. **Per-Hull Stealth Signature & Cryo-Soak Coupling (`systems.py`, `sensors.py`, `stealth_and_consequences.py`):**
   - **Rule:** `signature_multiplier` from hull + `cryo_stealth_baffles` scales passive IR output (`ir_signature_kw`) and passive detection distance (`own_ir_detect_range_m`) directly in `sensors.py`, while dedicated stealth hulls (`signature_multiplier <= 0.45`) sustain cold running up to `1,100 K` internal soak (`COLD_DRIVE_TEMP_LIMIT_K_STEALTH`).
   - **Gameplay Impact:** `umbra_stealth` can approach dark past pickets and customs sweeps where a hot `aegis_cruiser` (`2.1×`) lights up across the sector.
3. **Industrial Bulk Mining Yield & Long-Range Survey Prospecting (`mining.py`):**
   - **Rule:** `_max_pulse_kg_for_ship()` uses `mining_yield_multiplier` (`canton_ice_hauler` -> `360 kg`/pulse, `heavy_tug`/`cargo_pod` -> `180 kg`/pulse, plus `+120 kg`/pulse with `mining_laser_rig`). Prospecting range scales by `sensor_range_multiplier` (`kepler_research` -> `9,250 m`, `horizon_scout` -> `7,750 m` vs `5,000 m` base).
   - **Gameplay Impact:** Bulk ice haulers feed multi-ton ice directly into Phase 1 station water/fuel shortages, while Research & Scout vessels survey Belt deposits from standoff range without risking collisions or pirate ambushes.
4. **Shipyard Role, Licensing & Fleet Economics Integration (`trade.py`, Web & Godot Shipyard):**
   - Visual Shipyard & Drydock 3.0 expose all 16 hulls and 16 loadouts with real finite build materials (`machine_parts_kg`, `repair_units`), faction standing licenses (`0..50` pts), `hab_berths`, `cabin_class`, `signature_multiplier`, `sensor_range_multiplier`, `mining_yield_multiplier`, `min_crew`, `berth_size_class`, and `lore_summary`.

### Mapped Next-Stage Systems (Phased Roadmap Runway — Proposed / Not Yet Implemented)

| Proposed System | Affected Existing Systems | Gameplay Effect & Why It Matters |
| --- | --- | --- |
| **1. Station Berth Size Classes & Orbital Tender Shuttles** (`SMALL` / `MEDIUM` / `LARGE` / `CAPITAL`) | `catalogue.py`, `scheduler.py`, `trade.py`, `company.py` | Prevents `185 m` `canton_ice_hauler` and `aegis_cruiser` from squeezing into tiny outpost collars (`SMALL` berths); forces large ships to anchor in co-orbital standoff and transfer cargo/passengers/fuel via company tugs or station lighters! |
| **2. Deep-Sol Science Survey Contracts, Radiation Belts & Anomaly Labs** | `mining.py`, `comms.py`, `ephemeris.py`, `crew_ops.py` | Gives `kepler_research` & `horizon_scout` dedicated income: orbital spectroscopy & core-sample analysis inside Jovian radiation belts (causing real crew medical/radiation draw!), choosing between light-delay radio transmission (`comms.py`) or higher-paying physical sample return. |
| **3. Slingshot Racing Gates, Time-Trial Ladders & High-G Structural Fatigue** | `ephemeris.py`, `engineering.py`, `crew_ops.py`, `company.py` | Gives `zephyr_racer` dedicated gameplay: multi-moon slingshot checkpoint circuits around Ceres/Jupiter/Saturn, class-limited time trials with escrowed prize pools, sponsor payouts, and high-G airframe/drive fatigue requiring post-race overhauls. |
| **4. Capital Minimum-Crew Enforcement, Marine Security & Ransom/Escort Contracts** | `crew_ops.py`, `company.py`, `passengers.py`, `comms.py` | Scales daily payroll and required watch slots by `min_crew` (`1` on `zephyr_racer` vs `6` on `halberd_destroyer` / `10` on `aegis_cruiser`); links `helios_yacht` VIP charters and `canton_ice_hauler` ice convoys to player-issued and NPC-posted **Convoy Escort Contracts**! |
| **5. Dedicated 1:1 Blender HD `.glb` Meshes for Extended Hulls** | `tools/assets_hd/`, `cockpit/assets/models/` | Currently the 10 new hulls reuse the 6 validated 1:1 PBR `.glb` meshes via `visual_model` with exact manifest dimensions (`ScaleRegistry`). Dedicated sculpted `.glb` hulls for Ice Hauler, Stealth Frigate, Research Vessel, Racer, Liners, Destroyer, and Cruiser can be added cleanly once disk headroom permits. |
| **6. Dual-Propellant Economics (`He-3` Fusion Pellets + Water Reaction Mass)** | `propulsion.py`, `trade.py`, `supply_network.py` | Separates cheap bulk water reaction mass (mined by `canton_ice_hauler`) from scarce outer-Sol `he3_kg` fusion pellets (mined/refined at Uranus/Saturn/Jupiter), creating strategic interplanetary fuel supply lines across all 9 Sol regions. |
