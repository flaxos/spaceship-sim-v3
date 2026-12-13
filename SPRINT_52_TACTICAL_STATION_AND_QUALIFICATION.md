# Sprint 52 — Tactical Station, Dual-Role PDC & Mission 0B (proposed `ADR-056`)

**Phase:** 12 (Tactical station and qualification)

**Contract:** [Tactical Operations Master Design](TACTICAL_OPERATIONS_MASTER_DESIGN.md) §§4, 8–9 · `ADR-056` is a candidate only. Confirm at activation.

**Status:** Approved planning direction — awaiting Sprint 51 completion

---

## 1. Goal & Scope

Deliver the **first playable Tactical milestone** in Godot and Web. One `corvette_escort`, one officer console, one dual-role PDC training system and one 5–8 minute Mission 0B. Preserve the original twelve `shakedown_00` gates. Defer the live escort, hands-on mode and wider catalogue.

**Entry gate.** Review [Sprint 51](SPRINT_51_WEB_PARITY_CIC_PINS_AND_UAT.md) against the [roadmap](ROADMAP.md). Confirm Phase 11 handoff, shared pins, help, browser parity and outstanding UAT. Re-measure the busy sandbox before extending either wire view.

## 2. Architecture & Deliverables

### 2.1 Fifth seat and shared instruments

- Add dedicated Tactical and explicit combined Ops/Tactical configurations. Keep legacy Ops permissions in old scenarios. The server owns all grants, watch relief and refusal reasons.
- Reuse the current PDC state and shared CIC. Present the owner, mission, contact list, 3D table, heading and motion, readiness, actual expenditure, Engineering limits, event strip and handoff controls.
- Plan the Godot drawer, lobby, dedicated station and bridge screen alongside paired `/tactical`. Keep the web and native inspector wording consistent. Teach one new instrument at a time.
- Provide separate qualification progress, direct launch and a proposed `make tactical-smoke` entrypoint. Preserve replay, checkpoint, observer and older-client behaviour.

### 2.2 *Range Day — Tactical Qualification* · `tactical_qualification_01`

1. Start at Ceres Drydock Training Annex from Skirmish & Training Drills. T0.1–T0.3 cover server ownership, the instructor’s shared pin and a readiness read-back.
2. T0.4–T0.5 resolve a scripted defensive exercise and an offensive range-dummy exercise. Show separate outcomes and costs on both clients.
3. T0.6–T0.7 introduce an instructor restriction and an interrupted watch. Recover the same attempt with a fresh authorised view.
4. T0.8 combines both exercises and stand-down. Debrief earned, replayed and skipped work separately. Offer retry or exit.

## 3. Acceptance Matrix

| Gate | Required proof |
|---|---|
| Qualification | Run all eight gates solo and with Godot Helm + Web Tactical. Compare training objects, actual costs, gate order and final idle state. An acknowledgement alone earns nothing. |
| Authority | Exercise a competing claim, observer denial, combined watch, dedicated takeover and reconnect. No stale action or double debit. |
| Continuity | Restore mid-gate, retry a wrong read-back, skip a gate and restart. Verify original Mission 0 and a legacy Ops scenario remain unchanged. |
| Human | A new player identifies the active owner, explains both exercise results and reads the restriction without coaching. Record elapsed time as provisional. |

**Verification status.** Planned, unrun. Apply the master design §9 evidence rows separately for each exact commit, scenario and crew configuration.
