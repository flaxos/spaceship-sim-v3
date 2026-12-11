# Sprint 35 · Full Combat, Economy & Flight-Feel Balance + Physical & Crew UAT (`ADR-039`)

Status: **APPROVED V1.0 PLAN — NOT YET IMPLEMENTED (`ADR-039`; tunes combat lethality, stealth/PING curves, PDC vs salvo ratios, fuel/salvage economy, and difficulty tiers through live human, Dual-VKB hardware, and multi-crew LAN playtests).**

## 1. Outcome & Scope
Close the "Automated proof is not UAT; UAT is not fun" invariant permanently before freezing `v1.0.0`:

- **Balance & Difficulty Tuning (`flight_lab/balance.py`, `Rookie | Spacer | Belter Hardcore`):**
  1. Calibrate railgun vs torpedo vs PDC attrition windows so single shots cripple key subsystems dramatically without cheap instant wipes, and well-flown *G-Juice + Vac + RCS Roll* survival feels earned and heroic.
  2. Calibrate passive IR `BEARING_ONLY` vs active LIDAR `PING` counter-battery distances across all 6 hulls so reconnaissance (*Kestrel*) and EW (*Jammer / Transponder*) carry genuine strategic payoff.
  3. Tune Belt economy (fuel, tungsten rail slugs, guided torpedoes, salvage payouts, repair costs) to make risky dark runs and surgical disabling strikes lucrative.
- **Mandatory Hardware & Human UAT Closure (`TEST_EVIDENCE.md`):**
  1. Execute real USB **Dual-VKB right stick + angled left omni-throttle** hardware plug-in, axis extrema, deadzone/curve calibration, hot-unplug, and duplicate-GUID `F8` role persistence tests.
  2. Complete full solo cold-start onboarding UAT, 3-seat single-ship crew UAT, and multi-crewed 2-ship Co-op + `2v2` LAN human UAT (`saw / felt / blocked` triage resolved), plus optional live Antigravity SDK UAT.

## 2. Acceptance Matrix
| Gate | Required Proof |
|---|---|
| Balance telemetry benchmarks & full suite | Parameterized simulation balance benchmarks confirm healthy TTK, torpedo/PDC survival curves, and difficulty scaling across all 6 hulls with zero regressions across `make flight-test` & 7 smoke suites. |
| Signed Physical HOTAS & Human UAT rows | Physical Dual-VKB UAT, human solo onboarding UAT, and multi-crew LAN UAT formally recorded and signed off in `TEST_EVIDENCE.md`. |
