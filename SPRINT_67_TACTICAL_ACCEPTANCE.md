# Sprint 67 — Tactical Operations Release Candidate & Acceptance (proposed `ADR-071`)

**Phase:** 15 (Grappling, salvage and acceptance)

**Contract:** [Tactical Operations Master Design](TACTICAL_OPERATIONS_MASTER_DESIGN.md) §§7, 8–9 · `ADR-071` is a candidate only. Confirm at activation.

**Status:** Approved planning direction — awaiting Sprint 51 completion

---

## 1. Goal & Scope

Evaluate a release candidate for the complete Tactical track. Freeze new scope. Review teaching, balance, accessibility, performance, persistence and crew authority from Mission 0B through the integrated recovery job.

**Entry gate.** Review [Sprint 66](SPRINT_66_INTEGRATED_OPERATIONS.md) against the [roadmap](ROADMAP.md). Require the integrated mission, a candidate commit and an inventory of known blockers. Use the master index as the scenario list. This review introduces no new mission.

## 2. Architecture & Deliverables

### 2.1 Acceptance dossier and release decision

Keep a matrix per exact commit, seed, scenario, platform, device and role. Separate simulation, native, rendered browser, physical hardware, human play and independent review. Record reproducible steps, timings, observations and unresolved cases. Preserve failed runs alongside any retest.

Compare the original Mission 0 and legacy presets first. Review all six hulls and three bridge layouts. Check 30/60/120 render parity, snapshot budgets, busy-scene performance, keyboard and touch focus, contrast, captions and readable non-colour states.

### 2.2 *Full progression review* · `tactical_qualification_01`

1. Begin with `shakedown_00`, then `tactical_qualification_01` and `tactical_escort_01`. Collect uncoached solo and two-person feedback before reviewing provisional pacing.
2. Replay all Sprint 54–65 fixtures including refusals, interruptions, consent changes, line separation and contested settlement. Compare old clients and restored saves.
3. Finish `after_silence_01` with a full crew. Audit the incident and replay, reconcile inventory and review all open rows with the release owner.

## 3. Acceptance Matrix

| Gate | Required proof |
|---|---|
| Progression | Each fixture has a start path, observable decision, terminal outcome and repeatable restore case. Skips remain distinct from qualifications. |
| Performance | Report actual frame rates, frame sizes, device configurations and differences from §9 targets. Include paired tablet, Dual-VKB and hardware rows separately. |
| Human | Players explain motion, watch ownership, costs, civilian welfare and final settlement. Record saw, felt and blocked notes. Obtain explicit threshold decisions. |
| Release | Require independent timing, authority and physics review. Hold any unsupported claim, assign blockers and retest on the named revision. Record a go or hold recommendation without automatic publication. |

**Verification status.** Planned, unrun. Apply the master design §9 evidence rows separately for each exact commit, scenario and crew configuration.
