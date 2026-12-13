# Sprint 57 — EW, ECW & Countermeasures (proposed `ADR-061`)

**Phase:** 13 (Engineering, stealth and electronic operations)

**Contract:** [Tactical Operations Master Design](TACTICAL_OPERATIONS_MASTER_DESIGN.md) §§5, 8–9 · `ADR-061` is a candidate only. Confirm at activation.

**Status:** Approved planning direction — awaiting Sprint 51 completion

---

## 1. Goal & Scope

Give Ops and Tactical distinct work in a fictional communications incident. Introduce electronic warfare (EW), electronic counter-warfare (ECW) and countermeasure availability through scenario status and crew decisions.

**Entry gate.** Review [Sprint 56](SPRINT_56_STEALTH_AND_SIGNATURES.md) against the [roadmap](ROADMAP.md). Confirm that event origin, timing, restrictions and costs are legible across stations. Retain the combined watch for eligible small crews.

## 2. Architecture & Deliverables

### 2.1 Shared incident cards

Ops interprets inconsistent reports and owns EW status. Tactical owns defensive ECW and countermeasure requests. Engineering reports capacity. Command records the decision to continue, pause or transfer responsibility.

Present a source label, affected channel, last reliable report, current owner and resolution reason. Distinguish a consumable count from a reusable service state. Limit this sprint to authored interruptions, resource commitments and recovery.

### 2.2 *Bad Reception* · `bad_reception_01`

1. Receive two conflicting fictional dispatches during a civilian handover. Compare the shared incident identifier and report age.
2. Assign the response to the responsible watch. Introduce a scripted resource refusal, then return the incident to the crew queue.
3. Observe the authored resolution or expiry. Compare service availability, remaining inventory and the crew record.

## 3. Acceptance Matrix

| Gate | Required proof |
|---|---|
| Permissions | Try dedicated, combined and observer sessions. Each request has exactly one authorised owner. A refusal states the reason. |
| Cost | Compare consumed inventory, temporary unavailability and a rejected request. Repeated delivery of the same event cannot charge twice. |
| Expiry | Restore mid-incident, then observe one terminal reason and a visible return to normal or an explicit unresolved handoff. |
| Readability | Godot and browser users identify who owns the next decision and which report is current without relying on colour. |

**Verification status.** Planned, unrun. Apply the master design §9 evidence rows separately for each exact commit, scenario and crew configuration.
