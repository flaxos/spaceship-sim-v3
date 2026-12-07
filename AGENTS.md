# Spaceship Sim V3 working rules

Read [README.md](README.md), [GDD.md](GDD.md) and the active sprint's document. Treat GDD as direction; the active sprint controls the diff. Separate proposed designs from accepted decisions and observed results.

- V2 source reference: `flaxos/Flaxos-Spaceshi_-Sim_0.01@de20f5e777775e86283725200f261bc6d743c078`. Keep V2 protected, including branches, history, saved evidence and original checked-out files. No tracked dependency or build folders in V3.
- The Python simulation owns state and emits snapshots. Godot, future browser clients and ShipOS submit intentions; they never write ship truth. Manual, assisted, and crew intents share the same rules. ShipOS is a backup, not the main cockpit.
- Start with one vertical slice, one ship and one testable play loop. No automatic selection of a new language, wider UI stack, public listener or extra dependencies. Verify disk before clones/builds. Respect the user's scope on branch creation and publishing.
- Log proof per exact commit and scenario: automated simulation, native integration, physical device, and human play are separate rows. State explicitly when a threshold is provisional or a check wasn't run. A snapshot or dashboard is not evidence the ship moved.
- After two bounded attempts on the same symptom, preserve logs, compare against known-good behaviour, and choose repair, rethink or park with an owner. Continue unrelated work rather than tuning blindly.
- Use GPT‑6.2 Astra xhigh for the foundation and scope/contract decisions, GPT‑6.2 Sol high for bounded code and checks, and independent Astra for timing/authority/physics review. Antigravity can take a bounded cockpit or test slice with the same interface and acceptance evidence.
