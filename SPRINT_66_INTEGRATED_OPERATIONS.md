# Sprint 66 — Integrated Missions & Persistent Aftermath (proposed `ADR-070`)

**Phase:** 15 (Grappling, salvage and acceptance)

**Contract:** [Tactical Operations Master Design](TACTICAL_OPERATIONS_MASTER_DESIGN.md) §§7, 8–9 · `ADR-070` is a candidate only. Confirm at activation.

**Status:** Approved planning direction — awaiting Sprint 51 completion

---

## 1. Goal & Scope

Connect a civilian escort, an interrupted watch, a rescue and a later salvage job. Show that the world remembers the crew’s choices across ships and sessions.

**Entry gate.** Review [Sprint 65](SPRINT_65_SALVAGE_ECONOMY.md) against the [roadmap](ROADMAP.md). Require stable escort outcomes, thermal and electronic incident recovery, faction restrictions and single-settlement salvage. Keep a standard-content route through the whole mission.

## 2. Architecture & Deliverables

### 2.1 Incident record and ship change

Carry the incident identifier, civilian roster, unresolved obligations, affected services, wreck identity and position, claim status and contract clock across the change of ship. Preserve ship-local resources separately. The escort requests relief from a tug. Revalidate the new crew and hull before granting recovery work.

Offer campaign and sandbox variants with independent persistence. Keep training scores and custom skirmish stock outside both. Author follow-up jobs for a completed rescue, unresolved property claim and settled recovery.

### 2.2 *After the Silence* · `after_silence_01`

1. Begin on the escort. Reconcile a civilian report while Engineering manages a constraint and the watch changes hands.
2. Prioritise survivors. Choose a rescue-only ending, defer the claim or hand the permitted job to a `heavy_tug`.
3. Resume after the crew change. Recover permitted property, review the settlement and revisit the incident in a later session.

## 3. Acceptance Matrix

| Gate | Required proof |
|---|---|
| Continuity | Compare a continuous run with saves before relief, during the tug job and after delivery. Preserve one roster, wreck and job history. |
| Crew | Repeat solo, Godot Helm + Web Tactical and five staffed seats. Confirm every watch can identify its current duty and accepted work. |
| Boundaries | The escort never acquires a winch by transfer. Equipment, old session grants and prior ship costs stay with their original records. |
| Aftermath | Rescue-only, disputed and settled endings produce distinct follow-up work without duplicate credits, survivors or cross-save changes. |

**Verification status.** Planned, unrun. Apply the master design §9 evidence rows separately for each exact commit, scenario and crew configuration.
