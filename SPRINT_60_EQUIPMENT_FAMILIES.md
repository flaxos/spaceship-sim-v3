# Sprint 60 — Rocket, Missile & Torpedo Families (proposed `ADR-064`)

**Phase:** 14 (Drydock, factions and equipment)

**Contract:** [Tactical Operations Master Design](TACTICAL_OPERATIONS_MASTER_DESIGN.md) §§6, 8–9 · `ADR-064` is a candidate only. Confirm at activation.

**Status:** Approved planning direction — awaiting Sprint 51 completion

---

## 1. Goal & Scope

Introduce rockets, missiles and torpedoes as distinct fictional catalogue families. Teach players to read a loan manifest, distinguish family badges and account for returned stock.

**Entry gate.** Review [Sprint 59](SPRINT_59_DRYDOCK_AND_FACTIONS.md) against the [roadmap](ROADMAP.md). Require stable fitting validation and loan settlement. Retain the existing torpedo scenarios as compatibility fixtures.

## 2. Architecture & Deliverables

### 2.1 Family identity and loan manifests

Define the family record, permitted hull references, icon plus text, storage commitment and assigned station. Use authored loan ships to expose only compatible records. A family name alone grants no further variant, mount or effect.

Show the same short name and item identity in Drydock, the Tactical summary, Engineering commitments and the exercise report. Use a standard exercise item per family. Keep variant-specific privileges and specialist consequences for later briefs.

### 2.2 *Proving Ground* · `family_trials_01`

1. Accept a yard loan. Compare the three catalogue cards and inspect the reason one is unavailable on the current hull.
2. Board the assigned trial ship and reconcile the visible manifest with an instructor-issued exercise receipt.
3. Return the loan, change ships and verify that trial stock cannot leak into the next contract.

## 3. Acceptance Matrix

| Gate | Required proof |
|---|---|
| Coverage | Each family has a recognised compatible training record and an explicit unavailable case. The UI never invents a mount. |
| Accounting | Match issued, accounted and returned items by identifier. A duplicate exercise receipt or reload leaves the same totals. |
| Regression | Replay a pre-existing torpedo scenario and a Sprint 52 training attempt. Confirm their original equipment identities and results. |
| Human | A player can explain which family is on loan, why another is unavailable and what must be returned. |

**Verification status.** Planned, unrun. Apply the master design §9 evidence rows separately for each exact commit, scenario and crew configuration.
