# Sprint 63 — Restricted Fictional Payloads & Consequences (proposed `ADR-067`)

**Phase:** 14 (Drydock, factions and equipment)

**Contract:** [Tactical Operations Master Design](TACTICAL_OPERATIONS_MASTER_DESIGN.md) §§6, 8–9 · `ADR-067` is a candidate only. Confirm at activation.

**Status:** Approved planning direction — awaiting Sprint 51 completion

---

## 1. Goal & Scope

Introduce rare, explicitly disclosed fictional payload categories as contract choices with lasting political and civilian consequences. Keep ordinary play accessible without accepting restricted content.

**Entry gate.** Review [Sprint 62](SPRINT_62_RAIL_MOUNTS.md) against the [roadmap](ROADMAP.md). Verify catalogue tags, faction restrictions, loans and save boundaries. Agree the scenario disclosures and consequence text before activation.

## 2. Architecture & Deliverables

### 2.1 Restricted offers and custom rules

Use a conventional default and authored EM, nuclear and original specialist tags. Present the licence, responsible faction, civilian stakes and potential obligations before acceptance. Offer refusal, lawful transfer or a scenario-specific contract. Example outcomes include a service interruption, public inquiry or quarantine claim.

Custom skirmishes require a host opt-in and individual acceptance of the current rule version before entry. Changed rules require fresh acceptance, including for late joiners. Keep custom outcomes and stock isolated from campaign and sandbox records.

### 2.2 *The Unmarked Cargo* · `unmarked_cargo_01`

1. Read an offer and decline it. Confirm an ordinary contract remains available. Repeat with a valid licence and a disclosed obligation.
2. Review the resulting civilian record, reputation and follow-up job after reload. Compare with a missing-licence branch.
3. Create a custom session with one dissenting participant. Change the rules and check the join screen again.

## 3. Acceptance Matrix

| Gate | Required proof |
|---|---|
| Default | A fresh profile and standard skirmish exclude restricted options. Declining creates no hidden debt or locked progression. |
| Access | A missing licence, incompatible hull or exclusive restriction cannot be bypassed by ownership. Preserve prior inventory. |
| Consent | An unaccepted or stale rule version prevents entry to that restricted session. A host cannot accept for another participant. |
| Phase exit | Campaign consequences persist once per contract. Compare campaign balances before and after a custom match to demonstrate isolation. |

**Verification status.** Planned, unrun. Apply the master design §9 evidence rows separately for each exact commit, scenario and crew configuration.
