# Sprint 62 — Fixed & Tracking-Gimbal Rail Mounts (proposed `ADR-066`)

**Phase:** 14 (Drydock, factions and equipment)

**Contract:** [Tactical Operations Master Design](TACTICAL_OPERATIONS_MASTER_DESIGN.md) §§6, 8–9 · `ADR-066` is a candidate only. Confirm at activation.

**Status:** Approved planning direction — awaiting Sprint 51 completion

---

## 1. Goal & Scope

Represent fixed and tracking-gimbal rail mounts as separate fictional equipment records. Make the installed configuration clear from the bridge, the fitting screen and the replay.

**Entry gate.** Review [Sprint 61](SPRINT_61_EQUIPMENT_VARIANTS.md) against the [roadmap](ROADMAP.md). Confirm mount identity is independent of family and variant. Select compatible trial records from the validated hull matrix before authoring the exercise.

## 2. Architecture & Deliverables

### 2.1 Mount inspection across bridge classes

Add illustrated mount cards with ship, installation identifier, class badge, availability and responsible watch. Present the same record in the compact canopy view, medium deck console and windowless CIC. An unequipped vessel gets an explicit absent state.

Reuse the optional hands-on view for inspection and the officer summary for delegation. Switching a camera, rotating the table or changing the detail view has no effect on the installed record or crew authority.

### 2.2 *Fleet Trials* · `mount_trials_01`

1. Inspect a fixed training record and a tracking-gimbal record on their assigned trial hulls. Compare both with the yard receipt.
2. Review the same timestamp in an officer view and an optional focused view. Check heading and motion through a camera reversal.
3. Visit the windowless CIC with imagery unavailable and recover the labelled equipment summary. Return to Drydock.

## 3. Acceptance Matrix

| Gate | Required proof |
|---|---|
| Identity | The installed class and unique mount agree across the manifest, console, checkpoint and replay. Incompatible records fail without mutation. |
| Display | Test all three bridge layouts with supported or absent states. No clipped labels or controls covering the motion vector. |
| Continuity | An unavailable camera leaves the synthetic view usable. A presentation change cannot issue a ship request. |
| Regression | Compare an existing rail scenario before and after migration. No discretionary change to its simulation outcomes. |

**Verification status.** Planned, unrun. Apply the master design §9 evidence rows separately for each exact commit, scenario and crew configuration.
